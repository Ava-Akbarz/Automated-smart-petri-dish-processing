"""Create or update lab_inventory.db from schema.sql.

Usage:
    python init_db.py           # create the file if missing, apply schema, add sample rows
    python init_db.py --reset   # delete the existing database first (fresh start)

An older database (patient columns, or the microorganism / next_process_steps /
storage_conditions layout) is converted automatically to the petri dish layout:
    kept    : code, scanned_by, last_scanned_at, created_at
    new     : sample_id, batch_number, test_material_number, medium,
              contains_antibiotic, manipulation_method, dish_manufacturer,
              handling_company  (empty - fill them in DB Browser)
    dropped : the old content columns
scan_log is never touched. scanned_by is reduced to the person's name
("Dr. X (EMP001)" -> "Dr. X").

The database is an ordinary SQLite file next to this script. You can open
and edit it at any time with "DB Browser for SQLite"; the scanner app only
reads from it (and appends to scan_log / stamps scanned_by).
"""
from __future__ import annotations

import re
import sqlite3
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DB_PATH = BASE_DIR / "lab_inventory.db"
SCHEMA_PATH = BASE_DIR / "schema.sql"

KEPT_COLUMNS = ("code", "scanned_by", "last_scanned_at", "created_at")


def migrate_old_labels(conn: sqlite3.Connection, schema: str) -> bool:
    """Rebuild an old-style `labels` table into the petri dish layout."""
    cols = [r[1] for r in conn.execute("PRAGMA table_info(labels)")]
    if not cols or "sample_id" in cols:
        return False                                   # no table yet, or already new

    create = re.search(r"CREATE TABLE IF NOT EXISTS labels \(.*?\n\);", schema, re.S)
    if create is None:
        raise RuntimeError("schema.sql: CREATE TABLE labels not found")
    keep = ", ".join(c for c in KEPT_COLUMNS if c in cols)

    conn.execute("ALTER TABLE labels RENAME TO labels_old")
    conn.execute(create.group(0))
    conn.execute(f"INSERT INTO labels ({keep}) SELECT {keep} FROM labels_old")
    conn.execute("DROP TABLE labels_old")
    # "Dr. Sarah Connor (EMP001)" -> "Dr. Sarah Connor"
    for code, who in conn.execute("SELECT code, scanned_by FROM labels WHERE scanned_by LIKE '%(%)'").fetchall():
        conn.execute("UPDATE labels SET scanned_by = ? WHERE code = ?",
                     (re.sub(r"\s*\([^)]*\)\s*$", "", who), code))
    conn.commit()
    return True


def add_workflow_columns(conn: sqlite3.Connection) -> list[str]:
    """Add next_step / next_step_done / operator_notes ... to an existing labels table."""
    from database import WORKFLOW_COLUMNS
    cols = {r[1] for r in conn.execute("PRAGMA table_info(labels)")}
    if not cols:
        return []                                      # new database: CREATE TABLE has them
    added = [n for n in WORKFLOW_COLUMNS if n not in cols]
    for name in added:
        conn.execute(f"ALTER TABLE labels ADD COLUMN {name} {WORKFLOW_COLUMNS[name]}")
    conn.commit()
    return added


def main() -> None:
    if "--reset" in sys.argv and DB_PATH.exists():
        DB_PATH.unlink()
        print(f"[INFO] Deleted old {DB_PATH.name}")

    schema = SCHEMA_PATH.read_text(encoding="utf-8")
    with sqlite3.connect(DB_PATH) as conn:
        if migrate_old_labels(conn, schema):
            print("[INFO] Converted old 'labels' table to the petri dish layout "
                  "- fill in the new columns in DB Browser")
        added = add_workflow_columns(conn)
        if added:
            print(f"[INFO] Added column(s) to 'labels': {', '.join(added)}")
        conn.executescript(schema)
        count = conn.execute("SELECT COUNT(*) FROM labels").fetchone()[0]

    print(f"[OK] {DB_PATH}")
    print(f"     table 'labels' : {count} row(s)")
    print("     table 'scan_log': ready")


if __name__ == "__main__":
    main()
