"""USB-serial link between the laptop and the Arduino Mega 2560.

Protocol (one text line per message, newline-terminated). The sketch to
upload is mega_local_test/mega_local_test.ino:
    laptop -> Mega :  PING | OPEN | CLOSE | STOP | STATUS | RELEASE_VACUUM | RELEASE_GRIPPER
    Mega -> laptop :  READY | PONG | OK:<CMD> | DONE:<CMD> | FAIL:<CMD> | STATE:<...>
                      | ESTOP:ACTIVE | ESTOP:RELEASED | ERR:ESTOP | ERR:BUSY | ERR:NO_DISH
    The Mega also prints readable step lines ("step 1: ..."); the window
    shows them in the event log.

Everything the Mega says lands in `MegaLink.lines` (a queue) from a background
thread, so the window never freezes. Select the port named SIM_PORT to talk to
a built-in simulator instead of real hardware.
"""
from __future__ import annotations

import queue
import threading

from config import SERIAL_BAUD

try:
    import serial
    from serial.tools import list_ports
except ImportError:  # pyserial not installed - only the simulator will work
    serial = None
    list_ports = None

SIM_PORT = "Simulator (no hardware)"

# USB IDs (vendor, product) of genuine Megas and the common clone USB chips.
_MEGA_USB_IDS = {
    (0x2341, 0x0010), (0x2341, 0x0042),   # Arduino Mega / Mega 2560 (arduino.cc)
    (0x2A03, 0x0010), (0x2A03, 0x0042),   # Arduino Mega / Mega 2560 (arduino.org)
    (0x1A86, 0x7523),                     # CH340 - most Mega clones
    (0x0403, 0x6001),                     # FTDI FT232 - some older clones
    (0x10C4, 0xEA60),                     # CP2102 - some clones
}


def _looks_like_mega(p) -> bool:
    if (p.vid, p.pid) in _MEGA_USB_IDS:
        return True
    text = f"{p.description} {p.manufacturer or ''}".lower()
    return "arduino" in text or "mega" in text or "ch340" in text


def available_ports() -> list[str]:
    """COM ports currently present (likely Megas first), plus the simulator entry."""
    ports: list[str] = []
    if list_ports is not None:
        found = sorted(list_ports.comports(), key=lambda p: (not _looks_like_mega(p), p.device))
        ports = [p.device for p in found]
    return ports + [SIM_PORT]


def guess_mega_port() -> str | None:
    """The first COM port that looks like an Arduino Mega, or None."""
    if list_ports is None:
        return None
    for p in sorted(list_ports.comports(), key=lambda p: p.device):
        if _looks_like_mega(p):
            return p.device
    return None


# --------------------------------------------------------------------------
#  Simulator - behaves like the firmware, for testing without the board
# --------------------------------------------------------------------------
class _Simulator:
    MOVE_SECONDS = 1.5
    VACUUM_SECONDS = 2.0
    GRIPPER_SECONDS = 0.6

    def __init__(self, out: queue.Queue):
        self.out = out
        self.state = "CLOSED"
        self._timer: threading.Timer | None = None
        self._vac: threading.Timer | None = None
        self._grip: threading.Timer | None = None
        self._boot = threading.Timer(0.5, lambda: self.out.put("READY"))
        self._boot.start()

    def handle(self, cmd: str) -> None:
        cmd = cmd.strip().upper()
        if cmd == "PING":
            self.out.put("PONG")
        elif cmd in ("OPEN", "CLOSE"):
            self.out.put(f"OK:{cmd}")
            self._start_move(cmd, self.MOVE_SECONDS)
        elif cmd == "STOP":
            if self._timer:
                self._timer.cancel()
            if self.state == "MOVING":
                self.state = "STOPPED"
            self.out.put("OK:STOP")
        elif cmd == "STATUS":
            self.out.put(f"STATE:{self.state}")
        elif cmd.startswith("ANGLE "):
            self.out.put("OK:ANGLE")
            self._start_move("ANGLE", 1.0)
        elif cmd == "RELEASE_VACUUM":
            self.out.put("OK:RELEASE_VACUUM")
            self._vac = threading.Timer(self.VACUUM_SECONDS, lambda: self.out.put("DONE:RELEASE_VACUUM"))
            self._vac.start()
        elif cmd == "RELEASE_GRIPPER":
            self.out.put("OK:RELEASE_GRIPPER")
            self._grip = threading.Timer(self.GRIPPER_SECONDS, lambda: self.out.put("DONE:RELEASE_GRIPPER"))
            self._grip.start()
        else:
            self.out.put("ERR:UNKNOWN")

    def _start_move(self, cmd: str, seconds: float) -> None:
        if self._timer:
            self._timer.cancel()
        self.state = "MOVING"
        self._timer = threading.Timer(seconds, self._finish, [cmd])
        self._timer.start()

    def _finish(self, cmd: str) -> None:
        self.state = {"OPEN": "OPEN", "CLOSE": "CLOSED"}.get(cmd, "STOPPED")
        self.out.put(f"DONE:{cmd}")

    def close(self) -> None:
        for t in (self._timer, self._boot, self._vac, self._grip):
            if t:
                t.cancel()


# --------------------------------------------------------------------------
#  Real link
# --------------------------------------------------------------------------
class MegaLink:
    """Open a port, send commands, collect replies in `self.lines`."""

    def __init__(self, baud: int = SERIAL_BAUD):
        self.baud = baud
        self.lines: queue.Queue[str] = queue.Queue()
        self.port: str | None = None
        self._ser = None
        self._sim: _Simulator | None = None
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    @property
    def connected(self) -> bool:
        return self._sim is not None or (self._ser is not None and self._ser.is_open)

    def connect(self, port: str) -> None:
        self.disconnect()
        if port == SIM_PORT:
            self._sim = _Simulator(self.lines)
            self.port = port
            return
        if serial is None:
            raise RuntimeError("pyserial is not installed - run:  pip install pyserial")
        # Opening the port pulls DTR low, which resets the Mega (auto-reset).
        # The bootloader runs for ~1.5 s, then the sketch prints READY.
        self._ser = serial.Serial(port, self.baud, timeout=0.1)
        self._ser.reset_input_buffer()   # drop any bootloader noise
        self.port = port
        self._stop.clear()
        self._thread = threading.Thread(target=self._read_loop, args=(self._ser,), daemon=True)
        self._thread.start()

    def disconnect(self) -> None:
        self._stop.set()
        if self._sim is not None:
            self._sim.close()
            self._sim = None
        if self._ser is not None:
            try:
                self._ser.close()
            except Exception:
                pass
            self._ser = None
        self.port = None

    def send(self, command: str) -> None:
        line = command.strip().upper()
        if self._sim is not None:
            self._sim.handle(line)
            return
        if not self.connected:
            raise RuntimeError("Arduino Mega is not connected")
        self._ser.write((line + "\n").encode("ascii"))

    # background reader: bytes -> complete lines -> queue
    def _read_loop(self, ser) -> None:
        buf = b""
        while not self._stop.is_set():
            try:
                chunk = ser.read(ser.in_waiting or 1)
            except Exception:
                if not self._stop.is_set():
                    self.lines.put("!! connection lost")
                break
            if not chunk:
                continue
            buf += chunk
            while b"\n" in buf:
                raw, buf = buf.split(b"\n", 1)
                text = raw.decode("utf-8", errors="replace").strip()
                if text:
                    self.lines.put(text)
