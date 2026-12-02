-- ============================================================
--  Lab label database  (lab_inventory.db)
--
--  This file is the single source of truth for the database
--  STRUCTURE. The scanner app (scanner.py) never changes it.
--
--  Build / update the database:   python init_db.py
--  Edit the data by hand:         open lab_inventory.db in
--                                 "DB Browser for SQLite"
-- ============================================================

-- Every petri dish label the scanner is allowed to recognise.
-- `code` must be the EXACT string the Magellan scanner sends.
-- `scanned_by` / `last_scanned_at` are filled in by the scanner app
-- every time the label is scanned successfully (leave them empty).
-- All times are stored in UTC; the app shows them in local time.
CREATE TABLE IF NOT EXISTS labels (
    code                 TEXT PRIMARY KEY,     -- barcode content
    sample_id            TEXT,                 -- e.g. "S-2026-0147"
    batch_number         TEXT,                 -- e.g. "B-24-118"
    test_material_number TEXT,                 -- e.g. "TM-5530"
    medium               TEXT,                 -- liquid medium, e.g. "LB broth"
    contains_antibiotic  INTEGER NOT NULL DEFAULT 0
                         CHECK (contains_antibiotic IN (0, 1)),   -- 1 = yes, 0 = no
    manipulation_method  TEXT,                 -- e.g. "Streak plate", "Spread plate"
    scanned_by           TEXT,                 -- name of the last operator who scanned it
    last_scanned_at      TEXT,
    created_at           TEXT DEFAULT (datetime('now')),
    dish_manufacturer    TEXT,                 -- petri dish manufacturer, e.g. "Sarstedt"
    handling_company     TEXT,                 -- company handling the dish
    -- Workflow: shown to the operator in the "Next step" panel after a scan.
    next_step            TEXT,                 -- what to do next, e.g. "Incubate at 37 °C" (write in DB Browser)
    next_step_done       INTEGER NOT NULL DEFAULT 0
                         CHECK (next_step_done IN (0, 1)),        -- ticked by the operator
    next_step_done_by    TEXT,                 -- who ticked it
    next_step_done_at    TEXT,                 -- when (UTC)
    operator_notes       TEXT,                 -- operator comment for the next scan
    notes_updated_by     TEXT,
    notes_updated_at     TEXT                  -- UTC
);

-- Audit trail: who scanned what, and whether it was found.
-- The scanner app appends one row per scan.
CREATE TABLE IF NOT EXISTS scan_log (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    code        TEXT    NOT NULL,
    operator_id TEXT    NOT NULL,
    found       INTEGER NOT NULL,          -- 1 = label existed, 0 = unknown label
    scanned_at  TEXT    DEFAULT (datetime('now'))
);

-- Sample (demo) data. Safe to re-run: a label that already has a sample_id
-- is never overwritten; one with an empty sample_id gets the demo values.
INSERT INTO labels (code, sample_id, batch_number, test_material_number, medium,
                    contains_antibiotic, manipulation_method, dish_manufacturer, handling_company) VALUES
    ('DmInv Nr. 471104711 TTZ-KG ARISE', 'S-2026-0711', 'B-26-041', 'TM-5530', 'LB broth',
        0, 'Streak plate',  'Sarstedt',        'TTZ Bremerhaven'),
    ('DmInv Nr. 471104712 TTZ-KG ARISE', 'S-2026-0712', 'B-26-041', 'TM-5531', 'Mueller-Hinton broth',
        1, 'Spread plate',  'Greiner Bio-One', 'TTZ Bremerhaven'),
    ('DmInv Nr. 471104713 TTZ-KG ARISE', 'S-2026-0713', 'B-26-042', 'TM-5532', 'YPD broth',
        0, 'Pour plate',    'Thermo Fisher',   'TTZ Bremerhaven')
ON CONFLICT(code) DO UPDATE SET
    sample_id            = excluded.sample_id,
    batch_number         = excluded.batch_number,
    test_material_number = excluded.test_material_number,
    medium               = excluded.medium,
    contains_antibiotic  = excluded.contains_antibiotic,
    manipulation_method  = excluded.manipulation_method,
    dish_manufacturer    = excluded.dish_manufacturer,
    handling_company     = excluded.handling_company
WHERE labels.sample_id IS NULL;

-- Demo next steps (only filled in where the cell is still empty).
UPDATE labels SET next_step = 'Streak plate onto fresh agar, then incubate at 37 °C'
    WHERE code = 'DmInv Nr. 471104711 TTZ-KG ARISE' AND next_step IS NULL;
UPDATE labels SET next_step = 'Lower incubation temperature to 30 °C'
    WHERE code = 'DmInv Nr. 471104712 TTZ-KG ARISE' AND next_step IS NULL;
UPDATE labels SET next_step = 'Pour plate - add 1 ml sample to molten agar'
    WHERE code = 'DmInv Nr. 471104713 TTZ-KG ARISE' AND next_step IS NULL;
