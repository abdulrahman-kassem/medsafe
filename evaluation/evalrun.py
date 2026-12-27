"""Parameterised re-run of the field-level evaluation.

Same measurements as evaluate.py in the working tree, but the build under test,
the annotation file and the document subset are arguments, so the shipped build
can be frozen once and measured on any split without editing code.

Scoring rules are stated here rather than inherited silently:
  * strength is scored after unit-synonym normalisation (gm == g, ug == mcg,
    iu == iu), which is the rule the manuscript states;
  * an item is "resolved" when the pipeline returns a substance for it, and the
    match method is recorded so exact-brand, generic and fuzzy matches can be
    reported apart;
  * review flags are taken from the extractor's own review_note, and an item
    with no match at all is recorded as "no catalogue match", not as a silent 1.

usage: python3 evalrun.py --build DIR --parquet FILE [--ids FILE] --out FILE
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter

import pyarrow.parquet as pq

FORM_MAP = {
    "tab": "tablet", "tabs": "tablet", "tablet": "tablet",
    "cap": "capsule", "caps": "capsule", "capsule": "capsule",
    "syp": "syrup", "susp": "syrup", "suspension": "syrup", "solution": "syrup",
    "syrup": "syrup", "elixir": "syrup",
    "drops": "drops", "drop": "drops",
    "cream": "cream", "oint": "cream", "ointment": "cream",
    "amp": "ampoule", "ampoule": "ampoule", "vial": "vial",
    "supp": "suppository", "suppository": "suppository",
    "spray": "inhaler", "inhaler": "inhaler",
    "pen": "pen",
}

UNIT_SYNONYMS = {"gm": "g", "gms": "g", "gram": "g", "grams": "g",
                 "ug": "mcg", "\u00b5g": "mcg", "mcg": "mcg",
                 "mg": "mg", "ml": "ml", "iu": "iu", "units": "units",
                 "unit": "units", "%": "%"}


def norm_dose(s, synonyms=True):
    if not s:
        return ""
    s = str(s).lower().replace("\u00b5g", "mcg")
    s = re.sub(r"\s+", " ", s).strip()
    m = re.search(r"(\d+(?:[.,]\d+)?)\s*([a-z%]+)", s)
    if not m:
        return s
    val, unit = m.group(1).replace(",", "."), m.group(2)
    if synonyms:
        unit = UNIT_SYNONYMS.get(unit, unit)
    return f"{val} {unit}"


def load_gold(path, ids=None):
    df = pq.read_table(path).to_pandas()
    if ids is not None:
        df = df[df["id"].isin(ids)]
    items = []
    for _, row in df.iterrows():
        ans = None
        for m in row["messages"]:
            if m.get("role") == "assistant":
                ans = m["content"][0]["text"]
        if not ans:
            continue
        try:
            j = json.loads(ans)
        except json.JSONDecodeError:
            continue
        for med in j.get("medications", []):
            items.append({
                "page": row["id"],
                "name": (med.get("name") or "").strip(),
                "form_gold": (med.get("dosage_form") or "").strip().lower(),
                "strength": med.get("strength"),
                "instructions": (med.get("instructions_ar") or "").strip(),
            })
    return items


def measure(rows):
    resolved = [r for r in rows if r["drug_id"]]
    methods = Counter(r["match_method"] for r in resolved)
    form_rows = [r for r in rows if FORM_MAP.get(r["form_gold"])]
    form_ok = [r for r in form_rows if r["form_pred"] == FORM_MAP[r["form_gold"]]]
    s_rows = [r for r in rows if r["strength"]]
    s_ok_raw = [r for r in s_rows if norm_dose(r["strength"], False) == norm_dose(r["dose_pred"], False)]
    s_ok = [r for r in s_rows if norm_dose(r["strength"]) == norm_dose(r["dose_pred"])]
    absent = [r for r in rows if not r["strength"]]
    absent_ok = [r for r in absent if not r["dose_pred"]]
    flagged = [r for r in rows if r["review"]]
    reasons = Counter()
    for r in flagged:
        if not r["drug_id"]:
            reasons["no catalogue match"] += 1
        else:
            for part in (r["review_note"] or "unstated").split("; "):
                reasons[part] += 1
    return {
        "documents": len({r["page"] for r in rows}), "items": len(rows),
        "resolved": len(resolved), "resolved_pct": round(100 * len(resolved) / len(rows), 1),
        "resolved_exact": methods.get("exact", 0),
        "resolved_generic": methods.get("generic", 0),
        "resolved_fuzzy": methods.get("fuzzy", 0),
        "flagged": len(flagged), "flagged_pct": round(100 * len(flagged) / len(rows), 1),
        "flag_reasons": dict(reasons),
        "form_scoreable": len(form_rows), "form_correct": len(form_ok),
        "form_pct": round(100 * len(form_ok) / max(1, len(form_rows)), 1),
        "strength_scoreable": len(s_rows), "strength_correct_raw": len(s_ok_raw),
        "strength_correct": len(s_ok),
        "strength_pct": round(100 * len(s_ok) / max(1, len(s_rows)), 1),
        "strength_absent": len(absent), "strength_absent_ok": len(absent_ok),
        "strength_absent_pct": round(100 * len(absent_ok) / max(1, len(absent)), 1),
        "freq_produced": sum(1 for r in rows if r["freq_pred"]),
    }


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--build", required=True)
    ap.add_argument("--parquet", required=True)
    ap.add_argument("--ids", default=None)
    ap.add_argument("--out", required=True)
    a = ap.parse_args()

    sys.path.insert(0, a.build)
    from medsafe import db, seed, extract  # noqa: E402

    ids = None
    if a.ids:
        ids = {ln.strip() for ln in open(a.ids) if ln.strip()}
    items = load_gold(a.parquet, ids)
    conn = db.bootstrap("/tmp/eval_%d.db" % abs(hash(a.build)))
    lex = seed.build_lexicon(conn)

    rows = []
    for it in items:
        text = " ".join(p for p in [it["name"], str(it["strength"] or ""), it["instructions"]] if p)
        res = extract.extract(text, lex)
        got = res["items"][0] if res["items"] else None
        dose, _unit = extract._dose(text)
        rows.append({
            **it, "text": text,
            "drug_id": got.drug_id if got else None,
            "brand_id": got.brand_id if got else None,
            "match_method": got.match_method if got else "",
            "confidence": got.confidence if got else 0.0,
            "review": (got.needs_review if got else 1),
            "review_note": got.review_note if got else "",
            "leftovers": res.get("leftovers", []),
            "dose_pred": dose,
            "form_pred": extract._form(text),
            "freq_pred": extract._frequency(text),
            "route_pred": extract._route(text, extract._form(text)),
            "dur_pred": extract._duration(text),
        })

    m = measure(rows)
    m["build"] = a.build
    m["parquet"] = a.parquet
    m["ids_file"] = a.ids
    json.dump({"metrics": m, "rows": rows}, open(a.out, "w"), ensure_ascii=False, indent=1)
    print(json.dumps(m, indent=1))


if __name__ == "__main__":
    main()
