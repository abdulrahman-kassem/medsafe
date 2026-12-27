"""Build the two blank judging sheets the reviewer asked for.

Nothing here records a judgement. Both workbooks carry a blank column for the
judge to fill, an instructions sheet, and the cases themselves as the system
produced them.

Sheet 1 (alert_judgement_50.xlsx) holds 50 alerts drawn from the frozen build's
own rule engine, stratified across the six families. Each case was built by
writing a minimal synthetic patient that triggers one rule, then running
engine.check_patient() and keeping the finding that rule produced, so the alert
text is the system's, not a transcription of it.

Sheet 2 (frequency_blind.xlsx) holds the fresh-subset items whose instruction
states a frequency, with the brand name and the Arabic instruction only. The
extractor's prediction and the rule-derived label are both withheld, so a second
annotator labels blind.

usage: python3 make_sheets.py
"""
from __future__ import annotations

import json
import os
import sys
import uuid

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

ROOT = "/workspace/medsafe-paper/revision"
BUILD = ROOT + "/frozen/build"
sys.path.insert(0, BUILD)

from medsafe import db, engine  # noqa: E402

PER_FAMILY = {"interaction": 20, "renal": 8, "dose": 8, "condition": 7, "duplicate": 4, "allergy": 3}
HEADER_FILL = PatternFill("solid", fgColor="D9D9D9")


def new_patient(conn, pid, age=45, sex="M", creatinine=None, conditions=""):
    conn.execute(
        "INSERT INTO patients (patient_id, full_name, name_ar, sex, dob, age, weight_kg,"
        " creatinine_mg_dl, phone, conditions, notes, created_at, review_status)"
        " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (pid, "Synthetic case " + pid, "", sex, "1980-01-01", age, 75.0, creatinine, "",
         conditions, "Synthetic patient built to trigger one rule for a judging sheet.",
         "2026-12-27", "reviewed"))
    return pid


def add_med(conn, pid, drug_id, dose="", frequency="", route="oral", brand_id=None):
    conn.execute(
        "INSERT INTO patient_medications (med_id, patient_id, drug_id, brand_id, dose, route,"
        " frequency, start_date, prescriber, status, source)"
        " VALUES (?,?,?,?,?,?,?,?,?,?,?)",
        (str(uuid.uuid4())[:8], pid, drug_id, brand_id, dose, route, frequency,
         "2026-12-20", "Sheet", "active", "sheet"))


def add_allergy(conn, pid, allergen, key, kind, reaction="rash"):
    conn.execute(
        "INSERT INTO allergies (allergy_id, patient_id, allergen, allergen_key, kind, reaction,"
        " severity, recorded_on) VALUES (?,?,?,?,?,?,?,?)",
        (str(uuid.uuid4())[:8], pid, allergen, key, kind, reaction, "moderate", "2026-01-05"))


def find_pair_for_rule(drugs, rule):
    """Two distinct drugs whose key sets satisfy an interaction rule."""
    ka, kb = rule["key_a"], rule["key_b"]
    ids = sorted(drugs)
    for i, a in enumerate(ids):
        keys_a = engine.keys_for(drugs[a])
        if ka not in keys_a and kb not in keys_a:
            continue
        for b in ids[i + 1:]:
            keys_b = engine.keys_for(drugs[b])
            if (ka in keys_a and kb in keys_b) or (ka in keys_b and kb in keys_a):
                return a, b
    return None


