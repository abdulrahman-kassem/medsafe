"""SQLite storage: schema, connection helpers, dataset loading."""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path

from .dataset import Dataset, load_dataset

DEFAULT_DB = Path(__file__).resolve().parent.parent / "var" / "medsafe.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS drugs (
    drug_id TEXT PRIMARY KEY,
    generic_name TEXT NOT NULL,
    name_ar TEXT,
    atc_code TEXT,
    classes TEXT NOT NULL,
    high_alert INTEGER DEFAULT 0,
    notes TEXT
);
CREATE TABLE IF NOT EXISTS brands (
    brand_id TEXT PRIMARY KEY,
    brand_name_en TEXT NOT NULL,
    brand_name_ar TEXT,
    drug_id TEXT NOT NULL REFERENCES drugs(drug_id),
    form TEXT, strength TEXT, manufacturer TEXT, search_terms TEXT, source TEXT
);
CREATE TABLE IF NOT EXISTS interaction_rules (
    rule_id TEXT PRIMARY KEY, key_a TEXT, key_b TEXT, severity TEXT,
    onset TEXT, mechanism TEXT, management TEXT, evidence TEXT
);
CREATE TABLE IF NOT EXISTS duplicate_rules (
    rule_id TEXT PRIMARY KEY, class TEXT, severity TEXT, message TEXT, management TEXT
);
CREATE TABLE IF NOT EXISTS allergy_rules (
    allergen_class TEXT, drug_class TEXT, severity TEXT, label TEXT, note TEXT,
    PRIMARY KEY (allergen_class, drug_class)
);
CREATE TABLE IF NOT EXISTS renal_rules (
    drug_id TEXT, egfr_below INTEGER, action TEXT, advice TEXT, mechanism TEXT, evidence TEXT,
    PRIMARY KEY (drug_id, egfr_below)
);
CREATE TABLE IF NOT EXISTS dose_rules (
    drug_id TEXT PRIMARY KEY, unit TEXT, max_single REAL, max_daily REAL, note TEXT, evidence TEXT
);
CREATE TABLE IF NOT EXISTS condition_rules (
    rule_id TEXT PRIMARY KEY, condition TEXT, match_terms TEXT, drug_key TEXT, severity TEXT,
    mechanism TEXT, management TEXT
);
CREATE TABLE IF NOT EXISTS dataset_meta (
    key TEXT PRIMARY KEY, value TEXT
);
CREATE TABLE IF NOT EXISTS patients (
    patient_id TEXT PRIMARY KEY, full_name TEXT, name_ar TEXT, sex TEXT,
    dob TEXT, age INTEGER, weight_kg REAL, creatinine_mg_dl REAL, egfr REAL, phone TEXT,
    conditions TEXT, notes TEXT, created_at TEXT,
    review_status TEXT DEFAULT 'pending', reviewed_by TEXT, reviewed_at TEXT, review_note TEXT
);
CREATE TABLE IF NOT EXISTS allergies (
    allergy_id TEXT PRIMARY KEY, patient_id TEXT REFERENCES patients(patient_id),
    allergen TEXT, allergen_key TEXT, kind TEXT, reaction TEXT,
    severity TEXT, recorded_on TEXT
);
CREATE TABLE IF NOT EXISTS prescriptions (
    prescription_id TEXT PRIMARY KEY, patient_id TEXT REFERENCES patients(patient_id),
    prescribed_on TEXT, prescriber TEXT, source_text TEXT, status TEXT, created_at TEXT
);
CREATE TABLE IF NOT EXISTS prescription_items (
    item_id TEXT PRIMARY KEY, prescription_id TEXT REFERENCES prescriptions(prescription_id),
    line_no INTEGER, raw_text TEXT, drug_id TEXT, brand_id TEXT, dose TEXT, unit TEXT,
    form TEXT, frequency TEXT, route TEXT, duration TEXT, confidence REAL,
    match_method TEXT, needs_review INTEGER DEFAULT 0, review_note TEXT
);
CREATE TABLE IF NOT EXISTS patient_medications (
    med_id TEXT PRIMARY KEY, patient_id TEXT REFERENCES patients(patient_id),
    drug_id TEXT NOT NULL, brand_id TEXT, dose TEXT, route TEXT, frequency TEXT,
    start_date TEXT, prescriber TEXT, status TEXT DEFAULT 'active',
    source TEXT, prescription_id TEXT, notes TEXT
);
CREATE TABLE IF NOT EXISTS alerts (
    alert_id TEXT PRIMARY KEY, patient_id TEXT REFERENCES patients(patient_id),
    kind TEXT, severity TEXT, title TEXT, detail TEXT, mechanism TEXT,
    management TEXT, evidence TEXT, trigger_key TEXT UNIQUE, rule_id TEXT,
    drug_a TEXT, drug_b TEXT, status TEXT DEFAULT 'open', created_at TEXT,
    acknowledged_by TEXT, acknowledged_at TEXT, note TEXT, resolved_at TEXT
);
CREATE TABLE IF NOT EXISTS audit_log (
    id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT, actor TEXT, action TEXT,
    target TEXT, detail TEXT
);
CREATE INDEX IF NOT EXISTS idx_meds_patient ON patient_medications(patient_id);
CREATE INDEX IF NOT EXISTS idx_alerts_patient ON alerts(patient_id);
CREATE INDEX IF NOT EXISTS idx_alerts_status ON alerts(status);
CREATE INDEX IF NOT EXISTS idx_allergies_patient ON allergies(patient_id);
"""


def db_path() -> Path:
    return Path(os.environ.get("MEDSAFE_DB", DEFAULT_DB))


def connect(path: Path | str | None = None) -> sqlite3.Connection:
    p = Path(path) if path else db_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(p), check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_schema(conn: sqlite3.Connection) -> None:
    conn.executescript(SCHEMA)
    conn.commit()


def load_knowledge(conn: sqlite3.Connection, ds: Dataset) -> None:
    # children first: brands reference drugs
    conn.execute("DELETE FROM brands")
    conn.execute("DELETE FROM drugs")
    conn.execute("DELETE FROM interaction_rules")
    conn.execute("DELETE FROM duplicate_rules")
    conn.execute("DELETE FROM allergy_rules")
    conn.execute("DELETE FROM renal_rules")
    conn.execute("DELETE FROM dose_rules")
    conn.execute("DELETE FROM condition_rules")
    conn.executemany(
        "INSERT INTO drugs (drug_id, generic_name, name_ar, atc_code, classes, high_alert, notes)"
        " VALUES (?,?,?,?,?,?,?)",
        [
            (d["drug_id"], d["generic_name"], d.get("name_ar"), d.get("atc_code"),
             "|".join(d["classes"]), d["high_alert"], d.get("notes"))
            for d in ds.drugs
        ],
    )
    conn.executemany(
        "INSERT INTO brands (brand_id, brand_name_en, brand_name_ar, drug_id, form, strength,"
        " manufacturer, search_terms, source) VALUES (?,?,?,?,?,?,?,?,?)",
        [
            (b["brand_id"], b["brand_name_en"], b.get("brand_name_ar"), b["drug_id"],
             b.get("form"), b.get("strength"), b.get("manufacturer"), "|".join(b["search_terms"]),
             b.get("source"))
            for b in ds.brands
        ],
    )
    conn.executemany(
        "INSERT INTO interaction_rules (rule_id, key_a, key_b, severity, onset, mechanism,"
        " management, evidence) VALUES (?,?,?,?,?,?,?,?)",
        [
            (r["rule_id"], r["key_a"].strip(), r["key_b"].strip(), r["severity"], r.get("onset"),
             r.get("mechanism"), r.get("management"), r.get("evidence"))
            for r in ds.interactions
        ],
    )
    conn.executemany(
        "INSERT INTO duplicate_rules (rule_id, class, severity, message, management)"
        " VALUES (?,?,?,?,?)",
        [(r["rule_id"], r["class"].strip(), r["severity"], r.get("message"), r.get("management"))
         for r in ds.duplicate_rules],
    )
    conn.executemany(
        "INSERT INTO allergy_rules (allergen_class, drug_class, severity, label, note)"
        " VALUES (?,?,?,?,?)",
        [(r["allergen_class"].strip(), r["drug_class"].strip(), r["severity"], r.get("label"),
          r.get("note")) for r in ds.allergy_rules],
    )
    conn.executemany(
        "INSERT INTO renal_rules (drug_id, egfr_below, action, advice, mechanism, evidence)"
        " VALUES (?,?,?,?,?,?)",
        [(r["drug_id"], r["egfr_below"], r["action"], r.get("advice"), r.get("mechanism"),
          r.get("evidence")) for r in ds.renal_rules],
    )
    conn.executemany(
        "INSERT INTO dose_rules (drug_id, unit, max_single, max_daily, note, evidence)"
        " VALUES (?,?,?,?,?,?)",
        [(r["drug_id"], r["unit"], r["max_single"], r["max_daily"], r.get("note"),
          r.get("evidence")) for r in ds.dose_rules],
    )
    conn.executemany(
        "INSERT INTO condition_rules (rule_id, condition, match_terms, drug_key, severity,"
        " mechanism, management) VALUES (?,?,?,?,?,?,?)",
        [(r["rule_id"], r["condition"], "|".join(r["match_terms"]), r["drug_key"], r["severity"],
          r.get("mechanism"), r.get("management")) for r in ds.condition_rules],
    )
    for f in ds.files:
        conn.execute("INSERT OR REPLACE INTO dataset_meta (key, value) VALUES (?,?)",
                     (f"file:{f['name']}", f"{f['rows']} rows, sha256:{f['sha256']}"))
    conn.execute("INSERT OR REPLACE INTO dataset_meta (key, value) VALUES ('version', ?)", (ds.version,))
    for k, v in ds.counts.items():
        conn.execute("INSERT OR REPLACE INTO dataset_meta (key, value) VALUES (?,?)", (f"count:{k}", str(v)))
    conn.commit()


def knowledge_is_stale(conn: sqlite3.Connection, ds: Dataset) -> bool:
    """True when the files on disk differ from what the database holds."""
    stored = {r["key"]: r["value"] for r in conn.execute(
        "SELECT key, value FROM dataset_meta WHERE key LIKE 'file:%'")}
    if not stored:
        return True
    for f in ds.files:
        if stored.get(f"file:{f['name']}") != f"{f['rows']} rows, sha256:{f['sha256']}":
            return True
    return False


def bootstrap(db_file: Path | str | None = None, data_dir=None) -> sqlite3.Connection:
    """Create the schema, load the knowledge files when they changed, seed demo patients."""
    from .seed import seed_demo

    ds = load_dataset(data_dir) if data_dir else load_dataset()
    conn = connect(db_file)
    init_schema(conn)
    if knowledge_is_stale(conn, ds):
        load_knowledge(conn, ds)
    seed_demo(conn)
    return conn
