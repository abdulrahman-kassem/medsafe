"""The checking engine.

Three checks run over a patient's active medication list:

* interaction  - substance/substance, substance/class and class/class rules
* allergy      - direct match, same-class match and cross-reactivity rules
* duplication  - same substance twice, or two drugs sharing a flagged class

Every finding carries a severity, a mechanism and management text, so the
pharmacist gets an explanation rather than a red flag.
"""

from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass, field
from itertools import combinations

SEVERITY_ORDER = {"contraindicated": 4, "major": 3, "moderate": 2, "minor": 1}
SEVERITY_LABEL = {
    "contraindicated": "Contraindicated",
    "major": "Major",
    "moderate": "Moderate",
    "minor": "Minor",
}
KIND_LABEL = {
    "interaction": "Drug interaction",
    "allergy": "Allergy",
    "duplicate": "Duplicate therapy",
    "renal": "Renal dosing",
    "dose": "Dose range",
    "condition": "Drug-disease",
}


@dataclass
class Finding:
    kind: str
    severity: str
    title: str
    detail: str = ""
    mechanism: str = ""
    management: str = ""
    evidence: str = ""
    rule_id: str = ""
    drug_a: str = ""
    drug_b: str = ""
    trigger_key: str = ""
    extra: dict = field(default_factory=dict)

    @property
    def severity_rank(self) -> int:
        return SEVERITY_ORDER.get(self.severity, 0)


def _rows(conn, sql, params=()):
    return [dict(r) for r in conn.execute(sql, params).fetchall()]


def drug_index(conn) -> dict[str, dict]:
    drugs = _rows(conn, "SELECT * FROM drugs")
    for d in drugs:
        d["classes"] = [c for c in (d["classes"] or "").split("|") if c]
    return {d["drug_id"]: d for d in drugs}


def rule_index(conn) -> dict[str, list[dict]]:
    index: dict[str, list[dict]] = {}
    for r in _rows(conn, "SELECT * FROM interaction_rules"):
        index.setdefault(r["key_a"], []).append(r)
        index.setdefault(r["key_b"], []).append(r)
    return index


def keys_for(drug: dict) -> set[str]:
    return {drug["drug_id"]} | {f"class:{c}" for c in drug["classes"]}


def active_meds(conn, patient_id: str) -> list[dict]:
    return _rows(
        conn,
        """SELECT pm.*, d.generic_name, d.name_ar, d.classes, d.high_alert, d.atc_code,
                  b.brand_name_en, b.brand_name_ar, b.strength, b.form AS brand_form
           FROM patient_medications pm
           JOIN drugs d ON d.drug_id = pm.drug_id
           LEFT JOIN brands b ON b.brand_id = pm.brand_id
           WHERE pm.patient_id = ? AND pm.status = 'active'
           ORDER BY pm.start_date""",
        (patient_id,),
    )


def patient_allergies(conn, patient_id: str) -> list[dict]:
    return _rows(conn, "SELECT * FROM allergies WHERE patient_id = ? ORDER BY recorded_on", (patient_id,))


def check_interactions(meds: list[dict], drugs: dict, rules: dict) -> list[Finding]:
    findings: list[Finding] = []
    for a, b in combinations(meds, 2):
        da, db = drugs.get(a["drug_id"]), drugs.get(b["drug_id"])
        if not da or not db or da["drug_id"] == db["drug_id"]:
            continue
        keys_a, keys_b = keys_for(da), keys_for(db)
        seen = set()
        for key in keys_a | keys_b:
            for rule in rules.get(key, []):
                ka, kb = rule["key_a"], rule["key_b"]
                if not ((ka in keys_a and kb in keys_b) or (ka in keys_b and kb in keys_a)):
                    continue
                if rule["rule_id"] in seen:
                    continue
                seen.add(rule["rule_id"])
                pair = tuple(sorted([da["drug_id"], db["drug_id"]]))
                findings.append(Finding(
                    kind="interaction",
                    severity=rule["severity"],
                    title=f"{_label(da)} + {_label(db)}",
                    detail=f"{SEVERITY_LABEL[rule['severity']]} interaction"
                           + (f", onset {rule['onset']}" if rule.get("onset") else ""),
                    mechanism=rule.get("mechanism") or "",
                    management=rule.get("management") or "",
                    evidence=rule.get("evidence") or "",
                    rule_id=rule["rule_id"],
                    drug_a=pair[0],
                    drug_b=pair[1],
                    trigger_key=f"ix:{rule['rule_id']}:{pair[0]}:{pair[1]}",
                ))
    return findings


