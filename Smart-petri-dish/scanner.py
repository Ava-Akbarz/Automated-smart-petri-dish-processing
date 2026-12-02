"""Lab barcode scanner station  (Magellan 1500i used as a keyboard wedge).

Flow for every label:
    scan  ->  look it up in lab_inventory.db
              found      -> show all attributes of the label, write scan_log
              not found  -> ask to scan again        (MAX_ATTEMPTS = 2)
              still not  -> error: label is not in the database
The station keeps running for the next label; type 'q' to exit.

Before the first run:   python init_db.py
"""
from __future__ import annotations

from database import Label, LabelDatabase

# Authorised operators (kept in code on purpose - move to a table if needed)
VALID_EMPLOYEES = {
    "EMP001": "Dr. Lisa Kiesewetter",
    "EMP002": "John Smith",
    "EMP003": "Tech. Alice Wong",
    "ADMIN": "Lab Administrator",
}

MAX_ATTEMPTS = 2
WIDTH = 58


# --------------------------------------------------------------------------
#  Display helpers
# --------------------------------------------------------------------------
def box(title: str, rows: list[tuple[str, str]]) -> str:
    """Draw a framed box whose width adapts to the longest line."""
    key_w = max((len(k) for k, _ in rows), default=0)
    lines = [f"  {k:<{key_w}} : {v}" for k, v in rows]
    inner = max([len(title) + 2, WIDTH - 2] + [len(line) + 1 for line in lines])
    out = ["\u2554" + "\u2550" * inner + "\u2557",
           "\u2551 " + f"{title:<{inner - 1}}" + "\u2551",
           "\u2560" + "\u2550" * inner + "\u2563"]
    out += ["\u2551" + f"{line:<{inner}}" + "\u2551" for line in lines]
    out.append("\u255a" + "\u2550" * inner + "\u255d")
    return "\n".join(out)


def show_found(label: Label) -> None:
    rows = label.display_rows()           # every column of the record (incl. Scanned By)
    print("\n" + box("[SUCCESS] LABEL FOUND IN DATABASE", rows) + "\n")


def show_not_found(code: str) -> None:
    rows = [
        ("Last Code", code),
        ("Reason", f"Not found after {MAX_ATTEMPTS} scans"),
        ("Action", "Check the label or register it in lab_inventory.db"),
    ]
    print("\n" + box("[ERROR] LABEL NOT IN DATABASE", rows) + "\n")


# --------------------------------------------------------------------------
#  Step 1 - operator authentication
# --------------------------------------------------------------------------
def authenticate_employee() -> str | None:
    print("\n" + "\u2550" * WIDTH)
    print("LAB BARCODE SCANNER SYSTEM v2.0".center(WIDTH))
    print("\u2550" * WIDTH)
    print("Security Check: Operator Authentication Required".center(WIDTH))
    print("\u2500" * WIDTH)

    while True:
        emp_id = input("\nEnter Employee ID (or 'q' to exit): ").strip()
        if emp_id.lower() == "q":
            return None
        if emp_id in VALID_EMPLOYEES:
            print(f"\n  \u2705 Access granted. Welcome, {VALID_EMPLOYEES[emp_id]} ({emp_id})")
            return emp_id
        print(f"  \u274c [ACCESS DENIED] Employee ID '{emp_id}' not recognized. Try again.")


# --------------------------------------------------------------------------
#  Step 2 - scan one label with retry
# --------------------------------------------------------------------------
def scan_label(db: LabelDatabase, operator_id: str) -> str:
    """Handle ONE label. Returns 'found', 'missing' or 'quit'."""
    attempts = 0
    code = ""
    while attempts < MAX_ATTEMPTS:
        prompt = "Ready for scan" if attempts == 0 else "Scan the label again"
        code = input(f"\n[Attempt {attempts + 1}/{MAX_ATTEMPTS}] {prompt}... ").strip()

        if code.lower() == "q":
            return "quit"
        if not code:                      # accidental Enter does not count
            continue

        attempts += 1
        label = db.find(code)             # <-- the database check
        db.log_scan(code, operator_id, found=label is not None)

        if label is not None:
            db.mark_scanned(code, f"{VALID_EMPLOYEES[operator_id]} ({operator_id})")
            show_found(db.find(code) or label)
            return "found"

        remaining = MAX_ATTEMPTS - attempts
        if remaining:
            print(f"  \u274c [WARNING] Label '{code}' not found. "
                  f"{remaining} attempt remaining - please scan again.")

    show_not_found(code)
    return "missing"


# --------------------------------------------------------------------------
#  Main
# --------------------------------------------------------------------------
def main() -> None:
    operator = authenticate_employee()
    if operator is None:
        print("\n[INFO] Exiting system.")
        return

    try:
        with LabelDatabase() as db:
            print("\n" + "\u2500" * WIDTH)
            print(f" Operator : {VALID_EMPLOYEES[operator]} [{operator}]")
            print(f" Device   : Magellan 1500i | Status: Ready")
            print(f" Database : {db.path.name} | {db.count()} label(s) registered")
            print("\u2550" * WIDTH)
            print(" Scan a label. Type 'q' to exit.")

            while scan_label(db, operator) != "quit":
                pass
    except FileNotFoundError as err:
        print(f"\n[ERROR] {err}")
        return

    print("\n[INFO] Exiting system.")


if __name__ == "__main__":
    main()
