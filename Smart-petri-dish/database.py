"""Access layer between the scanner app and lab_inventory.db.

This is the ONLY place that talks SQL. The scanner app (scanner.py)
works with Label objects and never sees the database directly, so
swapping SQLite for PostgreSQL/MySQL later means changing this file only.
"""
from __future__ import annotations

import datetime as dt
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "lab_inventory.db"


# What the interface shows for a label, in this order: (column, screen name)
DISPLAY_FIELDS = (
    ("sample_id",            "Sample ID"),
    ("batch_number",         "Batch Number"),
    ("test_material_number", "Test Material No."),
    ("medium",               "Liquid Medium"),
    ("contains_antibiotic",  "Contains Antibiotic"),
    ("manipulation_method",  "Manipulation Method"),
    ("scanned_by",           "Scanned By"),
    ("last_scanned_at",      "Last Scanned"),
    ("created_at",           "Created At"),
    ("dish_manufacturer",    "Petri Dish Manufacturer"),
    ("handling_company",     "Handling Company"),
)
# Workflow columns: shown in the "Next step" panel, not in the record card.
#   next_step          : what the operator must do next (written in DB Browser)
#   next_step_done     : 1 = operator ticked "done" in a scan cycle
#   next_step_done_by / next_step_done_at : who ticked it and when (UTC)
#   operator_notes     : free-text comment for the next person who scans the dish
#   notes_updated_by / notes_updated_at   : who last saved the note and when (UTC)
WORKFLOW_COLUMNS = {
    "next_step":         "TEXT",
    "next_step_done":    "INTEGER NOT NULL DEFAULT 0",
    "next_step_done_by": "TEXT",
    "next_step_done_at": "TEXT",
    "operator_notes":    "TEXT",
    "notes_updated_by":  "TEXT",
    "notes_updated_at":  "TEXT",
}
HIDDEN_FIELDS = {"code"} | set(WORKFLOW_COLUMNS)  # shown elsewhere
_UTC_FIELDS = {"last_scanned_at", "created_at"}  # stored in UTC by SQLite datetime('now')


def utc_to_local(stamp: str | None) -> str:
    """'2026-11-25 13:28:12' (UTC) -> same format in the PC's local time."""
    try:
        t = dt.datetime.strptime(stamp, "%Y-%m-%d %H:%M:%S").replace(tzinfo=dt.timezone.utc)
        return t.astimezone().strftime("%Y-%m-%d %H:%M:%S")
    except (TypeError, ValueError):
        return stamp or "-"


def _format_value(key: str, value) -> str:
    if key == "contains_antibiotic":
        return "Yes" if value else "No"
    if value is None or value == "":
        return "-"
    if key in _UTC_FIELDS:
        return utc_to_local(value)
    return str(value)


# --------------------------------------------------------------------------
#  Label: one row of the `labels` table
# --------------------------------------------------------------------------
@dataclass
class Label:
    """A label record with all of its attributes.

    `attributes` holds EVERY column of the row, so a column you add later
    in DB Browser (e.g. `ward`, `priority`) shows up on screen automatically
    without changing any code.
    """

    code: str
    attributes: dict = field(default_factory=dict)

    # --- typed attributes (convenience accessors) ------------------------
    @property
    def sample_id(self) -> str:
        return self.attributes.get("sample_id") or "-"

    @property
    def contains_antibiotic(self) -> bool:
        return bool(self.attributes.get("contains_antibiotic"))

    @property
    def scanned_by(self) -> str:
        return self.attributes.get("scanned_by") or "-"

    @property
    def created_at(self) -> str:
        return self.attributes.get("created_at") or "-"

    # --- workflow (next step / done tick / notes) ------------------------
    @property
    def next_step(self) -> str:
        return (self.attributes.get("next_step") or "").strip()

    @property
    def next_step_done(self) -> bool:
        return bool(self.attributes.get("next_step_done"))

    @property
    def operator_notes(self) -> str:
        return self.attributes.get("operator_notes") or ""

    # --- methods -------------------------------------------------------
    def display_rows(self) -> list[tuple[str, str]]:
        """(Field, value) pairs for the screen, in DISPLAY_FIELDS order.

        Columns added later in DB Browser that are not listed in
        DISPLAY_FIELDS are appended at the end automatically.
        """
        rows = []
        for key, name in DISPLAY_FIELDS:
            if key in self.attributes:
                rows.append((name, _format_value(key, self.attributes[key])))
        known = {k for k, _ in DISPLAY_FIELDS} | HIDDEN_FIELDS
        for key, value in self.attributes.items():
            if key not in known:
                rows.append((key.replace("_", " ").title(), _format_value(key, value)))
        return rows

    def to_dict(self) -> dict:
        return dict(self.attributes)


