"""Third-round analysis: both frequency rules, cluster bootstrap, flag tiers.

Everything here is computed from the shipped artefacts only:
  out/test_frozen.json   the 118-item development split, frozen build
  out/fresh100.json      the 100-page held-out draw, same build
  gold_freq.py           the author's 66 hand labels for the development split
"""
import importlib.util
import os
import json
import math
import random
import sys
from collections import Counter

def _first(*paths):
    for p in paths:
        if os.path.exists(p):
            return p
    return paths[-1]


BASE = os.environ.get("REV_BASE") or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TEST_JSON = _first(BASE + "/out/test_frozen.json", BASE + "/evaluation/test_frozen.json")
FRESH_JSON = _first(BASE + "/out/fresh100.json", BASE + "/evaluation/fresh100.json")
OUT_JSON = os.environ.get("REV_OUT") or (
    BASE + "/out/rev3_analysis.json" if os.path.isdir(BASE + "/out") else "/tmp/rev3_analysis.json")
sys.path.insert(0, _first(BASE + "/evaluation", BASE + "/scripts"))
import freq_rule  # noqa: E402

_GOLD = os.path.join(os.path.dirname(os.path.abspath(__file__)), "gold_freq.py")
if not os.path.exists(_GOLD):
    _GOLD = "/workspace/medsafe-eval/gold_freq.py"
spec = importlib.util.spec_from_file_location("gf", _GOLD)
gf = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gf)

EQUIV = gf.EQUIV
GOLD = gf.GOLD          # author's hand labels, index -> label (66 items)


def canon(v):
    return EQUIV.get(v or "", v or "")


def rule_labels(rows, with_time_clause):
    """Label every row with freq_rule under rule B (three clauses) or A (two)."""
    saved = freq_rule.NIGHT
    if not with_time_clause:
        freq_rule.NIGHT = ()
    try:
        out, excl = {}, Counter()
        for i, r in enumerate(rows):
            lab, why = freq_rule.label(r["instructions"])
            if lab is None:
                excl[why] += 1
            else:
                out[i] = lab
        return out, excl
    finally:
        freq_rule.NIGHT = saved


def score(rows, gold):
    tp = fp = fn = 0
    errs = []
    for i, want in gold.items():
        got = canon(rows[i]["freq_pred"])
        if got == want:
            tp += 1
        else:
            if got:
                fp += 1
            fn += 1
            errs.append({"index": i, "name": rows[i]["name"],
                         "gold": want, "pred": got or "MISS"})
    p = tp / (tp + fp) if tp + fp else 0.0
    r = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * p * r / (p + r) if p + r else 0.0
    return {"labelled": len(gold), "correct": tp, "precision": round(p, 4),
            "recall": round(r, 4), "f1": round(f1, 4), "errors": errs}


# ---------- bootstrap ----------
def pct_ci(values, lo=2.5, hi=97.5):
    v = sorted(values)
    def q(p):
        k = (len(v) - 1) * p / 100.0
        f, c = int(k), min(int(k) + 1, len(v) - 1)
        return v[f] + (v[c] - v[f]) * (k - f)
    return [round(q(lo), 4), round(q(hi), 4)]


def wilson(k, n, z=1.959964):
    """Wilson score interval for a proportion, in percent. Assumes independent items."""
    if not n:
        return [None, None]
    p = k / n
    d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d
    h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return [round(100 * max(0.0, c - h), 1), round(100 * min(1.0, c + h), 1)]


def cluster_bootstrap(rows, stat_fn, reps=10000, seed=20261227):
    """Resample whole prescriptions (pages) with replacement."""
    by_page = {}
    for i, r in enumerate(rows):
        by_page.setdefault(r["page"], []).append(i)
    pages = list(by_page)
    rnd = random.Random(seed)
    vals = []
    for _ in range(reps):
        idx = []
        for _ in range(len(pages)):
            idx.extend(by_page[rnd.choice(pages)])
        v = stat_fn(idx)
        if v is not None:
            vals.append(v)
    return pct_ci(vals), len(vals)


def ratio(rows, idx, num, den):
    n = sum(1 for i in idx if num(rows[i]))
    d = sum(1 for i in idx if den(rows[i]))
    return (100.0 * n / d) if d else None