def check_allergies(conn, patient_id: str, meds: list[dict], drugs: dict) -> list[Finding]:
    allergies = patient_allergies(conn, patient_id)
    if not allergies:
        return []
    cross = _rows(conn, "SELECT * FROM allergy_rules")
    findings: list[Finding] = []
    for med in meds:
        drug = drugs.get(med["drug_id"])
        if not drug:
            continue
        classes = set(drug["classes"])
        for allergy in allergies:
            key = (allergy.get("allergen_key") or "").strip()
            if not key:
                continue
            if allergy["kind"] == "drug" and key == drug["drug_id"]:
                findings.append(Finding(
                    kind="allergy", severity="contraindicated",
                    title=f"{_label(drug)} — recorded allergy",
                    detail=f"Patient has a recorded allergy to {allergy['allergen']}"
                           + (f": {allergy['reaction']}" if allergy.get("reaction") else ""),
                    mechanism="The patient has already reacted to this substance.",
                    management=f"Do not give {drug['generic_name']}. Choose an alternative class and document the substitution.",
                    evidence=f"Allergy recorded {allergy.get('recorded_on') or 'date unknown'}.",
                    rule_id="allergy_direct", drug_a=drug["drug_id"],
                    trigger_key=f"al:{allergy['allergy_id']}:{drug['drug_id']}",
                ))
            elif allergy["kind"] == "class" and key in classes:
                findings.append(Finding(
                    kind="allergy", severity="contraindicated",
                    title=f"{_label(drug)} — same class as recorded allergy",
                    detail=f"Recorded allergy to the {key} class"
                           + (f": {allergy['reaction']}" if allergy.get("reaction") else ""),
                    mechanism=f"{drug['generic_name']} belongs to the {key} class the patient reacted to.",
                    management=f"Avoid the whole {key} class and pick a structurally unrelated alternative.",
                    evidence=f"Allergy recorded {allergy.get('recorded_on') or 'date unknown'}.",
                    rule_id="allergy_class", drug_a=drug["drug_id"],
                    trigger_key=f"al:{allergy['allergy_id']}:{drug['drug_id']}",
                ))
            for rule in cross:
                if rule["allergen_class"] != key:
                    continue
                if rule["drug_class"] not in classes:
                    continue
                findings.append(Finding(
                    kind="allergy", severity=rule["severity"],
                    title=f"{_label(drug)} — cross-reactivity with {key} allergy",
                    detail=rule.get("label") or f"Possible cross-reactivity with {key}",
                    mechanism=f"Structural similarity between {drug['generic_name']} ({rule['drug_class']}) "
                              f"and the {key} the patient reacted to.",
                    management=rule.get("note") or "Review the reaction history before giving this drug.",
                    evidence=f"Allergy recorded {allergy.get('recorded_on') or 'date unknown'}; cross-reactivity rule {key} to {rule['drug_class']}.",
                    rule_id=f"xreact:{rule['allergen_class']}:{rule['drug_class']}",
                    drug_a=drug["drug_id"],
                    trigger_key=f"al:{allergy['allergy_id']}:{drug['drug_id']}:{rule['drug_class']}",
                ))
    return findings


