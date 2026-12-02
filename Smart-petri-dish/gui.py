"""Lab Scanner Control - desktop window.

Left panel : Arduino Mega (USB) connection, mechanism buttons, operator card,
             History button at the bottom
Station    : 4-step progress bar, label scan with database lookup, result card, event log
History    : every scan stored in scan_log, newest first, with search and result filter

Run:    python gui.py
Needs:  pip install -r requirements.txt     (customtkinter + pyserial)

Rules implemented here
  * OPEN / CLOSE / STOP / STATUS / RELEASE VACUUM stay disabled until an Employee ID is confirmed.
  * A label gets MAX_ATTEMPTS scans; afterwards the red "not in database" card appears.
  * Every scan is written to scan_log; every command and every Arduino Mega reply is logged.
  * Pick "Simulator (no hardware)" as the port to try everything without the board.
  * No key press, click or mouse movement for INACTIVITY_TIMEOUT_MIN minutes logs the
    operator out. LOGOUT_WARNING_SEC before that, a pop-up offers "Extend session".
  * The History page is only visible while an operator is signed in.
"""
from __future__ import annotations

import datetime as dt
import queue
import time
import tkinter as tk

import customtkinter as ctk

from config import (INACTIVITY_TIMEOUT_MIN, LOGOUT_WARNING_SEC, MAX_ATTEMPTS,
                    VALID_EMPLOYEES)
from database import DatabaseLocked, LabelDatabase
from mega_link import SIM_PORT, MegaLink, available_ports, guess_mega_port

ctk.set_appearance_mode("light")
ctk.set_default_color_theme("blue")

APP_VERSION = "v2.2"

# ---------------------------------------------------------------------------
#  palette - light blue surfaces in several shades of blue.
#  Buttons are coloured by what they do:
#    navy          = main actions (Connect, Sign in, Scan History)
#    green / red   = OPEN / CLOSE (go / undo, like a traffic light)
#    amber         = STOP (caution)
#    slate         = STATUS (just a question, changes nothing)
#    sky / indigo  = RELEASE VACUUM / RELEASE GRIPPER (release actions)
# ---------------------------------------------------------------------------
BLUE_BG    = "#E3EFFA"    # window background
BLUE_CARD  = "#F2F8FD"    # cards
BLUE_MID   = "#CFE2F5"    # mechanism card, secondary buttons
BLUE_INPUT = "#FFFFFF"    # input fields, log text area
BLUE_LINE  = "#B4CFEA"    # borders, separators
NAVY       = "#1E4E8C"    # main buttons
NAVY_HOVER = "#173F72"
STEEL      = "#5E86B5"    # pending steps, muted accents

BG = BLUE_BG
PANEL = BLUE_BG
CARD = BLUE_CARD
CARD_CTRL = BLUE_CARD
CARD_MECH = BLUE_MID
CARD_OP = BLUE_CARD
CARD_LOG = BLUE_CARD
LOG_INNER = BLUE_INPUT
CARD_INNER = BLUE_INPUT
LINE = BLUE_LINE
TEXT = "#14304F"
MUTED = "#4F6E92"
INK = "#FFFFFF"           # text on navy / coloured buttons

ACCENT, ACCENT_HOVER, ACCENT_DIM = NAVY, NAVY_HOVER, "#BFD8F2"
GREEN, GREEN_HOVER = "#23845C", "#1B6B4A"  # found / OK
RED = "#C0392B"                            # errors
AMBER = "#A86A00"                          # warnings
GREY, GREY_HOVER = BLUE_MID, "#BBD5EF"     # secondary buttons (Refresh, Disconnect ...)

# Mechanism buttons - colour = meaning (see top of this block).
#             fill       hover      border     text
TONES = {
    "open":    ("#2E9B6A", "#25845A", "#2E9B6A", INK),
    "close":   ("#D9534F", "#C04440", "#D9534F", INK),
    "stop":    ("#F0AD3E", "#DE9A2B", "#F0AD3E", "#3A2600"),
    "status":  ("#6B8AB0", "#5A789D", "#6B8AB0", INK),
    "vacuum":  ("#4BA3D9", "#3A90C5", "#4BA3D9", INK),
    "gripper": ("#5B6CC9", "#4B5BB3", "#5B6CC9", INK),
}
# Disabled (nobody signed in): flat pale blue so it is obvious the buttons are off
DISABLED_FILL, DISABLED_BORDER, TEXT_DISABLED = "#DCE8F5", "#C8DAEE", "#93A9C4"
ON_DARK: dict = {}        # mechanism card is light - status colours unchanged

PILL_OK_BG, PILL_OK_FG = "#D3EFE2", "#1B6B4A"
PILL_BAD_BG, PILL_BAD_FG = "#F8DAD7", "#A93226"

IDLE_LIMIT_SEC = INACTIVITY_TIMEOUT_MIN * 60
HISTORY_LIMIT = 200          # rows shown on the History page (newest first)

STEPS = ("Scan label", "Open lid", "Inspect dish", "Close & confirm")
STEP_HINTS = (
    "Scan the label of the petri dish",
    "Label found - press OPEN to lift the lid",
    "Inspect the dish, then press CLOSE",
    "Closing the lid …",
    "Cycle complete - scan the next label",
)


def now() -> str:
    return dt.datetime.now().strftime("%H:%M:%S")


def utc_to_local(stamp: str) -> str:
    """scan_log.scanned_at is UTC (SQLite datetime('now')); show it in local time."""
    try:
        t = dt.datetime.strptime(stamp, "%Y-%m-%d %H:%M:%S").replace(tzinfo=dt.timezone.utc)
        return t.astimezone().strftime("%Y-%m-%d %H:%M:%S")
    except (TypeError, ValueError):
        return stamp or "-"


def initials(name: str) -> str:
    words = [w for w in name.replace(".", " ").split() if w.lower() not in ("dr", "tech", "prof")]
    return ("".join(w[0] for w in words[:2]) or name[:2]).upper()


# ---------------------------------------------------------------------------
#  4-step progress bar
# ---------------------------------------------------------------------------
class Stepper(ctk.CTkFrame):
    """(1) Scan label ─── (2) Open lid ─── (3) Inspect dish ─── (4) Close & confirm"""

    def __init__(self, master, steps: tuple[str, ...], font_step: ctk.CTkFont, **kw) -> None:
        super().__init__(master, corner_radius=12, fg_color=CARD_CTRL, **kw)
        self.circles: list[ctk.CTkLabel] = []
        self.names: list[ctk.CTkLabel] = []
        self.lines: list[ctk.CTkFrame] = []
        col = 0
        for i, name in enumerate(steps):
            circle = ctk.CTkLabel(self, text=str(i + 1), width=34, height=34, corner_radius=17,
                                  font=font_step)
            circle.grid(row=0, column=col, padx=(14 if i == 0 else 6, 8), pady=12)
            label = ctk.CTkLabel(self, text=name, font=font_step)
            label.grid(row=0, column=col + 1, padx=(0, 10), pady=12, sticky="w")
            self.circles.append(circle)
            self.names.append(label)
            col += 2
            if i < len(steps) - 1:
                line = ctk.CTkFrame(self, height=2, fg_color=LINE, corner_radius=0)
                line.grid(row=0, column=col, sticky="ew", padx=4)
                self.grid_columnconfigure(col, weight=1, minsize=24)
                self.lines.append(line)
                col += 1
        self.grid_columnconfigure(col - 1, pad=14)
        self.set_step(0)

    def set_step(self, current: int) -> None:
        """current = index of the active step; len(steps) = everything done."""
        for i, (circle, label) in enumerate(zip(self.circles, self.names)):
            if i < current:                                   # done
                circle.configure(text="✓", fg_color=ACCENT, text_color=INK)
                label.configure(text_color=TEXT)
            elif i == current:                                # active
                circle.configure(text=str(i + 1), fg_color=ACCENT_DIM, text_color=ACCENT)
                label.configure(text_color=ACCENT)
            else:                                             # pending
                circle.configure(text=str(i + 1), fg_color=GREY, text_color=MUTED)
                label.configure(text_color=MUTED)
        for i, line in enumerate(self.lines):
            line.configure(fg_color=ACCENT if i < current else LINE)