def build_cases(conn):
    drugs = engine.drug_index(conn)
    rules = engine._rows(conn, "SELECT * FROM interaction_rules ORDER BY rule_id")
    cases = []

    # interaction: one synthetic patient per rule, two active medications
    for rule in rules:
        if len([c for c in cases if c["family"] == "interaction"]) >= PER_FAMILY["interaction"]:
            break
        pair = find_pair_for_rule(drugs, rule)
        if not pair:
            continue
        pid = "ix_" + rule["rule_id"].replace(":", "_")[:20]
        if conn.execute("SELECT 1 FROM patients WHERE patient_id=?", (pid,)).fetchone():
            continue
        new_patient(conn, pid)
        add_med(conn, pid, pair[0])
        add_med(conn, pid, pair[1])
        found = [f for f in engine.check_patient(conn, pid) if f.rule_id == rule["rule_id"]]
        if not found:
            continue
        f = found[0]
        cases.append({"family": "interaction", "patient": pid,
                      "patient_context": "45-year-old, no recorded comorbidity, eGFR not recorded",
                      "medications": " + ".join(drugs[d]["generic_name"] for d in pair),
                      "alert": f})

    # renal: low eGFR by construction, one drug per rule
    renal = engine._rows(conn, "SELECT * FROM renal_rules ORDER BY drug_id, egfr_below DESC")
    seen = set()
    for r in renal:
        if len([c for c in cases if c["family"] == "renal"]) >= PER_FAMILY["renal"]:
            break
        if r["drug_id"] in seen or r["drug_id"] not in drugs:
            continue
        seen.add(r["drug_id"])
        pid = "rn_" + r["drug_id"][:16]
        new_patient(conn, pid, age=78, sex="M", creatinine=3.2)
        add_med(conn, pid, r["drug_id"])
        found = [f for f in engine.check_patient(conn, pid) if f.kind == "renal"]
        if not found:
            continue
        egfr = engine.ckd_epi_2021(3.2, 78, "M")
        cases.append({"family": "renal", "patient": pid,
                      "patient_context": "78-year-old man, creatinine 3.2 mg/dL (CKD-EPI eGFR %.0f mL/min/1.73 m2)" % egfr,
                      "medications": drugs[r["drug_id"]]["generic_name"], "alert": found[0]})

    # dose: a dose above the recorded maximum, twice daily
    dose_rules = engine._rows(conn, "SELECT * FROM dose_rules ORDER BY drug_id")
    for r in dose_rules:
        if len([c for c in cases if c["family"] == "dose"]) >= PER_FAMILY["dose"]:
            break
        if r["drug_id"] not in drugs or not r["max_single"]:
            continue
        pid = "ds_" + r["drug_id"][:16]
        unit = (r["unit"] or "mg").lower()
        dose = "%g %s" % (float(r["max_single"]) * 3, unit)
        new_patient(conn, pid, age=40, sex="F", creatinine=0.8)
        add_med(conn, pid, r["drug_id"], dose=dose, frequency="twice daily")
        found = [f for f in engine.check_patient(conn, pid) if f.kind == "dose"]
        if not found:
            continue
        cases.append({"family": "dose", "patient": pid,
                      "patient_context": "40-year-old woman, normal renal function, prescribed %s twice daily" % dose,
                      "medications": drugs[r["drug_id"]]["generic_name"], "alert": found[0]})

    # drug-disease: the rule's condition on the problem list
    cond = engine._rows(conn, "SELECT * FROM condition_rules ORDER BY rule_id")
    for r in cond:
        if len([c for c in cases if c["family"] == "condition"]) >= PER_FAMILY["condition"]:
            break
        key = r["drug_key"]
        target = None
        if key.startswith("class:"):
            cls = key[6:]
            target = next((d for d in sorted(drugs) if cls in drugs[d]["classes"]), None)
        elif key in drugs:
            target = key
        if not target:
            continue
        pid = "cd_" + r["rule_id"][:18]
        new_patient(conn, pid, age=66, sex="M", conditions=r["condition"])
        add_med(conn, pid, target)
        found = [f for f in engine.check_patient(conn, pid) if f.kind == "condition"]
        if not found:
            continue
        cases.append({"family": "condition", "patient": pid,
                      "patient_context": "66-year-old man, problem list: %s" % r["condition"],
                      "medications": drugs[target]["generic_name"], "alert": found[0]})

    # duplicate therapy: two drugs sharing a class that has a duplicate rule
    dup = engine._rows(conn, "SELECT * FROM duplicate_rules ORDER BY rule_id")
    for r in dup:
        if len([c for c in cases if c["family"] == "duplicate"]) >= PER_FAMILY["duplicate"]:
            break
        members = [d for d in sorted(drugs) if r["class"] in drugs[d]["classes"]]
        if len(members) < 2:
            continue
        pid = "dp_" + r["rule_id"][:18]
        new_patient(conn, pid, age=58, sex="F", creatinine=0.9)
        add_med(conn, pid, members[0])
        add_med(conn, pid, members[1])
        found = [f for f in engine.check_patient(conn, pid) if f.kind == "duplicate"]
        if not found:
            continue
        cases.append({"family": "duplicate", "patient": pid,
                      "patient_context": "58-year-old woman, two active entries from the same class",
                      "medications": " + ".join(drugs[m]["generic_name"] for m in members[:2]),
                      "alert": found[0]})

    # allergy: a recorded class allergy against a drug of that class
    cross = engine._rows(conn, "SELECT * FROM allergy_rules ORDER BY allergen_class, drug_class")
    for r in cross:
        if len([c for c in cases if c["family"] == "allergy"]) >= PER_FAMILY["allergy"]:
            break
        members = [d for d in sorted(drugs) if r["drug_class"] in drugs[d]["classes"]]
        if not members:
            continue
        pid = "al_" + (r["allergen_class"] + "_" + r["drug_class"])[:18].replace(" ", "_")
        new_patient(conn, pid, age=52, sex="M", creatinine=0.9)
        add_allergy(conn, pid, r["allergen_class"], r["allergen_class"], "class")
        add_med(conn, pid, members[0])
        found = [f for f in engine.check_patient(conn, pid) if f.kind == "allergy"]
        if not found:
            continue
        cases.append({"family": "allergy", "patient": pid,
                      "patient_context": "52-year-old man, recorded %s allergy" % r["allergen_class"],
                      "medications": drugs[members[0]]["generic_name"], "alert": found[0]})

    return cases