def f1_stat(rows, idx, gold):
    tp = fp = fn = 0
    for i in idx:
        if i not in gold:
            continue
        got = canon(rows[i]["freq_pred"])
        if got == gold[i]:
            tp += 1
        else:
            if got:
                fp += 1
            fn += 1
    if tp + fp + fn == 0:
        return None
    p = tp / (tp + fp) if tp + fp else 0.0
    r = tp / (tp + fn) if tp + fn else 0.0
    return (2 * p * r / (p + r)) if p + r else 0.0


def norm_dose(s, synonyms=True):
    import re
    if not s:
        return ""
    s = str(s).lower().replace("\u00b5g", "mcg")
    s = re.sub(r"\s+", " ", s).strip()
    m = re.search(r"(\d+(?:[.,]\d+)?)\s*([a-z%]+)", s)
    if not m:
        return s
    val, unit = m.group(1).replace(",", "."), m.group(2)
    SYN = {"gm": "g", "gms": "g", "gram": "g", "grams": "g", "ug": "mcg",
           "\u00b5g": "mcg", "mcg": "mcg", "mg": "mg", "ml": "ml", "iu": "iu",
           "units": "units", "unit": "units", "%": "%"}
    if synonyms:
        unit = SYN.get(unit, unit)
    return f"{val} {unit}"


FORM_MAP = {
    "tab": "tablet", "tabs": "tablet", "tablet": "tablet",
    "cap": "capsule", "caps": "capsule", "capsule": "capsule",
    "syp": "syrup", "susp": "syrup", "suspension": "syrup", "solution": "syrup",
    "syrup": "syrup", "elixir": "syrup",
    "drops": "drops", "drop": "drops",
    "cream": "cream", "oint": "cream", "ointment": "cream",
    "amp": "ampoule", "ampoule": "ampoule", "vial": "vial",
    "supp": "suppository", "suppository": "suppository",
    "spray": "inhaler", "inhaler": "inhaler", "pen": "pen",
}


def report(name, rows, gold, time_clause):
    res = {"name": name, "items": len(rows),
           "documents": len({r["page"] for r in rows})}
    res["resolved"] = {"n": sum(1 for r in rows if r["drug_id"]), "d": len(rows)}
    res["flagged"] = {"n": sum(1 for r in rows if r["review"]), "d": len(rows)}
    s_rows = [i for i, r in enumerate(rows) if r["strength"]]
    res["strength"] = {"n": sum(1 for i in s_rows
                                if norm_dose(rows[i]["strength"]) == norm_dose(rows[i]["dose_pred"])),
                       "d": len(s_rows)}
    res["strength_raw"] = {"n": sum(1 for i in s_rows
                                    if norm_dose(rows[i]["strength"], False) == norm_dose(rows[i]["dose_pred"], False)),
                           "d": len(s_rows)}
    f_rows = [i for i, r in enumerate(rows) if FORM_MAP.get(r["form_gold"])]
    res["form"] = {"n": sum(1 for i in f_rows if rows[i]["form_pred"] == FORM_MAP[rows[i]["form_gold"]]),
                   "d": len(f_rows)}
    a_rows = [i for i, r in enumerate(rows) if not r["strength"]]
    res["absent"] = {"n": sum(1 for i in a_rows if not rows[i]["dose_pred"]), "d": len(a_rows)}
    # frequency under this rule
    labels, excl = rule_labels(rows, time_clause)
    res["freq"] = {"rule": "B (count, interval, single named time)" if time_clause
                   else "A (count, interval only)",
                   "labelled": len(labels), "excluded": dict(excl),
                   "score": {k: v for k, v in score(rows, labels).items() if k != "errors"}}
    # bootstrap
    ci, reps = {}, 0
    for key, num, den in (
        ("resolved", lambda r: bool(r["drug_id"]), lambda r: True),
        ("flagged", lambda r: bool(r["review"]), lambda r: True),
        ("strength", lambda r: bool(r["strength"]) and norm_dose(r["strength"]) == norm_dose(r["dose_pred"]),
         lambda r: bool(r["strength"])),
        ("strength_raw", lambda r: bool(r["strength"]) and norm_dose(r["strength"], False) == norm_dose(r["dose_pred"], False),
         lambda r: bool(r["strength"])),
        ("form", lambda r: bool(FORM_MAP.get(r["form_gold"])) and r["form_pred"] == FORM_MAP[r["form_gold"]],
         lambda r: bool(FORM_MAP.get(r["form_gold"]))),
        ("absent", lambda r: not r["strength"] and not r["dose_pred"], lambda r: not r["strength"]),
    ):
        ci[key + "_pct"], reps = cluster_bootstrap(rows, lambda idx, n=num, d=den: ratio(rows, idx, n, d))
    labels_a = rule_labels(rows, False)[0]
    res["freq_a"] = {"rule": "A (count, interval only)", "labelled": len(labels_a),
                     "score": {k: v for k, v in score(rows, labels_a).items() if k != "errors"}}
    res["wilson_pct"] = {key: wilson(res[key]["n"], res[key]["d"])
                         for key in ("resolved", "flagged", "strength", "strength_raw", "form", "absent")}
    ci["freq_f1_ruleB"] = cluster_bootstrap(rows, lambda idx: f1_stat(rows, idx, labels))[0]
    ci["freq_f1_ruleA"] = cluster_bootstrap(rows, lambda idx: f1_stat(rows, idx, labels_a))[0]
    res["ci95_cluster_bootstrap"] = ci
    res["bootstrap_reps"] = reps
    res["bootstrap_unit"] = "prescription (page id), resampled with replacement"
    return res


