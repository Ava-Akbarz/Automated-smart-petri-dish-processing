# Automated smart petri dish processing
# Lab Scanner Control

A desktop station for handling petri dishes. The operator scans a dish's barcode label,
the software looks the dish up in a local SQLite database and shows its data, tells the
operator what to do next with the dish, and drives the dish-lid mechanism (servos, vacuum
release valve, gripper) through an Arduino Mega 2560.

Built with Python, [CustomTkinter](https://github.com/TomSchimansky/CustomTkinter),
[pySerial](https://github.com/pyserial/pyserial) and SQLite.

---

## Features

- **Barcode lookup**: a Datalogic Magellan 1500i (keyboard-wedge mode) scans the dish label, and
  the dish's record (sample ID, batch, test material, medium, antibiotic, manipulation
  method, manufacturer, ...) is shown on screen.
- **Next step for the dish**: each dish can carry an instruction (e.g. *"Lower incubation
  temperature to 30 °C"*). The operator ticks **"Manipulation done in this scan cycle"**
  and can leave **notes for next time**. Both are saved to the database and shown again
  the next time the dish is scanned.
- **Scanner lock**: once a dish is found, further scans are ignored until the lid has
  closed (cycle complete) or the operator presses **Next dish**, so the data on screen
  always belongs to the dish in the station.
- **4-step guided cycle**: Scan label → Open lid → Inspect dish → Close & confirm.
- **Mechanism control**: OPEN, CLOSE, STOP, STATUS, RELEASE VACUUM, RELEASE GRIPPER.
- **Operator sign-in**: the mechanism buttons stay disabled until a valid Employee ID is entered.
- **Retry on unknown labels**: a label gets a configurable number of scans before the
  "not in database" error.
- **Automatic logout** after a period of inactivity, with an "Extend session" warning.
- **Audit trail**: every scan is written to `scan_log`. The **Scan History** page
  supports search and a found / not-found filter.
- **Simulator mode**: test everything without the Arduino by choosing
  *"Simulator (no hardware)"* as the port.

---

## Hardware

| Part | Purpose |
|---|---|
| Datalogic Magellan 1500i (USB, keyboard-wedge mode) | Reads the dish labels |
| Arduino Mega 2560 (or clone with CH340 / FTDI / CP2102) | Drives the mechanism over USB serial (115200 baud) |
| Servo(s) on pin 10 | Lid open / close |
| Servo on pin 11 | Gripper |
| Relay / MOSFET module on pin 7 + solenoid valve | Vacuum release |
| External 5 V supply | Powers the servos (shared GND with the Mega) |

Pins, angles and timings are set at the top of
[`arduino_mega_firmware/arduino_mega_firmware.ino`](arduino_mega_firmware/arduino_mega_firmware.ino).

---

## Project structure

```
.
├── gui.py                     # Main application (desktop window)
├── database.py                # All SQL lives here (Label, LabelDatabase)
├── mega_link.py               # USB-serial link to the Arduino + built-in simulator
├── config.py                  # Operators, scan attempts, baud rate, inactivity timeout
├── schema.sql                 # Database structure + demo data
├── init_db.py                 # Creates / upgrades lab_inventory.db from schema.sql
├── scanner.py                 # Older console-only version of the scan station
├── requirements.txt
└── arduino_mega_firmware/
    └── arduino_mega_firmware.ino
```

---

## Installation

Requires **Python 3.9+** (developed on Windows).

```bash
git clone <your-repo-url>
cd <repo-folder>
pip install -r requirements.txt
python init_db.py          # creates lab_inventory.db with the demo dishes
python gui.py
```

`python init_db.py --reset` deletes the database and starts fresh.

### Arduino

1. Open `arduino_mega_firmware/arduino_mega_firmware.ino` in the Arduino IDE.
2. **Tools → Board → Arduino Mega or Mega 2560**, processor **ATmega2560**, pick the COM port.
3. Upload. Close the Serial Monitor afterwards, because only one program can use the COM port.

### Barcode scanner

Set the Magellan 1500i to **USB keyboard (HID) mode** with an **Enter** suffix after each
code. The scanned text must match the `code` column in the database exactly.

---

## Usage

1. Start `python gui.py`.
2. Pick the Arduino's COM port (or **Simulator (no hardware)**) and press **Connect**.
3. Enter your **Employee ID** and press **Sign in**.
4. Click into the scan field and scan a dish label.
5. Read the dish data and the **Next step** panel.
6. Press **OPEN**, do the manipulation, tick **Manipulation done in this scan cycle**,
   and write a note if needed (**Save note** or Ctrl+Enter).
7. Press **CLOSE**. When the lid reports closed, the cycle is complete and the scanner
   unlocks for the next dish.

Use **⟲ Next dish** to unlock the scanner by hand (wrong dish, cancelled cycle, no board).

---

## Database

`lab_inventory.db` is a plain SQLite file. Edit it with
[DB Browser for SQLite](https://sqlitebrowser.org/). Remember to click **Write Changes**,
because unsaved changes lock the file and the app will show "database locked".

### `labels`: one row per dish

| Column | Description |
|---|---|
| `code` | Exact barcode text (primary key) |
| `sample_id`, `batch_number`, `test_material_number` | Identification |
| `medium`, `contains_antibiotic`, `manipulation_method` | Dish contents / handling |
| `dish_manufacturer`, `handling_company` | Origin |
| `scanned_by`, `last_scanned_at`, `created_at` | Filled in automatically |
| `next_step` | **Instruction shown to the operator. Write this in DB Browser.** |
| `next_step_done`, `next_step_done_by`, `next_step_done_at` | Set by the "done" tick box |
| `operator_notes`, `notes_updated_by`, `notes_updated_at` | Set by the notes box |

When you write a new `next_step` for a dish, set `next_step_done` back to `0` so the
next operator starts with an empty tick box.

Columns you add yourself in DB Browser show up on the dish card automatically.
Older databases are upgraded when the app starts (missing columns are added and
existing data is left untouched).

### `scan_log`: audit trail

One row per scan: `code`, `operator_id`, `found` (1/0), `scanned_at` (UTC; shown in local time).

---

## Configuration (`config.py`)

| Setting | Meaning |
|---|---|
| `VALID_EMPLOYEES` | Employee ID → display name of everyone allowed to sign in |
| `MAX_ATTEMPTS` | Scans per unknown label before the error card |
| `SERIAL_BAUD` | Must match `BAUD` in the firmware |
| `INACTIVITY_TIMEOUT_MIN` | Minutes without input before automatic logout |
| `LOGOUT_WARNING_SEC` | Seconds before logout that the warning pop-up appears |

---

## Serial protocol

One text line per message, newline-terminated.

| Laptop → Mega | Mega → Laptop |
|---|---|
| `PING` | `PONG` |
| `OPEN` / `CLOSE` | `OK:OPEN` then `DONE:OPEN` / `OK:CLOSE` then `DONE:CLOSE` |
| `STOP` | `OK:STOP` |
| `STATUS` | `STATE:OPEN` / `CLOSED` / `MOVING` / `STOPPED` |
| `RELEASE_VACUUM` | `OK:RELEASE_VACUUM` then `DONE:RELEASE_VACUUM` |
| `RELEASE_GRIPPER` | `OK:RELEASE_GRIPPER` then `DONE:RELEASE_GRIPPER` |
| `ANGLE <0-180>` | `OK:ANGLE` then `DONE:ANGLE` (calibration) |

The board prints `READY` after every boot. The Mega resets when the COM port is opened, so
`READY` arrives about 2 s after **Connect**.

The GUI also understands `ESTOP:ACTIVE`, `ESTOP:RELEASED`, `ERR:ESTOP`, `ERR:BUSY`,
`ERR:NO_DISH` and `FAIL:<command>` for firmware versions with an E-stop and dish sensors.

---

## Troubleshooting

| Problem | Fix |
|---|---|
| "Database not found" | Run `python init_db.py` |
| "Database locked" | In DB Browser press **Write Changes** (Ctrl+S) or close it |
| Label not found although it exists | The `code` must match the scanned text exactly (spaces, case) |
| Cannot open COM port | Close the Arduino Serial Monitor; install the CH340 driver for clones |
| Board resets when servos move | Power the servos from an external 5 V supply, not the Mega |
| Scans are ignored | The scanner is locked to the current dish. Close the lid or press **Next dish** |