def write_alert_sheet(cases, path):
    wb = Workbook()
    ws = wb.active
    ws.title = "Instructions"
    lines = [
        ("Independent alert review", True),
        ("", False),
        ("What this sheet is", True),
        ("50 alerts produced by the MedSafe rule engine, five to seven per risk family.", False),
        ("Each row is one alert exactly as the system displays it: severity, title, detail,", False),
        ("mechanism, management step and evidence line.", False),
        ("", False),
        ("What you are asked for", True),
        ("Column H: is the clinical content of the alert correct? yes / no / unsure", False),
        ("Column I: should this alert be shown to a pharmacist at all? yes / no / unsure", False),
        ("Column J: would you act on it? yes / no", False),
        ("Column K: a short comment, especially where you answered no.", False),
        ("", False),
        ("How to answer", True),
        ("Judge the alert, not the patient. The patients are synthetic and were built only", False),
        ("to trigger the rule; they are not clinical vignettes to diagnose.", False),
        ("If a rule is defensible but the wording would mislead a pharmacist, answer no on", False),
        ("column H and say why in column K.", False),
        ("", False),
        ("Nothing on this sheet has been filled in by the authors, and no alert has been", False),
        ("scored anywhere in the paper. The paper reports that the alerts were not evaluated.", False),
    ]
    for i, (text, bold) in enumerate(lines, start=1):
        c = ws.cell(row=i, column=1, value=text)
        c.font = Font(bold=bold, size=13 if i == 1 else 11)
    ws.column_dimensions["A"].width = 95

    ws2 = wb.create_sheet("Cases")
    headers = ["case_id", "family", "patient_context", "medications on the list",
               "severity", "alert title", "alert detail", "mechanism", "management",
               "evidence line",
               "alert correct? (yes/no/unsure)", "should be shown? (yes/no/unsure)",
               "would you act? (yes/no)", "comment"]
    ws2.append(headers)
    for c in ws2[1]:
        c.font = Font(bold=True)
        c.fill = HEADER_FILL
        c.alignment = Alignment(wrap_text=True, vertical="top")
    for i, case in enumerate(cases, start=1):
        a = case["alert"]
        ws2.append([f"A{i:02d}", case["family"], case["patient_context"], case["medications"],
                    a.severity, a.title, a.detail, a.mechanism, a.management, a.evidence,
                    "", "", "", ""])
    widths = [7, 12, 34, 26, 13, 30, 42, 40, 40, 34, 16, 16, 14, 40]
    for i, w in enumerate(widths, start=1):
        ws2.column_dimensions[get_column_letter(i)].width = w
    for row in ws2.iter_rows(min_row=2):
        for c in row:
            c.alignment = Alignment(wrap_text=True, vertical="top")
    dv = DataValidation(type="list", formula1='"yes,no,unsure"', allow_blank=True)
    ws2.add_data_validation(dv)
    dv.add("K2:L%d" % (len(cases) + 1))
    dv2 = DataValidation(type="list", formula1='"yes,no"', allow_blank=True)
    ws2.add_data_validation(dv2)
    dv2.add("M2:M%d" % (len(cases) + 1))
    ws2.freeze_panes = "A2"
    wb.save(path)
    return len(cases)