def main():
    test = json.load(open(TEST_JSON))["rows"]
    fresh = json.load(open(FRESH_JSON))["rows"]

    out = {}
    out["test"] = report("development test split", test, GOLD, True)
    out["fresh100"] = report("held-out draw", fresh, None, True)

    # the author's own labels: how many are night-derived, and the score with and without them
    labB, _ = rule_labels(test, True)
    labA, _ = rule_labels(test, False)
    night = sorted(i for i in GOLD if i not in labA)
    out["hand_labels"] = {
        "n": len(GOLD),
        "night_derived_indices": night,
        "night_derived": [{"index": i, "name": test[i]["name"],
                           "instructions": test[i]["instructions"],
                           "label": GOLD[i]} for i in night],
        "score_all_66": {k: v for k, v in score(test, GOLD).items() if k != "errors"},
        "score_without_night_62": {k: v for k, v in score(
            test, {i: v for i, v in GOLD.items() if i not in night}).items() if k != "errors"},
        "ruleB_reproduces_hand_labels": sum(1 for i in GOLD if labB.get(i) == GOLD[i]),
        "ruleB_extra_labels": sorted(set(labB) - set(GOLD)),
        "ruleA_reproduces_hand_labels": sum(1 for i in GOLD if labA.get(i) == GOLD[i]),
        "ruleA_labelled": len(labA),
        "ruleB_labelled": len(labB),
        "ruleA_extra_labels": sorted(set(labA) - set(GOLD)),
        "ci95_cluster_bootstrap": {
            "f1_all_66": cluster_bootstrap(test, lambda idx: f1_stat(test, idx, GOLD))[0],
            "f1_62": cluster_bootstrap(
                test, lambda idx: f1_stat(test, idx, {i: v for i, v in GOLD.items()
                                                      if i not in night}))[0],
        },
    }
    t, f = out["test"], out["fresh100"]
    out["flag_reasons_test"] = Counter(
        ("no catalogue match" if not r["drug_id"] else
         "no dose found in the line" if "no dose" in (r["review_note"] or "") else
         "approximate/generic match") for r in test if r["review"])

    hl = out["hand_labels"]
    out["deltas"] = {
        "dev_f1_all66_vs_62": round(hl["score_all_66"]["f1"] - hl["score_without_night_62"]["f1"], 4),
        "dev_f1_all66": hl["score_all_66"]["f1"],
        "dev_f1_62": hl["score_without_night_62"]["f1"],
        "fresh_f1_ruleB": f["freq"]["score"]["f1"],
        "fresh_f1_ruleA": f["freq_a"]["score"]["f1"],
        "fresh_f1_ruleB_vs_A": round(f["freq"]["score"]["f1"] - f["freq_a"]["score"]["f1"], 4),
        "fresh_ruleA_labelled": f["freq_a"]["labelled"],
        "fresh_ruleA_correct": f["freq_a"]["score"]["correct"],
    }

    json.dump(out, open(OUT_JSON, "w"), ensure_ascii=False, indent=1)
    print(json.dumps({k: v for k, v in out.items() if k != "hand_labels"}, indent=1, ensure_ascii=False)[:3000])
    print("hand_labels:", json.dumps({k: v for k, v in out["hand_labels"].items()
                                      if k not in ("night_derived",)}, indent=1, ensure_ascii=False))
    print("night-derived:", json.dumps(out["hand_labels"]["night_derived"], ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