def check_duplicates(conn, meds: list[dict], drugs: dict) -> list[Finding]:
    dup_rules = {r["class"]: r for r in _rows(conn, "SELECT * FROM duplicate_rules")}
    findings: list[Finding] = []
    for a, b in combinations(meds, 2):
        da, db = drugs.get(a["drug_id"]), drugs.get(b["drug_id"])
        if not da or not db:
            continue
        pair = tuple(sorted([da["drug_id"], db["drug_id"]]))
        if da["drug_id"] == db["drug_id"]:
            findings.append(Finding(
                kind="duplicate", severity="major",
                title=f"{_label(da)} recorded twice",
                detail=f"Two active entries of the same substance ({da['generic_name']}).",
                mechanism="The same active substance is prescribed twice, so the patient receives a double dose.",
                management="Confirm which entry is correct, stop the duplicate and reconcile the dose.",
                rule_id="dup_same_drug", drug_a=pair[0], drug_b=pair[1],
                trigger_key=f"dup:same:{pair[0]}",
            ))
            continue
        shared = set(da["classes"]) & set(db["classes"])
        for cls in sorted(shared):
            rule = dup_rules.get(cls)
            if not rule:
                continue
            findings.append(Finding(
                kind="duplicate", severity=rule["severity"],
                title=f"{_label(da)} + {_label(db)} — two {cls} drugs",
                detail=rule.get("message") or f"Two drugs from the {cls} class.",
                mechanism=f"Both drugs act through the {cls} mechanism, so the effects add up instead of complementing each other.",
                management=rule.get("management") or f"Keep one {cls} agent.",
                rule_id=rule["rule_id"], drug_a=pair[0], drug_b=pair[1],
                trigger_key=f"dup:{rule['rule_id']}:{pair[0]}:{pair[1]}",
            ))
    return findings


def ckd_epi_2021(creatinine_mg_dl: float, age: int, sex: str) -> float:
    """eGFR by the CKD-EPI 2021 creatinine equation (race-free)."""
    female = str(sex).upper().startswith("F")
    kappa = 0.7 if female else 0.9
    alpha = -0.241 if female else -0.302
    ratio = creatinine_mg_dl / kappa
    egfr = (142 * min(ratio, 1) ** alpha * max(ratio, 1) ** -1.200
            * 0.9938 ** age * (1.012 if female else 1.0))
    return round(egfr, 1)


RENAL_ACTION_SEVERITY = {"avoid": "contraindicated", "reduce": "major", "monitor": "moderate"}


def check_renal(conn, patient: dict | None, meds: list[dict], drugs: dict) -> list[Finding]:
    """Renal dosing rules, driven by the patient's eGFR and data/renal_rules.psv."""
    if not patient or patient.get("egfr") is None:
        return []
    egfr = float(patient["egfr"])
    rules = _rows(conn, "SELECT * FROM renal_rules ORDER BY drug_id, egfr_below")
    findings = []
    for med in meds:
        drug = drugs.get(med["drug_id"])
        if not drug:
            continue
        applicable = [r for r in rules
                      if r["drug_id"] == drug["drug_id"] and egfr < r["egfr_below"]]
        if not applicable:
            continue
        # the tightest threshold that applies is the most specific advice
        rule = min(applicable, key=lambda r: r["egfr_below"])
        severity = RENAL_ACTION_SEVERITY.get(rule["action"], "moderate")
        findings.append(Finding(
            kind="renal", severity=severity,
            title=f"{_label(drug)} — eGFR {egfr:g} mL/min",
            detail=f"{rule['action'].title()} at this renal function "
                   f"(rule applies below eGFR {rule['egfr_below']}). {rule['advice'] or ''}".strip(),
            mechanism=rule["mechanism"] or "",
            management=rule["advice"] or "",
            evidence=rule.get("evidence") or "",
            rule_id=f"renal:{rule['drug_id']}:{rule['egfr_below']}",
            drug_a=drug["drug_id"],
            trigger_key=f"renal:{rule['drug_id']}:{rule['egfr_below']}",
        ))
    return findings


TIMES_PER_DAY = [
    (re.compile(r"every\s*(\d+)\s*hour"), "interval"),
    (re.compile(r"four times|qid|qds|\b4\b"), 4.0),
    (re.compile(r"three times|tds|tid|\b3\b"), 3.0),
    (re.compile(r"twice|bd\b|bid|\b2\b"), 2.0),
    (re.compile(r"once|daily|nocte|at night|\b1\b"), 1.0),
]
UNIT_TO_MG = {"mg": 1.0, "g": 1000.0, "mcg": 0.001}


def times_per_day(frequency: str | None) -> float | None:
    """Daily administration count from a frequency string, or None if unknown."""
    text = (frequency or "").strip().lower()
    if not text or "as needed" in text or "prn" in text:
        return None
    for pattern, value in TIMES_PER_DAY:
        m = pattern.search(text)
        if not m:
            continue
        if value == "interval":
            hours = float(m.group(1))
            return round(24.0 / hours, 2) if hours else None
        return float(value)
    return None