def write_frequency_sheet(path):
    rows = json.load(open(ROOT + "/out/fresh100.json"))["rows"]
    rule = json.load(open(ROOT + "/out/freq_rule_fresh100.json"))
    labelled = {a["index"] for a in rule["audit"]}
    wb = Workbook()
    ws = wb.active
    ws.title = "Instructions"
    lines = [
        ("Second frequency annotator, blind", True),
        ("", False),
        ("What this sheet is", True),
        ("Prescription items from the rx-pages train split. For each row you see the brand", False),
        ("name as written and the Arabic instruction. Nothing else.", False),
        ("", False),
        ("What you are asked for", True),
        ("Column D: the frequency the instruction states, using one of the values below.", False),
        ("Write exactly one value, or 'not stated' when the instruction does not state one.", False),
        ("", False),
        ("Allowed values", True),
        ("once daily", False),
        ("twice daily", False),
        ("three times daily", False),
        ("four times daily", False),
        ("once weekly", False),
        ("at night", False),
        ("not stated", False),
        ("", False),
        ("Rules of thumb", True),
        ("A count beats a time of day: 'قرص يوميا قبل النوم' is once daily, not at night.", False),
        ("'كل 12 ساعة' is twice daily; 'كل 8 ساعات' is three times daily; 'كل 6 ساعات' is four.", False),
        ("A list of times of day ('بعد الفطار والعشاء') does not state a count: use not stated.", False),
        ("Schedules with no count ('يوم بعد يوم', 'كل 3 أيام') are not stated.", False),
        ("", False),
        ("The extractor's prediction and the rule-derived labels are withheld from this sheet.", False),
    ]
    for i, (text, bold) in enumerate(lines, start=1):
        c = ws.cell(row=i, column=1, value=text)
        c.font = Font(bold=bold, size=13 if i == 1 else 11)
    ws.column_dimensions["A"].width = 95

    ws2 = wb.create_sheet("Items")
    ws2.append(["item_id", "brand name as written", "Arabic instruction", "frequency (fill in)"])
    for c in ws2[1]:
        c.font = Font(bold=True)
        c.fill = HEADER_FILL
    n = 0
    for i, r in enumerate(rows):
        if i not in labelled:
            continue
        n += 1
        ws2.append(["F%03d" % n, r["name"], r["instructions"], ""])
    ws2.column_dimensions["A"].width = 8
    ws2.column_dimensions["B"].width = 26
    ws2.column_dimensions["C"].width = 60
    ws2.column_dimensions["D"].width = 20
    for row in ws2.iter_rows(min_row=2):
        for c in row:
            c.alignment = Alignment(wrap_text=True, vertical="top")
    dv = DataValidation(type="list", allow_blank=True, formula1=(
        '"once daily,twice daily,three times daily,four times daily,once weekly,at night,not stated"'))
    ws2.add_data_validation(dv)
    dv.add("D2:D%d" % (n + 1))
    ws2.freeze_panes = "A2"
    wb.save(path)
    return n