# --------------------------------------------------------------------------
#  Errors
# --------------------------------------------------------------------------
class DatabaseLocked(Exception):
    """Another program is holding the database file.

    Almost always: DB Browser for SQLite is open with UNSAVED changes.
    Click 'Write Changes' (Ctrl+S) or 'Revert Changes' there, or close it.
    """


LOCK_HINT = ("lab_inventory.db is locked by another program. "
             "In DB Browser click 'Write Changes' (Ctrl+S) or close it, then try again.")


# --------------------------------------------------------------------------
#  LabelDatabase: connection + queries
# --------------------------------------------------------------------------
class LabelDatabase:
    """Reads labels and writes the scan log. Use as a context manager:

        with LabelDatabase() as db:
            label = db.find(code)
    """

    def __init__(self, path: Path | str = DB_PATH):
        path = Path(path)
        if not path.exists():
            raise FileNotFoundError(
                f"Database not found: {path}\n"
                f"        Create it first with:  python init_db.py"
            )
        self.path = path
        # timeout: how long to wait for a lock before giving up (seconds)
        self.conn = sqlite3.connect(path, timeout=2.0)
        self.conn.row_factory = sqlite3.Row  # rows behave like dicts
        try:
            self.ensure_workflow_columns()
        except DatabaseLocked:
            pass                             # retried the next time the app starts

    def ensure_workflow_columns(self) -> list[str]:
        """Add the next-step / done / notes columns to an older database.

        Only ADDs columns; existing data is never touched. Returns the names added.
        """
        have = {r[1] for r in self._run("PRAGMA table_info(labels)")}
        added = []
        for name, decl in WORKFLOW_COLUMNS.items():
            if name not in have:
                self._run(f"ALTER TABLE labels ADD COLUMN {name} {decl}")
                added.append(name)
        if added:
            self.conn.commit()
        return added

    def _run(self, sql: str, params: tuple = ()) -> sqlite3.Cursor:
        """Execute one statement; turn 'database is locked' into DatabaseLocked."""
        try:
            return self.conn.execute(sql, params)
        except sqlite3.OperationalError as err:
            if "locked" in str(err).lower():
                raise DatabaseLocked(LOCK_HINT) from err
            raise

    # --- context manager -------------------------------------------------
    def __enter__(self) -> "LabelDatabase":
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def close(self) -> None:
        self.conn.close()

    # --- read ------------------------------------------------------------
    def find(self, code: str) -> Label | None:
        """Return the Label for `code`, or None if it is not registered."""
        row = self._run("SELECT * FROM labels WHERE code = ?", (code,)).fetchone()
        return None if row is None else Label(code=row["code"], attributes=dict(row))

    def exists(self, code: str) -> bool:
        return self.find(code) is not None

    def all_labels(self) -> list[Label]:
        rows = self._run("SELECT * FROM labels ORDER BY code").fetchall()
        return [Label(code=r["code"], attributes=dict(r)) for r in rows]

    def count(self) -> int:
        return self._run("SELECT COUNT(*) FROM labels").fetchone()[0]

    # --- scan history (scan_log) -------------------------------------------
    @staticmethod
    def _scan_filter(search: str = "", found: bool | None = None,
                     operator_ids: tuple[str, ...] = ()) -> tuple[str, list]:
        """WHERE clause for scan_log: text search (code / operator ID / matching
        operator names passed in as IDs) and an optional found / not-found filter."""
        clauses, params = [], []
        if search:
            like = f"%{search}%"
            parts = ["code LIKE ?", "operator_id LIKE ?"]
            params += [like, like]
            if operator_ids:
                parts.append(f"operator_id IN ({','.join('?' * len(operator_ids))})")
                params += list(operator_ids)
            clauses.append("(" + " OR ".join(parts) + ")")
        if found is not None:
            clauses.append("found = ?")
            params.append(int(found))
        where = (" WHERE " + " AND ".join(clauses)) if clauses else ""
        return where, params

    def scan_history(self, limit: int = 200, search: str = "", found: bool | None = None,
                     operator_ids: tuple[str, ...] = ()) -> list[sqlite3.Row]:
        """Newest scans first. Raises DatabaseLocked."""
        where, params = self._scan_filter(search, found, operator_ids)
        return self._run(
            f"SELECT id, code, operator_id, found, scanned_at FROM scan_log{where} "
            f"ORDER BY id DESC LIMIT ?", tuple(params + [limit])).fetchall()

    def scan_count(self, search: str = "", found: bool | None = None,
                   operator_ids: tuple[str, ...] = ()) -> int:
        """Number of scans matching the same filter as scan_history. Raises DatabaseLocked."""
        where, params = self._scan_filter(search, found, operator_ids)
        return self._run(f"SELECT COUNT(*) FROM scan_log{where}", tuple(params)).fetchone()[0]

    # --- write -----------------------------------------------------------
    def log_scan(self, code: str, operator_id: str, found: bool) -> None:
        """Append one row to scan_log (audit trail). Raises DatabaseLocked."""
        self._run(
            "INSERT INTO scan_log (code, operator_id, found) VALUES (?, ?, ?)",
            (code, operator_id, int(found)),
        )
        self.conn.commit()

    def mark_scanned(self, code: str, scanned_by: str) -> None:
        """Stamp who scanned the label and when (labels.scanned_by). Raises DatabaseLocked."""
        self._run(
            "UPDATE labels SET scanned_by = ?, last_scanned_at = datetime('now') WHERE code = ?",
            (scanned_by, code),
        )
        self.conn.commit()

    def set_next_step_done(self, code: str, done: bool, by: str) -> None:
        """Save the operator's 'next step done' tick for this dish. Raises DatabaseLocked."""
        if done:
            self._run("UPDATE labels SET next_step_done = 1, next_step_done_by = ?, "
                      "next_step_done_at = datetime('now') WHERE code = ?", (by, code))
        else:
            self._run("UPDATE labels SET next_step_done = 0, next_step_done_by = NULL, "
                      "next_step_done_at = NULL WHERE code = ?", (code,))
        self.conn.commit()

    def save_notes(self, code: str, notes: str, by: str) -> None:
        """Save the operator's comment for the next scan of this dish. Raises DatabaseLocked."""
        self._run("UPDATE labels SET operator_notes = ?, notes_updated_by = ?, "
                  "notes_updated_at = datetime('now') WHERE code = ?",
                  (notes.strip() or None, by, code))
        self.conn.commit()

    def add_label(self, code: str, sample_id: str, batch_number: str = "",
                  test_material_number: str = "", medium: str = "",
                  contains_antibiotic: bool = False, manipulation_method: str = "",
                  dish_manufacturer: str = "", handling_company: str = "") -> None:
        """Register a new label (handy for an admin screen later). Raises DatabaseLocked."""
        self._run(
            "INSERT INTO labels (code, sample_id, batch_number, test_material_number, medium, "
            "contains_antibiotic, manipulation_method, dish_manufacturer, handling_company) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (code, sample_id, batch_number, test_material_number, medium,
             int(contains_antibiotic), manipulation_method, dish_manufacturer, handling_company),
        )
        self.conn.commit()