def parse_dose(dose: str | None) -> tuple[float, str] | None:
    if not dose:
        return None
    m = re.match(r"\s*(\d+(?:\.\d+)?)\s*(mg|mcg|g|ml|iu|%)?\b", dose.strip().lower())
    if not m:
        return None
    unit = (m.group(2) or "").strip()
    return float(m.group(1)), unit


def check_dose(conn, meds: list[dict], drugs: dict) -> list[Finding]:
    """Daily and single dose ceilings from data/dose_rules.psv."""
    rules = {r["drug_id"]: r for r in _rows(conn, "SELECT * FROM dose_rules")}
    findings = []
    for med in meds:
        drug = drugs.get(med["drug_id"])
        rule = rules.get(med["drug_id"])
        if not drug or not rule:
            continue
        parsed = parse_dose(med.get("dose"))
        if not parsed:
            continue
        single, unit = parsed
        if not unit or unit not in UNIT_TO_MG:
            continue
        rule_unit = (rule["unit"] or "mg").lower()
        if rule_unit not in UNIT_TO_MG or unit not in UNIT_TO_MG:
            continue
        single_in_rule_unit = single * UNIT_TO_MG[unit] / UNIT_TO_MG[rule_unit]
        per_day = times_per_day(med.get("frequency"))
        over_single = single_in_rule_unit > float(rule["max_single"]) + 1e-9
        daily = None if per_day is None else round(single_in_rule_unit * per_day, 2)
        over_daily = daily is not None and daily > float(rule["max_daily"]) + 1e-9
        if not (over_single or over_daily):
            continue
        bits = [f"Prescribed {med.get('dose')} {med.get('frequency') or ''}".strip()]
        if daily is not None:
            bits.append(f"= {daily:g} {rule_unit} per day")
        bits.append(f"ceiling {float(rule['max_daily']):g} {rule_unit} per day"
                    if over_daily else f"single-dose ceiling {float(rule['max_single']):g} {rule_unit}")
        findings.append(Finding(
            kind="dose", severity="major",
            title=f"{_label(drug)} — dose above the ceiling",
            detail=" ".join(bits) + ".",
            mechanism="The prescribed amount is above the maximum stated for this drug, so dose-related "
                      "toxicity becomes more likely.",
            management=f"Reduce to the licensed range ({rule['note'] or 'see the label'}).",
            evidence=rule.get("evidence") or "",
            rule_id=f"dose:{rule['drug_id']}",
            drug_a=drug["drug_id"],
            trigger_key=f"dose:{rule['drug_id']}:{med.get('med_id')}",
        ))
    return findings


def check_conditions(conn, patient: dict | None, meds: list[dict], drugs: dict) -> list[Finding]:
    """Drug-disease rules matched against the patient's problem list."""
    if not patient:
        return []
    problems = (patient.get("conditions") or "").lower()
    if not problems:
        return []
    rules = _rows(conn, "SELECT * FROM condition_rules")
    findings = []
    best: dict[tuple[str, str], Finding] = {}
    for rule in rules:
        terms = [t for t in (rule["match_terms"] or "").split("|") if t]
        if not any(term in problems for term in terms):
            continue
        for med in meds:
            drug = drugs.get(med["drug_id"])
            if not drug:
                continue
            key = rule["drug_key"]
            if key.startswith("class:"):
                if key[6:] not in drug["classes"]:
                    continue
            elif key != drug["drug_id"]:
                continue
            candidate = Finding(
                kind="condition", severity=rule["severity"],
                title=f"{_label(drug)} with {rule['condition'].lower()}",
                detail=f"{rule['condition']} is on the problem list.",
                mechanism=rule["mechanism"] or "",
                management=rule["management"] or "",
                evidence=f"Drug-disease rule {rule['rule_id']} matched on the recorded problem list.",
                rule_id=rule["rule_id"], drug_a=drug["drug_id"],
                trigger_key=f"cond:{rule['rule_id']}:{drug['drug_id']}",
            )
            # one finding per drug and condition, keeping the most severe wording
            key = (drug["drug_id"], rule["condition"])
            if key not in best or candidate.severity_rank > best[key].severity_rank:
                best[key] = candidate
    return list(best.values())