def write_frequency_sheet_118(path):
    """All 118 development-split items, including those where nothing is stated.

    The second annotator sees every item, so the exclusion decisions the first
    annotator made can be checked rather than inherited.
    """
    rows = json.load(open(ROOT + "/out/test_frozen.json"))["rows"]
    wb = Workbook()
    ws = wb.active
    ws.title = "Instructions"
    lines = [
        ("Second frequency annotator, blind", True),
        ("", False),
        ("What this sheet is", True),
        ("All 118 medication items of the rx-pages development split, one row each,", False),
        ("in the order they appear in the source. Nothing has been filtered out.", False),
        ("For each row you see the brand name as written and the Arabic instruction.", False),
        ("", False),
        ("What you are asked for", True),
        ("Column D: the frequency the instruction states, using one of the values below.", False),
        ("Write 'not stated' whenever the instruction does not state one, including when", False),
        ("it lists times of day or names a schedule with no count. Do not guess from the", False),
        ("brand, the form or the strength: only the instruction counts.", False),
        ("", False),
        ("Allowed values", True),
        ("once daily", False),
        ("twice daily", False),
        ("three times daily", False),
        ("four times daily", False),
        ("once weekly", False),
        ("at night", False),
        ("not stated", False),
        ("", False),
        ("Rules of thumb", True),
        ("A count beats a time of day: 'قرص يوميا قبل النوم' is once daily, not at night.", False),
        ("'كل 12 ساعة' is twice daily; 'كل 8 ساعات' is three times daily; 'كل 6 ساعات' is four.", False),
        ("A single named time of day with no count ('قبل النوم', 'ليلا') is at night.", False),
        ("A list of times of day ('بعد الفطار والعشاء') states no count: not stated.", False),
        ("Schedules with no count ('يوم بعد يوم', 'كل 3 أيام') are not stated.", False),
        ("", False),
        ("The extractor's prediction, the first annotator's labels and the rule-derived", False),
        ("labels are all withheld from this sheet.", False),
    ]
    for i, (text, bold) in enumerate(lines, start=1):
        c = ws.cell(row=i, column=1, value=text)
        c.font = Font(bold=bold, size=13 if i == 1 else 11)
    ws.column_dimensions["A"].width = 95

    ws2 = wb.create_sheet("Items")
    ws2.append(["item_id", "brand name as written", "Arabic instruction", "frequency (fill in)"])
    for c in ws2[1]:
        c.font = Font(bold=True)
        c.fill = HEADER_FILL
    for i, r in enumerate(rows, start=1):
        ws2.append(["T%03d" % i, r["name"], r["instructions"], ""])
    ws2.column_dimensions["A"].width = 8
    ws2.column_dimensions["B"].width = 26
    ws2.column_dimensions["C"].width = 60
    ws2.column_dimensions["D"].width = 20
    for row in ws2.iter_rows(min_row=2):
        for c in row:
            c.alignment = Alignment(wrap_text=True, vertical="top")
    dv = DataValidation(type="list", allow_blank=True, formula1=(
        '"once daily,twice daily,three times daily,four times daily,once weekly,at night,not stated"'))
    ws2.add_data_validation(dv)
    dv.add("D2:D%d" % (len(rows) + 1))
    ws2.freeze_panes = "A2"
    wb.save(path)
    return len(rows)


def main():
    os.makedirs(ROOT + "/sheets", exist_ok=True)
    dbfile = "/tmp/sheet_cases.db"
    if os.path.exists(dbfile):
        os.remove(dbfile)
    conn = db.bootstrap(dbfile)
    cases = build_cases(conn)
    from collections import Counter
    print("cases built:", len(cases), dict(Counter(c["family"] for c in cases)))
    n1 = write_alert_sheet(cases, ROOT + "/sheets/alert_judgement_50.xlsx")
    n2 = write_frequency_sheet(ROOT + "/sheets/frequency_blind.xlsx")
    json.dump([{k: (v if k != "alert" else {
        "severity": v.severity, "title": v.title, "detail": v.detail,
        "mechanism": v.mechanism, "management": v.management, "evidence": v.evidence,
        "kind": v.kind, "rule_id": v.rule_id}) for k, v in c.items()} for c in cases],
        open(ROOT + "/out/alert_cases.json", "w"), ensure_ascii=False, indent=1)
    n3 = write_frequency_sheet_118(ROOT + "/sheets/frequency_blind_118.xlsx")
    print("alert sheet rows:", n1, "| frequency sheet rows:", n2)
    print("frequency sheet (all 118 items) rows:", n3)


if __name__ == "__main__":
    main()