class OnDarkLabel(ctk.CTkLabel):
    """Label on a dark card: status colours are swapped for their light versions (ON_DARK)."""

    def configure(self, require_redraw=False, **kwargs):
        if "text_color" in kwargs:
            kwargs["text_color"] = ON_DARK.get(kwargs["text_color"], kwargs["text_color"])
        super().configure(require_redraw=require_redraw, **kwargs)


class App(ctk.CTk):
    # ------------------------------------------------------------------ setup
    def __init__(self) -> None:
        super().__init__(fg_color=BG)
        self.title("Lab Scanner Control")
        self.geometry("1220x800")
        self.minsize(1100, 760)

        self.operator: str | None = None
        self.attempts = 0
        self.step = 0                            # progress bar: index into STEPS (4 = done)
        self.current_code: str | None = None     # label of the dish in the current cycle
        self.scan_locked = False                 # True from "label found" until the cycle is complete
        self.page = "station"
        self.last_activity = time.monotonic()   # updated by every key press, click and mouse move
        self.idle_dialog: ctk.CTkToplevel | None = None
        self.idle_msg: ctk.CTkLabel | None = None
        self.idle_countdown_job: str | None = None
        self.history_job: str | None = None
        self.board_reason_shown = False         # an ERR:<reason> line came just before FAIL:
        self.link = MegaLink()
        self.db: LabelDatabase | None = None
        self.db_error = ""
        try:
            self.db = LabelDatabase()
        except FileNotFoundError as err:
            self.db_error = str(err)

        self.font_title = ctk.CTkFont(size=22, weight="bold")
        self.font_brand = ctk.CTkFont(size=17, weight="bold")
        self.font_section = ctk.CTkFont(size=12, weight="bold")
        self.font_body = ctk.CTkFont(size=14)
        self.font_big = ctk.CTkFont(size=16, weight="bold")
        self.font_nav = ctk.CTkFont(size=15, weight="bold")
        self.font_step = ctk.CTkFont(size=14, weight="bold")
        self.font_mono = ctk.CTkFont(family="Consolas", size=12)

        self._build()
        self.protocol("WM_DELETE_WINDOW", self._on_close)
        self.after(100, self._poll_board)

        # Any input anywhere in the app counts as activity (the barcode scanner types keys too).
        for event in ("<KeyPress>", "<ButtonPress>", "<Motion>", "<MouseWheel>"):
            self.bind_all(event, self._on_activity, add="+")
        self.after(1000, self._check_idle)

        if self.db is None:
            self.log(self.db_error, level="error")
            self.show_card("error", "DATABASE NOT FOUND", [("Fix", "run  python init_db.py  and restart")])
        else:
            self.log(f"Database {self.db.path.name} opened - {self.db.count()} label(s) registered")
        self._focus_login()

    # =================================================================== layout
    def _build(self) -> None:
        self.grid_columnconfigure(0, weight=0)
        self.grid_columnconfigure(1, weight=1)
        self.grid_rowconfigure(0, weight=1)
        self._build_left_panel()

        content = ctk.CTkFrame(self, fg_color="transparent")
        content.grid(row=0, column=1, sticky="nsew")
        content.grid_columnconfigure(0, weight=1)
        content.grid_rowconfigure(0, weight=1)
        self.pages = {
            "station": self._build_station(content),
            "history": self._build_history(content),
        }
        for frame in self.pages.values():
            frame.grid(row=0, column=0, sticky="nsew", padx=18, pady=18)
        self.show_page("station")

    def _entry(self, parent, **kw) -> ctk.CTkEntry:
        return ctk.CTkEntry(parent, fg_color=CARD_INNER, border_color=LINE, text_color=TEXT, **kw)

    def _tone_button(self, parent, text: str, tone: str, cmd: str, **kw) -> ctk.CTkButton:
        fill, hover, border, fg = TONES[tone]
        btn = ctk.CTkButton(parent, text=text, fg_color=fill, hover_color=hover, border_width=1,
                            border_color=border, text_color=fg, text_color_disabled=TEXT_DISABLED,
                            command=lambda: self.send_command(cmd), **kw)
        btn.tone = tone
        return btn

    def _card(self, parent, title: str, row: int, fg: str = CARD, title_color: str = MUTED) -> ctk.CTkFrame:
        frame = ctk.CTkFrame(parent, corner_radius=12, fg_color=fg)
        frame.grid(row=row, column=0, padx=14, pady=(0, 10), sticky="ew")
        frame.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(frame, text=title, font=self.font_section, text_color=title_color, anchor="w").grid(
            row=0, column=0, padx=14, pady=(8, 2), sticky="ew")
        return frame

    # -------------------------------------------------------------- left panel
    def _build_left_panel(self) -> None:
        """Arduino -> mechanism buttons -> operator, History button at the bottom."""
        side = ctk.CTkFrame(self, width=310, corner_radius=0, fg_color=PANEL)
        side.grid(row=0, column=0, sticky="nsew")
        side.grid_propagate(False)
        side.grid_columnconfigure(0, weight=1)
        side.grid_rowconfigure(4, weight=1)          # spacer above the History button

        # brand
        brand = ctk.CTkFrame(side, fg_color="transparent")
        brand.grid(row=0, column=0, padx=16, pady=(14, 10), sticky="ew")
        ctk.CTkLabel(brand, text="◉", width=34, height=34, corner_radius=9, fg_color=ACCENT,
                     text_color=INK, font=self.font_big).grid(row=0, column=0, padx=(0, 10))
        ctk.CTkLabel(brand, text="Lab Scanner", font=self.font_brand, text_color=TEXT, anchor="w").grid(
            row=0, column=1, sticky="w")
        ctk.CTkLabel(brand, text=APP_VERSION, text_color=MUTED, anchor="w").grid(
            row=0, column=2, padx=(8, 0), sticky="w")

        # ---- 1. controller: Arduino Mega --------------------------------------
        board = self._card(side, "CONTROLLER  ·  ARDUINO MEGA", row=1, fg=CARD_CTRL)
        self.port_var = tk.StringVar(value=guess_mega_port() or SIM_PORT)
        self.port_menu = ctk.CTkOptionMenu(board, values=available_ports(), variable=self.port_var, height=32,
                                           fg_color=CARD_INNER, button_color=GREY, button_hover_color=GREY_HOVER,
                                           text_color=TEXT, dropdown_fg_color=CARD, dropdown_hover_color=GREY,
                                           dropdown_text_color=TEXT)
        self.port_menu.grid(row=1, column=0, padx=14, pady=(2, 6), sticky="ew")
        row = ctk.CTkFrame(board, fg_color="transparent")
        row.grid(row=2, column=0, padx=14, pady=(0, 6), sticky="ew")
        row.grid_columnconfigure((0, 1), weight=1)
        self.btn_connect = ctk.CTkButton(row, text="Connect", height=32, command=self.toggle_connection)
        self.btn_connect.grid(row=0, column=0, padx=(0, 4), sticky="ew")
        ctk.CTkButton(row, text="Refresh", height=32, fg_color=GREY, hover_color=GREY_HOVER, text_color=TEXT,
                      command=self.refresh_ports).grid(row=0, column=1, padx=(4, 0), sticky="ew")
        self.board_status = ctk.CTkLabel(board, text="●  Disconnected", text_color=MUTED, anchor="w")
        self.board_status.grid(row=3, column=0, padx=14, pady=(0, 8), sticky="ew")
        self._set_connected(False)
        self.refresh_ports()

        # ---- 2. mechanism buttons ---------------------------------------------
        mech = self._card(side, "MECHANISM", row=2, fg=CARD_MECH, title_color=MUTED)
        self.btn_open = self._tone_button(mech, "▲  OPEN", "open", "OPEN", height=42, font=self.font_big)
        self.btn_open.grid(row=1, column=0, padx=14, pady=(2, 6), sticky="ew")
        self.btn_close = self._tone_button(mech, "▼  CLOSE", "close", "CLOSE", height=42, font=self.font_big)
        self.btn_close.grid(row=2, column=0, padx=14, pady=(0, 6), sticky="ew")
        row2 = ctk.CTkFrame(mech, fg_color="transparent")
        row2.grid(row=3, column=0, padx=14, pady=(0, 6), sticky="ew")
        row2.grid_columnconfigure((0, 1), weight=1)
        self.btn_stop = self._tone_button(row2, "■  STOP", "stop", "STOP", height=32)
        self.btn_stop.grid(row=0, column=0, padx=(0, 4), sticky="ew")
        self.btn_status = self._tone_button(row2, "?  STATUS", "status", "STATUS", height=32)
        self.btn_status.grid(row=0, column=1, padx=(4, 0), sticky="ew")
        self.btn_vacuum = self._tone_button(mech, "⇡  RELEASE VACUUM", "vacuum", "RELEASE_VACUUM",
                                            height=36, font=self.font_big)
        self.btn_vacuum.grid(row=4, column=0, padx=14, pady=(0, 6), sticky="ew")
        self.btn_gripper = self._tone_button(mech, "✥  RELEASE GRIPPER", "gripper", "RELEASE_GRIPPER",
                                             height=36, font=self.font_big)
        self.btn_gripper.grid(row=5, column=0, padx=14, pady=(0, 6), sticky="ew")
        self.mech_status = OnDarkLabel(mech, text="State: unknown", text_color=MUTED, anchor="w",
                                        wraplength=260, justify="left")
        self.mech_status.grid(row=6, column=0, padx=14, pady=(0, 8), sticky="ew")
        self._set_mechanism_enabled(False)

        # ---- 3. operator (personnel) ------------------------------------------
        emp = ctk.CTkFrame(side, corner_radius=12, fg_color=CARD_OP)
        emp.grid(row=3, column=0, padx=14, pady=(0, 10), sticky="ew")
        emp.grid_columnconfigure(0, weight=1)

        # (a) signed out: login form
        self.login_view = ctk.CTkFrame(emp, fg_color="transparent")
        self.login_view.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(self.login_view, text="OPERATOR", font=self.font_section, text_color=MUTED,
                     anchor="w").grid(row=0, column=0, columnspan=2, padx=14, pady=(8, 4), sticky="ew")
        self.emp_entry = self._entry(self.login_view, placeholder_text="Employee ID",
                                     font=self.font_body, height=34)
        self.emp_entry.grid(row=1, column=0, padx=(14, 6), pady=(0, 6), sticky="ew")
        self.emp_entry.bind("<Return>", lambda e: self.confirm_operator())
        ctk.CTkButton(self.login_view, text="Sign in", width=84, height=34, font=self.font_section,
                      fg_color=NAVY, hover_color=NAVY_HOVER, text_color=INK,
                      command=self.confirm_operator).grid(row=1, column=1, padx=(0, 14), pady=(0, 6))
        self.op_status = ctk.CTkLabel(self.login_view, text="Not signed in", text_color=MUTED,
                                      anchor="w", wraplength=260, justify="left")
        self.op_status.grid(row=2, column=0, columnspan=2, padx=14, pady=(0, 8), sticky="ew")

        # (b) signed in: avatar, name, ID, Sign out
        self.profile_view = ctk.CTkFrame(emp, fg_color="transparent")
        self.profile_view.grid_columnconfigure(1, weight=1)
        self.avatar = ctk.CTkLabel(self.profile_view, text="", width=44, height=44, corner_radius=22,
                                   fg_color=ACCENT_DIM, text_color=ACCENT, font=self.font_big)
        self.avatar.grid(row=0, column=0, rowspan=2, padx=(14, 10), pady=12)
        self.emp_name = ctk.CTkLabel(self.profile_view, text="", font=self.font_big, text_color=TEXT, anchor="w",
                                     justify="left", wraplength=130)
        self.emp_name.grid(row=0, column=1, pady=(12, 0), sticky="sw")
        self.emp_id = ctk.CTkLabel(self.profile_view, text="", text_color=MUTED, anchor="w")
        self.emp_id.grid(row=1, column=1, pady=(0, 12), sticky="nw")
        ctk.CTkButton(self.profile_view, text="Sign out", width=80, height=30, fg_color="transparent",
                      border_width=1, border_color=LINE, hover_color=GREY, text_color=TEXT,
                      command=self.logout).grid(row=0, column=2, rowspan=2, padx=(6, 14))

        self._show_employee_card()

        # ---- 4. History button (bottom) ---------------------------------------
        self.btn_history = ctk.CTkButton(side, text="☰   Scan History", anchor="w", height=42,
                                         corner_radius=10, font=self.font_nav, fg_color=NAVY,
                                         border_width=0, hover_color=NAVY_HOVER,
                                         text_color=INK, command=self.toggle_history)
        self.btn_history.grid(row=5, column=0, padx=14, pady=(0, 14), sticky="ew")

    # ---------------------------------------------------------------- station
    def _build_station(self, parent) -> ctk.CTkFrame:
        page = ctk.CTkFrame(parent, fg_color="transparent")
        page.grid_columnconfigure(0, weight=1)
        page.grid_rowconfigure(4, weight=3)
        page.grid_rowconfigure(6, weight=2)

        head = ctk.CTkFrame(page, fg_color="transparent")
        head.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        ctk.CTkLabel(head, text="Station", font=self.font_title, text_color=TEXT).pack(side="left")
        self.head_info = ctk.CTkLabel(head, text="Magellan 1500i  ·  keyboard mode", text_color=MUTED)
        self.head_info.pack(side="right")

        self.stepper = Stepper(page, STEPS, self.font_step)
        self.stepper.grid(row=1, column=0, sticky="ew")
        self.step_hint = ctk.CTkLabel(page, text=STEP_HINTS[0], text_color=MUTED, anchor="w")
        self.step_hint.grid(row=2, column=0, padx=6, pady=(4, 8), sticky="ew")

        scan = ctk.CTkFrame(page, corner_radius=12, fg_color=CARD_CTRL)
        scan.grid(row=3, column=0, sticky="ew", pady=(0, 12))
        scan.grid_columnconfigure(0, weight=1)
        self.scan_entry = self._entry(scan, placeholder_text="Click here, then scan a label  (or type the code and press Enter)",
                                      font=ctk.CTkFont(size=16), height=46)
        self.scan_entry.grid(row=0, column=0, padx=14, pady=(14, 6), sticky="ew")
        self.scan_entry.bind("<Return>", self.on_scan)
        # Shown only while the scanner is locked to the current dish (manual override).
        self.btn_unlock = ctk.CTkButton(scan, text="⟲  Next dish", width=130, height=46, font=self.font_section,
                                        fg_color=AMBER, hover_color="#8C5800", text_color=INK,
                                        command=lambda: self.unlock_scanner("manual"))
        self.attempt_label = ctk.CTkLabel(scan, text=f"Attempt 1 / {MAX_ATTEMPTS}", text_color=MUTED, anchor="w")
        self.attempt_label.grid(row=1, column=0, columnspan=2, padx=16, pady=(0, 12), sticky="w")

        self.card = ctk.CTkFrame(page, corner_radius=12, fg_color=CARD)
        self.card.grid(row=4, column=0, sticky="nsew", pady=(0, 12))
        self.card.grid_columnconfigure(0, weight=1)
        self.card_title = ctk.CTkLabel(self.card, text="Waiting for a scan …", font=self.font_big, text_color=MUTED, anchor="w")
        self.card_title.grid(row=0, column=0, padx=16, pady=(14, 6), sticky="ew")
        self.card_rows = ctk.CTkFrame(self.card, fg_color="transparent")
        self.card_rows.grid(row=1, column=0, padx=16, pady=(0, 14), sticky="nsew")
        self.card_rows.grid_columnconfigure(1, weight=1)

        self._build_next_step(page, row=5)

        logf = ctk.CTkFrame(page, corner_radius=12, fg_color=CARD_LOG)
        logf.grid(row=6, column=0, sticky="nsew")
        logf.grid_columnconfigure(0, weight=1)
        logf.grid_rowconfigure(1, weight=1)
        ctk.CTkLabel(logf, text="EVENT LOG", font=self.font_section, text_color=MUTED, anchor="w").grid(
            row=0, column=0, padx=16, pady=(10, 2), sticky="ew")
        self.logbox = ctk.CTkTextbox(logf, font=self.font_mono, fg_color=LOG_INNER, text_color=TEXT,
                                     scrollbar_button_color=LINE, scrollbar_button_hover_color=MUTED, state="disabled", wrap="word", height=60)
        self.logbox.grid(row=1, column=0, padx=12, pady=(0, 12), sticky="nsew")
        return page

    # -------------------------------------------------------------- next step
    def _build_next_step(self, page, row: int) -> None:
        """NEXT STEP panel: instruction from the DB, 'done' tick and operator notes.

        Left : the dish's next_step cell + "Done in this scan cycle" checkbox
        Right: operator_notes (pre-filled with the saved note) + Save note
        Both are written to the labels row, so the next scan shows them again.
        """
        box = ctk.CTkFrame(page, corner_radius=12, fg_color=CARD)
        box.grid(row=row, column=0, sticky="ew", pady=(0, 12))
        box.grid_columnconfigure(0, weight=1, uniform="ns")
        box.grid_columnconfigure(1, weight=1, uniform="ns")

        left = ctk.CTkFrame(box, fg_color="transparent")
        left.grid(row=0, column=0, padx=(16, 8), pady=(8, 8), sticky="nsew")
        left.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(left, text="NEXT STEP FOR THIS DISH", font=self.font_section, text_color=MUTED,
                     anchor="w").grid(row=0, column=0, sticky="ew")
        self.ns_text = ctk.CTkLabel(left, text="Scan a label to see its next step", font=self.font_big,
                                    text_color=MUTED, anchor="w", justify="left", wraplength=380)
        self.ns_text.grid(row=1, column=0, pady=(2, 4), sticky="ew")
        self.ns_done_var = tk.BooleanVar(value=False)
        self.ns_done = ctk.CTkCheckBox(left, text="Manipulation done in this scan cycle", font=self.font_body,
                                       variable=self.ns_done_var, text_color=TEXT, fg_color=GREEN,
                                       hover_color=GREEN_HOVER, border_color=STEEL,
                                       command=self.on_next_step_done)
        self.ns_done.grid(row=2, column=0, sticky="w")
        self.ns_done_info = ctk.CTkLabel(left, text="", text_color=MUTED, anchor="w")
        self.ns_done_info.grid(row=3, column=0, pady=(2, 0), sticky="ew")

        right = ctk.CTkFrame(box, fg_color="transparent")
        right.grid(row=0, column=1, padx=(8, 16), pady=(8, 8), sticky="nsew")
        right.grid_columnconfigure(0, weight=1)
        ctk.CTkLabel(right, text="NOTES FOR NEXT TIME", font=self.font_section, text_color=MUTED,
                     anchor="w").grid(row=0, column=0, columnspan=2, sticky="ew")
        self.ns_notes = ctk.CTkTextbox(right, height=50, font=self.font_body, fg_color=CARD_INNER,
                                       border_color=LINE, border_width=1, text_color=TEXT, wrap="word")
        self.ns_notes.grid(row=1, column=0, pady=(4, 4), sticky="ew")
        self.ns_notes.bind("<Control-Return>", lambda e: (self.on_save_notes(), "break")[1])
        self.ns_save = ctk.CTkButton(right, text="Save note", width=96, height=50, fg_color=NAVY,
                                     hover_color=NAVY_HOVER, text_color=INK, command=self.on_save_notes)
        self.ns_save.grid(row=1, column=1, padx=(8, 0), pady=(4, 4), sticky="n")
        self.ns_notes_info = ctk.CTkLabel(right, text="", text_color=MUTED, anchor="w")
        self.ns_notes_info.grid(row=2, column=0, columnspan=2, sticky="ew")
        self.show_next_step(None)

    def show_next_step(self, label) -> None:
        """Fill the NEXT STEP panel from a Label (None = no dish: clear and disable)."""
        self.ns_notes.configure(state="normal")
        self.ns_notes.delete("1.0", "end")
        if label is None:
            self.ns_text.configure(text="Scan a label to see its next step", text_color=MUTED)
            self.ns_done_var.set(False)
            self.ns_done_info.configure(text="")
            self.ns_notes_info.configure(text="")
            self.ns_done.configure(state="disabled")
            self.ns_notes.configure(state="disabled")
            self.ns_save.configure(state="disabled")
            return

        a = label.attributes
        if label.next_step:
            self.ns_text.configure(text=label.next_step, text_color=ACCENT)
        else:
            method = a.get("manipulation_method")
            self.ns_text.configure(
                text=f"No next step set  ·  method: {method}" if method else "No next step set for this dish",
                text_color=MUTED)
        self.ns_done_var.set(label.next_step_done)
        self.ns_done.configure(state="normal")
        self._set_done_info(label.next_step_done, a.get("next_step_done_by"), a.get("next_step_done_at"))
        self.ns_notes.insert("1.0", label.operator_notes)
        self.ns_save.configure(state="normal")
        by, at = a.get("notes_updated_by"), a.get("notes_updated_at")
        self.ns_notes_info.configure(text=f"Last saved by {by}  ·  {utc_to_local(at)}" if by else "No note yet")

    def _set_done_info(self, done: bool, by: str | None, at: str | None) -> None:
        if done:
            self.ns_done_info.configure(text=f"✔  Done by {by or '-'}  ·  {utc_to_local(at)}", text_color=GREEN)
        else:
            self.ns_done_info.configure(text="Not done yet", text_color=AMBER)

    def on_next_step_done(self) -> None:
        """Checkbox clicked: save the tick to the dish's row right away."""
        if not (self.current_code and self.operator and self.db):
            return
        done = self.ns_done_var.get()
        name = VALID_EMPLOYEES[self.operator]
        try:
            self.db.set_next_step_done(self.current_code, done, name)
            label = self.db.find(self.current_code)
        except DatabaseLocked as err:
            self.ns_done_var.set(not done)                     # not saved - undo the tick
            self.log(f"Next-step tick not saved: {err}", level="warn")
            return
        if label is not None:
            a = label.attributes
            self._set_done_info(label.next_step_done, a.get("next_step_done_by"), a.get("next_step_done_at"))
        self.log(f"Next step marked {'DONE' if done else 'NOT done'} for {self.current_code}",
                 level="ok" if done else "info")
        self.scan_entry.focus_set()

    def on_save_notes(self) -> None:
        if not (self.current_code and self.operator and self.db):
            return
        notes = self.ns_notes.get("1.0", "end").strip()
        try:
            self.db.save_notes(self.current_code, notes, VALID_EMPLOYEES[self.operator])
            label = self.db.find(self.current_code)
        except DatabaseLocked as err:
            self.ns_notes_info.configure(text="Not saved - database locked", text_color=RED)
            self.log(f"Note not saved: {err}", level="warn")
            return
        if label is not None:
            a = label.attributes
            self.ns_notes_info.configure(
                text=f"Saved by {a.get('notes_updated_by')}  ·  {utc_to_local(a.get('notes_updated_at'))}",
                text_color=GREEN)
        self.log(f"Note saved for {self.current_code}", level="ok")
        self.scan_entry.focus_set()                            # next barcode goes to the scan field

    # ---------------------------------------------------------------- history
    HIST_COLS = (("TIME", 170, 0), ("LABEL", 260, 3), ("OPERATOR", 170, 2), ("RESULT", 120, 0))

    def _hist_columns(self, frame) -> None:
        for i, (_, minsize, weight) in enumerate(self.HIST_COLS):
            frame.grid_columnconfigure(i, minsize=minsize, weight=weight)

    def _build_history(self, parent) -> ctk.CTkFrame:
        page = ctk.CTkFrame(parent, fg_color="transparent")
        page.grid_columnconfigure(0, weight=1)
        page.grid_rowconfigure(2, weight=1)

        head = ctk.CTkFrame(page, fg_color="transparent")
        head.grid(row=0, column=0, sticky="ew", pady=(0, 10))
        head.grid_columnconfigure(1, weight=1)
        ctk.CTkLabel(head, text="Scan History", font=self.font_title, text_color=TEXT).grid(row=0, column=0, sticky="w")
        self.hist_summary = ctk.CTkLabel(head, text="", text_color=MUTED)
        self.hist_summary.grid(row=0, column=1, padx=14, sticky="w")
        ctk.CTkButton(head, text="◂  Back to Station", width=150, height=32, fg_color="transparent",
                      border_width=1, border_color=LINE, hover_color=CARD, text_color=TEXT,
                      command=lambda: self.show_page("station")).grid(row=0, column=2, sticky="e")

        bar = ctk.CTkFrame(page, fg_color="transparent")
        bar.grid(row=1, column=0, sticky="ew", pady=(0, 10))
        bar.grid_columnconfigure(0, weight=1)
        self.hist_search = self._entry(bar, placeholder_text="Search label code or operator …", height=34)
        self.hist_search.grid(row=0, column=0, sticky="ew", padx=(0, 10))
        self.hist_search.bind("<KeyRelease>", lambda e: self._schedule_history_refresh())
        self.hist_filter = ctk.CTkSegmentedButton(bar, values=["All", "Found", "Not found"], height=34,
                                                  fg_color=CARD_INNER, unselected_color=CARD_INNER,
                                                  unselected_hover_color=GREY, selected_color=ACCENT_DIM,
                                                  selected_hover_color=GREY_HOVER, text_color=TEXT,
                                                  command=lambda v: self.refresh_history())
        self.hist_filter.set("All")
        self.hist_filter.grid(row=0, column=1, padx=(0, 10))
        ctk.CTkButton(bar, text="⟳  Refresh", width=100, height=34, fg_color=GREY, hover_color=GREY_HOVER,
                      text_color=TEXT, command=self.refresh_history).grid(row=0, column=2)

        table = ctk.CTkFrame(page, corner_radius=12, fg_color=CARD)
        table.grid(row=2, column=0, sticky="nsew")
        table.grid_columnconfigure(0, weight=1)
        table.grid_rowconfigure(1, weight=1)

        header = ctk.CTkFrame(table, fg_color="transparent")
        header.grid(row=0, column=0, sticky="ew", padx=(16, 34), pady=(12, 4))
        self._hist_columns(header)
        for i, (title, _, _) in enumerate(self.HIST_COLS):
            ctk.CTkLabel(header, text=title, font=self.font_section, text_color=MUTED, anchor="w").grid(
                row=0, column=i, sticky="w")
        ctk.CTkFrame(table, height=1, fg_color=LINE, corner_radius=0).grid(
            row=0, column=0, sticky="sew", padx=12)

        self.hist_rows = ctk.CTkScrollableFrame(table, fg_color="transparent", corner_radius=0,
                                                scrollbar_button_color=LINE, scrollbar_button_hover_color=GREY_HOVER)
        self.hist_rows.grid(row=1, column=0, sticky="nsew", padx=(16, 8), pady=(4, 6))
        self._hist_columns(self.hist_rows)

        self.hist_footer = ctk.CTkLabel(table, text="", text_color=MUTED, anchor="w")
        self.hist_footer.grid(row=2, column=0, padx=16, pady=(0, 10), sticky="ew")
        return page

    def _schedule_history_refresh(self) -> None:
        """Wait until typing pauses (or the scanner finishes) before querying."""
        if self.history_job is not None:
            self.after_cancel(self.history_job)
        self.history_job = self.after(300, self.refresh_history)

    def refresh_history(self) -> None:
        self.history_job = None
        for child in self.hist_rows.winfo_children():
            child.destroy()
        if not self.operator:
            self.hist_summary.configure(text="")
            self.hist_footer.configure(text="")
            ctk.CTkLabel(self.hist_rows, text="Sign in to view the scan history.", text_color=MUTED).grid(
                row=0, column=0, columnspan=4, pady=30, sticky="w")
            return
        if self.db is None:
            ctk.CTkLabel(self.hist_rows, text=self.db_error, text_color=RED, justify="left").grid(
                row=0, column=0, columnspan=4, pady=30, sticky="w")
            return

        search = self.hist_search.get().strip()
        found = {"Found": True, "Not found": False}.get(self.hist_filter.get())
        op_ids = tuple(i for i, n in VALID_EMPLOYEES.items() if search and search.lower() in n.lower())
        try:
            rows = self.db.scan_history(HISTORY_LIMIT, search, found, op_ids)
            shown_total = self.db.scan_count(search, found, op_ids)
            total = self.db.scan_count()
            ok = self.db.scan_count(found=True)
        except DatabaseLocked as err:
            ctk.CTkLabel(self.hist_rows, text=str(err), text_color=AMBER, wraplength=600, justify="left").grid(
                row=0, column=0, columnspan=4, pady=30, sticky="w")
            return

        rate = f"{ok / total * 100:.0f} %" if total else "-"
        self.hist_summary.configure(text=f"{total} scans  ·  {ok} found  ·  {total - ok} not found  ·  hit rate {rate}")

        if not rows:
            ctk.CTkLabel(self.hist_rows, text="No scans match.", text_color=MUTED).grid(
                row=0, column=0, columnspan=4, pady=30, sticky="w")
        for r, rec in enumerate(rows):
            grid_row = r * 2
            ctk.CTkLabel(self.hist_rows, text=utc_to_local(rec["scanned_at"]), font=self.font_mono,
                         text_color=MUTED, anchor="w").grid(row=grid_row, column=0, pady=7, sticky="w")
            ctk.CTkLabel(self.hist_rows, text=rec["code"], font=self.font_body, text_color=TEXT, anchor="w",
                         justify="left", wraplength=360).grid(row=grid_row, column=1, pady=7, padx=(0, 12), sticky="w")
            name = VALID_EMPLOYEES.get(rec["operator_id"], rec["operator_id"])
            ctk.CTkLabel(self.hist_rows, text=name, font=self.font_body, text_color=TEXT, anchor="w").grid(
                row=grid_row, column=2, pady=7, sticky="w")
            good = bool(rec["found"])
            ctk.CTkLabel(self.hist_rows, text="found" if good else "not found", corner_radius=8,
                         fg_color=PILL_OK_BG if good else PILL_BAD_BG,
                         text_color=PILL_OK_FG if good else PILL_BAD_FG,
                         font=self.font_section, height=28, width=90).grid(row=grid_row, column=3, pady=7, sticky="w")
            ctk.CTkFrame(self.hist_rows, height=1, fg_color=LINE, corner_radius=0).grid(
                row=grid_row + 1, column=0, columnspan=4, sticky="ew")

        more = f"latest {len(rows)} of {shown_total}" if shown_total > len(rows) else f"{shown_total}"
        self.hist_footer.configure(text=f"Showing {more} scan(s)  ·  times in local time")

    # ------------------------------------------------------------- navigation
    def toggle_history(self) -> None:
        self.show_page("station" if self.page == "history" else "history")

    def show_page(self, name: str) -> None:
        if name == "history" and not self.operator:
            self.log("Sign in to view the scan history", level="warn")
            self.op_status.configure(text="Sign in to view the scan history", text_color=AMBER)
            self._focus_login()
            return
        self.page = name
        self.pages[name].tkraise()
        on_history = name == "history"
        self.btn_history.configure(
            text="◂   Back to Station" if on_history else "☰   Scan History",
            fg_color=GREEN if on_history else NAVY,
            hover_color=GREEN_HOVER if on_history else NAVY_HOVER,
            text_color=INK if on_history else INK)
        if on_history:
            self.refresh_history()
            self.hist_search.focus_set()
        elif self.operator:
            self.scan_entry.focus_set()
        else:
            self._focus_login()

    # ----------------------------------------------------------- progress bar
    def set_step(self, step: int) -> None:
        self.step = step
        self.stepper.set_step(step)
        hint = STEP_HINTS[step]
        if self.current_code and 0 < step < len(STEPS):
            hint += f"   ·   {self.current_code}"
        self.step_hint.configure(text=hint, text_color=ACCENT if step == len(STEPS) else MUTED)

    # --------------------------------------------------------------- operator
    def _show_employee_card(self) -> None:
        if self.operator:
            self.login_view.grid_remove()
            self.profile_view.grid(row=0, column=0, padx=4, pady=4, sticky="ew")   # pad keeps the round corners
            name = VALID_EMPLOYEES[self.operator]
            self.avatar.configure(text=initials(name))
            self.emp_name.configure(text=name)
            self.emp_id.configure(text=self.operator)
        else:
            self.profile_view.grid_remove()
            self.login_view.grid(row=0, column=0, padx=4, pady=4, sticky="ew")

    def _focus_login(self) -> None:
        if not self.operator:
            self.emp_entry.focus_set()

    def confirm_operator(self) -> None:
        emp_id = self.emp_entry.get().strip()
        name = VALID_EMPLOYEES.get(emp_id)
        if not name:
            self.op_status.configure(text=f"✖  ID '{emp_id}' not recognized", text_color=RED)
            self.log(f"ACCESS DENIED for Employee ID '{emp_id}'", level="error")
            return
        self.operator = emp_id
        self.last_activity = time.monotonic()        # the idle timer starts at login
        self.emp_entry.delete(0, "end")
        self.op_status.configure(text="Not signed in", text_color=MUTED)
        self._show_employee_card()
        self._set_mechanism_enabled(True)
        self.current_code = None
        self.show_next_step(None)
        self.set_step(0)
        self.log(f"Access granted - {name} ({emp_id})", level="ok")
        self.show_page(self.page)

    def logout(self, reason: str = "manual") -> None:
        self._close_idle_dialog()
        if self.operator:
            name = VALID_EMPLOYEES[self.operator]
            if reason == "timeout":
                self.log(f"{name} logged out automatically after {INACTIVITY_TIMEOUT_MIN} min "
                         f"without activity", level="warn")
            else:
                self.log(f"{name} signed out")
        self.operator = None
        self.attempts = 0
        self.unlock_scanner("logout")
        self.current_code = None
        self.show_next_step(None)
        self._show_employee_card()
        self.op_status.configure(text="Not signed in", text_color=MUTED)
        self._set_mechanism_enabled(False)
        self._update_attempt_label()
        self.set_step(0)
        self.show_page("station")

    def _set_mechanism_enabled(self, enabled: bool) -> None:
        state = "normal" if enabled else "disabled"
        for b in (self.btn_open, self.btn_close, self.btn_stop, self.btn_status, self.btn_vacuum,
                  self.btn_gripper):
            fill, _, border, _ = TONES[b.tone]
            b.configure(state=state, fg_color=fill if enabled else DISABLED_FILL,
                        border_color=border if enabled else DISABLED_BORDER)
        if not enabled:
            self.mech_status.configure(text="Sign in with an Employee ID to use the mechanism", text_color=MUTED)
        elif self.mech_status.cget("text").startswith("Sign in"):
            self.mech_status.configure(text="State: unknown", text_color=MUTED)

    # ----------------------------------------------------------- Arduino Mega
    def refresh_ports(self) -> None:
        ports = available_ports()
        self.port_menu.configure(values=ports)
        if self.port_var.get() not in ports:
            self.port_var.set(ports[0])

    def toggle_connection(self) -> None:
        if self.link.connected:
            self.link.disconnect()
            self._set_connected(False)
            self.log("Arduino Mega disconnected")
            return
        port = self.port_var.get()
        try:
            self.link.connect(port)
        except Exception as err:  # port busy, missing driver, pyserial missing ...
            self.log(f"Could not open {port}: {err}", level="error")
            self.board_status.configure(text="●  Connection failed", text_color=RED)
            return
        self._set_connected(True)
        self.log(f"Opened {port} - waiting for the board to boot …")
        self.after(2500, lambda: self.link.connected and self.link.send("PING"))
        self.scan_entry.focus_set()

    def _set_connected(self, connected: bool) -> None:
        if connected:
            self.btn_connect.configure(text="Disconnect", fg_color=GREY, hover_color=GREY_HOVER, text_color=TEXT)
            self.board_status.configure(text=f"●  {self.link.port}", text_color=AMBER)
            self.port_menu.configure(state="disabled")
        else:
            self.btn_connect.configure(text="Connect", fg_color=NAVY, hover_color=NAVY_HOVER, text_color=INK)
            self.board_status.configure(text="●  Disconnected", text_color=MUTED)
            if self.operator:
                self.mech_status.configure(text="State: unknown", text_color=MUTED)
            self.port_menu.configure(state="normal")

    def send_command(self, cmd: str) -> None:
        if not self.operator:
            self.log("Sign in with an Employee ID first", level="warn")
            return
        if not self.link.connected:
            self.log(f"{cmd}: Arduino Mega is not connected - pick a port and press Connect", level="warn")
            self.board_status.configure(text="●  Not connected", text_color=RED)
            return
        try:
            self.link.send(cmd)
        except Exception as err:
            self.log(f"{cmd}: send failed - {err}", level="error")
            return
        self.log(f"→ {cmd}   (by {self.operator})")
        self.scan_entry.focus_set()

    def _poll_board(self) -> None:
        """Every 100 ms: move the Arduino Mega's replies into the log and the status line."""
        try:
            while True:
                line = self.link.lines.get_nowait()
                self._handle_board_line(line)
        except queue.Empty:
            pass
        self.after(100, self._poll_board)

    def _handle_board_line(self, line: str) -> None:
        if line.startswith("!!"):
            self.log(f"Arduino Mega: {line[2:].strip()}", level="error")
            self.link.disconnect()
            self._set_connected(False)
            return
        self.log(f"← {line}")
        if line == "READY":
            self.board_status.configure(text=f"●  {self.link.port}  ·  board ready", text_color=GREEN)
        elif line == "PONG":
            self.board_status.configure(text=f"●  {self.link.port}  ·  online", text_color=GREEN)
        elif line.startswith("OK:OPEN"):
            self.mech_status.configure(text="State: opening …", text_color=AMBER)
        elif line.startswith("OK:CLOSE"):
            self.mech_status.configure(text="State: closing …", text_color=AMBER)
            if self.step == 2:                       # Inspect dish -> Close & confirm
                self.set_step(3)
        elif line.startswith("OK:STOP"):
            self.mech_status.configure(text="State: stopped", text_color=AMBER)
        elif line.startswith("OK:RELEASE_VACUUM"):
            self.mech_status.configure(text="Vacuum: releasing …", text_color=AMBER)
        elif line.startswith("DONE:RELEASE_VACUUM"):
            self.mech_status.configure(text="Vacuum: released", text_color=GREEN)
        elif line.startswith("OK:RELEASE_GRIPPER"):
            self.mech_status.configure(text="Gripper: releasing …", text_color=AMBER)
        elif line.startswith("DONE:RELEASE_GRIPPER"):
            self.mech_status.configure(text="Gripper: released", text_color=GREEN)
        elif line.startswith("DONE:OPEN") or line == "STATE:OPEN":
            self.mech_status.configure(text="State: OPEN", text_color=GREEN)
            if self.step == 1:                       # Open lid -> Inspect dish
                self.set_step(2)
        elif line.startswith("DONE:CLOSE") or line == "STATE:CLOSED":
            self.mech_status.configure(text="State: CLOSED", text_color=RED)
            if self.step in (2, 3):                  # Close & confirm -> done
                self.set_step(len(STEPS))
                self.log(f"Cycle complete for {self.current_code}", level="ok")
                self.unlock_scanner("cycle")
        elif line.startswith("STATE:"):
            self.mech_status.configure(text=f"State: {line[6:].lower()}", text_color=AMBER)
        # ---- E-stop on the station ----
        elif line == "ESTOP:ACTIVE":
            self.mech_status.configure(text="E-STOP pressed - everything stopped", text_color=RED)
            self.board_status.configure(text=f"●  {self.link.port}  ·  E-STOP", text_color=RED)
            self.log("E-STOP pressed on the station", level="error")
        elif line == "ESTOP:RELEASED":
            self.mech_status.configure(text="E-STOP released - ready", text_color=MUTED)
            self.board_status.configure(text=f"●  {self.link.port}  ·  online", text_color=GREEN)
            self.log("E-STOP released - nothing restarts by itself", level="warn")
        # ---- refusals: the reason comes first, then FAIL:<command> ----
        elif line == "ERR:NO_DISH":
            self.board_reason_shown = True
            self.mech_status.configure(text="Close refused - the sensors do not see the dish",
                                       text_color=RED)
        elif line == "ERR:ESTOP":
            self.board_reason_shown = True
            self.mech_status.configure(text="Refused - E-STOP is active", text_color=RED)
        elif line.startswith("ERR:BUSY"):                  # no FAIL follows this one
            self.mech_status.configure(text="Busy - wait until the running function has finished",
                                       text_color=AMBER)
        elif line.startswith("FAIL:"):
            name = line[5:].replace("_", " ").lower()
            if not self.board_reason_shown:
                self.mech_status.configure(text=f"{name.capitalize()} did not finish - see event log",
                                           text_color=RED)
            self.board_reason_shown = False
            self.log(f"{name.capitalize()} did not finish", level="warn")
            if line == "FAIL:CLOSE" and self.step == 3:   # let the operator press CLOSE again
                self.set_step(2)
        elif line.startswith("ERR"):
            self.mech_status.configure(text=f"Board error: {line}", text_color=RED)

    # ------------------------------------------------------------------- scan
    def on_scan(self, event=None) -> None:
        code = self.scan_entry.get().strip()
        self.scan_entry.delete(0, "end")
        if not code:
            return
        if self.db is None:
            self.show_card("error", "DATABASE NOT FOUND", [("Fix", "run  python init_db.py  and restart")])
            return
        if not self.operator:
            self.show_card("warn", "Sign in with an Employee ID first", [("Scanned", code)])
            self.log(f"Scan ignored (no operator): {code}", level="warn")
            return
        if self.scan_locked:
            # Scanner is locked to the dish in the station: ignore, keep its data on screen.
            same = code == self.current_code
            self.log(f"Scan ignored - {'same dish already loaded' if same else code + ' scanned'}; "
                     f"finish {self.current_code} first (CLOSE) or press 'Next dish'", level="warn")
            self.attempt_label.configure(
                text=f"🔒  Scanner locked to {self.current_code}  ·  scan ignored  ·  finish this dish first",
                text_color=RED)
            self.bell()
            return

        try:
            label = self.db.find(code)
        except DatabaseLocked as err:
            self.show_card("warn", "DATABASE LOCKED", [("Hint", str(err))])
            self.log(str(err), level="warn")
            return

        self.attempts += 1
        try:
            self.db.log_scan(code, self.operator, found=label is not None)
        except DatabaseLocked as err:
            self.log(f"Scan not written to scan_log: {err}", level="warn")

        if label is not None:
            self.attempts = 0
            try:
                self.db.mark_scanned(code, VALID_EMPLOYEES[self.operator])
                label = self.db.find(code) or label
            except DatabaseLocked as err:
                self.log(f"scanned_by not updated: {err}", level="warn")
            self.show_card("ok", "LABEL FOUND IN DATABASE", label.display_rows())
            self.log(f"Label found: {code}", level="ok")
            self.current_code = code
            self.show_next_step(label)               # next step, done tick, saved note
            self.set_step(1)                         # Scan label -> Open lid
            self.lock_scanner()                      # no new scans until this dish is done
            if label.next_step:
                self.log(f"Next step: {label.next_step}"
                         + ("  (already marked done)" if label.next_step_done else ""))
            if label.operator_notes:
                self.log(f"Note from last time: {label.operator_notes}", level="warn")
            return self._update_attempt_label()
        self.show_next_step(None)                    # unknown label: nothing to edit
        if self.attempts < MAX_ATTEMPTS:
            left = MAX_ATTEMPTS - self.attempts
            self.show_card("warn", f"Label not found - scan it again ({left} attempt left)", [("Code", code)])
            self.log(f"Label not found ({self.attempts}/{MAX_ATTEMPTS}): {code}", level="warn")
        else:
            self.attempts = 0
            self.show_card("error", "LABEL NOT IN DATABASE", [
                ("Last Code", code),
                ("Reason", f"Not found after {MAX_ATTEMPTS} scans"),
                ("Action", "Check the label or register it in lab_inventory.db"),
            ])
            self.log(f"ERROR - label not in database: {code}", level="error")
        self._update_attempt_label()

    def _update_attempt_label(self) -> None:
        if self.scan_locked:
            self.attempt_label.configure(
                text=f"🔒  Scanner locked to {self.current_code}  ·  unlocks when the lid is closed "
                     f"(or press 'Next dish')", text_color=AMBER)
        else:
            self.attempt_label.configure(text=f"Attempt {self.attempts + 1} / {MAX_ATTEMPTS}",
                                         text_color=MUTED)

    # ------------------------------------------------------ scanner lock
    def lock_scanner(self) -> None:
        """A dish was found: ignore further scans until its cycle is complete."""
        self.scan_locked = True
        self.scan_entry.configure(border_color=AMBER)
        self.btn_unlock.grid(row=0, column=1, padx=(0, 14), pady=(14, 6))
        self._update_attempt_label()

    def unlock_scanner(self, reason: str = "cycle") -> None:
        """Accept scans again. reason: 'cycle' (lid closed), 'manual' (Next dish), 'logout'."""
        was_locked = self.scan_locked
        self.scan_locked = False
        self.scan_entry.configure(border_color=LINE)
        self.btn_unlock.grid_remove()
        self._update_attempt_label()
        if not was_locked:
            return
        if reason == "manual" and self.operator:
            self.log(f"Scanner unlocked manually by {VALID_EMPLOYEES[self.operator]} "
                     f"(dish {self.current_code})", level="warn")
            self.current_code = None
            self.show_next_step(None)
            self.set_step(0)
        elif reason == "cycle":
            self.log("Scanner unlocked - remove the dish and scan the next one", level="ok")
        if self.operator:
            self.scan_entry.focus_set()

    def show_card(self, kind: str, title: str, rows: list[tuple[str, str]]) -> None:
        colour = {"ok": GREEN, "warn": AMBER, "error": RED}.get(kind, MUTED)
        prefix = {"ok": "✔  ", "warn": "!  ", "error": "✖  "}.get(kind, "")
        self.card_title.configure(text=prefix + title, text_color=colour)
        for child in self.card_rows.winfo_children():
            child.destroy()
        # Short messages: one column. Label records (11 fields): two columns side by side.
        pairs = 2 if len(rows) > 5 else 1
        per_col = -(-len(rows) // pairs)                      # ceil
        for c in range(4):
            self.card_rows.grid_columnconfigure(c, weight=0, minsize=0)
        for p in range(pairs):
            self.card_rows.grid_columnconfigure(p * 2 + 1, weight=1)
        wrap = 560 if pairs == 1 else 250
        for i, (key, value) in enumerate(rows):
            col, row = divmod(i, per_col)
            ctk.CTkLabel(self.card_rows, text=key, text_color=MUTED, anchor="w", width=150).grid(
                row=row, column=col * 2, padx=(0 if col == 0 else 18, 10), pady=1, sticky="nw")
            colour = TEXT
            if key == "Contains Antibiotic":
                colour = AMBER if value == "Yes" else GREEN
            ctk.CTkLabel(self.card_rows, text=value, font=self.font_body, text_color=colour, anchor="w",
                         wraplength=wrap, justify="left").grid(row=row, column=col * 2 + 1, pady=1, sticky="nw")

    # ---------------------------------------------------- inactivity logout
    def _on_activity(self, event=None) -> None:
        """Any key press, click or mouse movement restarts the idle timer.

        While the warning pop-up is open, only its "Extend session" button
        counts - moving the mouse past the screen must not silently extend.
        """
        if self.idle_dialog is None:
            self.last_activity = time.monotonic()

    def _check_idle(self) -> None:
        """Every second: open the warning when the timeout is close."""
        if self.operator and self.idle_dialog is None:
            idle = time.monotonic() - self.last_activity
            if idle >= IDLE_LIMIT_SEC - LOGOUT_WARNING_SEC:
                self._show_idle_warning()
        self.after(1000, self._check_idle)

    def _show_idle_warning(self) -> None:
        dlg = ctk.CTkToplevel(self, fg_color=CARD)
        dlg.title("Session timeout")
        dlg.geometry("440x230")
        dlg.resizable(False, False)
        dlg.transient(self)
        dlg.protocol("WM_DELETE_WINDOW", self.extend_session)   # closing it = "I'm still here"
        dlg.grid_columnconfigure((0, 1), weight=1)

        ctk.CTkLabel(dlg, text="Are you still there?", font=self.font_title, text_color=TEXT).grid(
            row=0, column=0, columnspan=2, padx=20, pady=(20, 6), sticky="w")
        self.idle_msg = ctk.CTkLabel(dlg, text="", font=self.font_body, text_color=TEXT, justify="left",
                                     anchor="w", wraplength=400)
        self.idle_msg.grid(row=1, column=0, columnspan=2, padx=20, pady=(0, 18), sticky="ew")
        ctk.CTkButton(dlg, text="Extend session", height=40, font=self.font_big, text_color=INK,
                      fg_color=GREEN, hover_color=GREEN_HOVER, command=self.extend_session).grid(
            row=2, column=0, padx=(20, 6), pady=(0, 20), sticky="ew")
        ctk.CTkButton(dlg, text="Log out now", height=40, fg_color=GREY, hover_color=GREY_HOVER, text_color=TEXT,
                      command=self.logout).grid(row=2, column=1, padx=(6, 20), pady=(0, 20), sticky="ew")

        self.idle_dialog = dlg
        self.deiconify()          # bring the station window back if it was minimized
        self.bell()
        self.log(f"No activity for {(IDLE_LIMIT_SEC - LOGOUT_WARNING_SEC) // 60} min "
                 f"- session timeout warning shown", level="warn")
        self.after(150, self._focus_idle_dialog)   # CTkToplevel needs a moment before grab_set
        self._update_idle_countdown()

    def _focus_idle_dialog(self) -> None:
        if self.idle_dialog is None:
            return
        try:
            self.idle_dialog.lift()
            self.idle_dialog.attributes("-topmost", True)
            self.idle_dialog.focus_force()
            self.idle_dialog.grab_set()     # modal: the main window ignores input until answered
        except tk.TclError:
            pass

    def _update_idle_countdown(self) -> None:
        if self.idle_dialog is None or self.idle_msg is None:
            return
        left = int(round(IDLE_LIMIT_SEC - (time.monotonic() - self.last_activity)))
        if left <= 0:
            self._session_timed_out()
            return
        self.idle_msg.configure(
            text=f"No activity for {(IDLE_LIMIT_SEC - LOGOUT_WARNING_SEC) // 60} minutes.\n"
                 f"For safety, you will be logged out in {left} s.")
        self.idle_countdown_job = self.after(1000, self._update_idle_countdown)

    def extend_session(self) -> None:
        self._close_idle_dialog()
        self.last_activity = time.monotonic()
        if self.operator:
            self.log(f"Session extended by {VALID_EMPLOYEES[self.operator]} "
                     f"({INACTIVITY_TIMEOUT_MIN} min)", level="ok")
            self.scan_entry.focus_set()

    def _close_idle_dialog(self) -> None:
        if self.idle_countdown_job is not None:
            self.after_cancel(self.idle_countdown_job)
            self.idle_countdown_job = None
        if self.idle_dialog is not None:
            try:
                self.idle_dialog.grab_release()
                self.idle_dialog.destroy()
            except tk.TclError:
                pass
        self.idle_dialog = None
        self.idle_msg = None

    def _session_timed_out(self) -> None:
        dish_open = self.mech_status.cget("text") == "State: OPEN"   # read before logout locks it
        self.logout(reason="timeout")
        rows = [("Reason", f"No activity for {INACTIVITY_TIMEOUT_MIN} minutes"),
                ("Action", "Enter your Employee ID to log in again")]
        if dish_open:
            rows.append(("Note", "The dish is still OPEN - log in and close it"))
        self.show_card("warn", "SESSION ENDED", rows)
        self._show_session_ended(dish_open)

    def _show_session_ended(self, dish_open: bool) -> None:
        dlg = ctk.CTkToplevel(self, fg_color=CARD)
        dlg.title("Session ended")
        dlg.geometry("440x210")
        dlg.resizable(False, False)
        dlg.transient(self)
        dlg.grid_columnconfigure(0, weight=1)
        text = (f"You were logged out after {INACTIVITY_TIMEOUT_MIN} minutes without activity.\n"
                f"Enter your Employee ID to continue.")
        if dish_open:
            text += "\n\nThe dish is still open - log in again and close it."
        ctk.CTkLabel(dlg, text="Session ended", font=self.font_title, text_color=AMBER).grid(
            row=0, column=0, padx=20, pady=(20, 6), sticky="w")
        ctk.CTkLabel(dlg, text=text, font=self.font_body, text_color=TEXT, justify="left", anchor="w",
                     wraplength=400).grid(row=1, column=0, padx=20, pady=(0, 16), sticky="ew")

        def close() -> None:
            dlg.destroy()
            self._focus_login()

        ctk.CTkButton(dlg, text="Log in again", height=40, font=self.font_big, fg_color=NAVY,
                      hover_color=NAVY_HOVER, text_color=INK,
                      command=close).grid(row=2, column=0, padx=20, pady=(0, 20), sticky="ew")
        dlg.protocol("WM_DELETE_WINDOW", close)
        self.bell()
        self.after(150, lambda: dlg.winfo_exists() and (dlg.lift(), dlg.focus_force()))

    # -------------------------------------------------------------------- log
    def log(self, text: str, level: str = "info") -> None:
        tag = {"ok": "OK ", "warn": "WRN", "error": "ERR"}.get(level, "   ")
        self.logbox.configure(state="normal")
        self.logbox.insert("end", f"[{now()}] {tag} {text}\n")
        self.logbox.see("end")
        self.logbox.configure(state="disabled")

    # ------------------------------------------------------------------ close
    def _on_close(self) -> None:
        self._close_idle_dialog()
        if self.history_job is not None:
            self.after_cancel(self.history_job)
        self.link.disconnect()
        if self.db is not None:
            self.db.close()
        self.destroy()


if __name__ == "__main__":
    App().mainloop()