def short_label(name: str | None, brand: str | None = None) -> str:
    """Two letters for a map node: no digits, no punctuation, Arabic kept as is."""
    for source in (brand, name):
        if not source:
            continue
        words = [w for w in re.split(r"[\s/+,&.-]+", source) if w]
        letters = "".join(re.sub(r"[^A-Za-z\u0600-\u06FF]", "", w)[:1] for w in words[:2])
        letters = re.sub(r"[^A-Za-z\u0600-\u06FF]", "", letters)
        if letters:
            return letters.upper() if letters.isascii() else letters
    return "?"


def _letters(source: str | None, n: int) -> str:
    letters = re.sub(r"[^A-Za-z\u0600-\u06FF]", "", source or "")
    head = letters[:n]
    return head.upper() if head.isascii() else head


def assign_map_labels(entries: list[dict]) -> dict[str, str]:
    """Short node labels, lengthened only where two drugs would collide."""
    widths = {e["id"]: 1 for e in entries}
    labels: dict[str, str] = {}
    for _ in range(5):
        labels = {e["id"]: _letters(e.get("brand") or e.get("name") or "?", widths[e["id"]])
                  for e in entries}
        seen: dict[str, int] = {}
        for lab in labels.values():
            seen[lab] = seen.get(lab, 0) + 1
        clashes = [i for i, lab in labels.items() if seen[lab] > 1]
        if not clashes:
            break
        for i in clashes:
            widths[i] += 1
    return labels


def _label(drug: dict) -> str:
    return drug.get("generic_name") or drug.get("drug_id", "")


def dedupe(findings: list[Finding]) -> list[Finding]:
    seen, out = set(), []
    for f in findings:
        if f.trigger_key in seen:
            continue
        seen.add(f.trigger_key)
        out.append(f)
    out.sort(key=lambda f: (-f.severity_rank, f.kind, f.title))
    return out


def check_patient(conn, patient_id: str, extra_drug_ids: list[str] | None = None) -> list[Finding]:
    """Full check for a patient, optionally screening candidate drugs too."""
    patient = conn.execute("SELECT * FROM patients WHERE patient_id = ?", (patient_id,)).fetchone()
    patient = dict(patient) if patient else None
    if patient and patient.get("creatinine_mg_dl") and patient.get("age"):
        patient["egfr"] = ckd_epi_2021(float(patient["creatinine_mg_dl"]), int(patient["age"]),
                                       patient.get("sex") or "M")
    drugs = drug_index(conn)
    rules = rule_index(conn)
    meds = active_meds(conn, patient_id)
    candidates = [d for d in (extra_drug_ids or []) if d in drugs]
    for cid in candidates:
        meds = meds + [{
            "med_id": f"candidate:{cid}", "patient_id": patient_id, "drug_id": cid,
            "brand_id": None, "dose": "", "route": "", "frequency": "",
            "start_date": "", "prescriber": "", "status": "candidate", "source": "candidate",
        }]
    findings = []
    findings += check_interactions(meds, drugs, rules)
    findings += check_allergies(conn, patient_id, meds, drugs)
    findings += check_duplicates(conn, meds, drugs)
    if not candidates:
        findings += check_renal(conn, patient, meds, drugs)
        findings += check_dose(conn, meds, drugs)
    findings += check_conditions(conn, patient, meds, drugs)
    result = dedupe(findings)
    # alert keys and anchors are scoped to the patient so the same rule firing for
    # two patients never collides
    for f in result:
        f.trigger_key = f"{patient_id}|{f.trigger_key}"
    return result


def summarise(findings: list[Finding]) -> dict:
    counts = {s: 0 for s in SEVERITY_ORDER}
    by_kind: dict[str, int] = {}
    for f in findings:
        counts[f.severity] = counts.get(f.severity, 0) + 1
        by_kind[f.kind] = by_kind.get(f.kind, 0) + 1
    counts["total"] = len(findings)
    return {"by_severity": counts, "by_kind": by_kind, "total": len(findings)}
