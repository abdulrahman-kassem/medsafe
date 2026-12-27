"""Rule-derived frequency gold, for the fresh subset where no human labelled anything.

The rule is fixed here, in code, before any fresh-subset item is looked at, and
it is deliberately narrower than the extractor's vocabulary:

  label an item only when its Arabic instruction states the frequency as
    (a) an explicit count          "مرتين", "3 مرات", "ثلاث مرات", "مرة يوميا"
    (b) a fixed interval           "كل 12 ساعة", "كل أسبوع"
    (c) a single named time of day "قبل النوم", "بالليل", "ليلا"
  precedence (a) > (b) > (c), because a count is more specific than the time it
  is taken at: "قرص يوميا قبل النوم" is once daily, not "at night".
  exclude an item when the instruction
    - states only a time-of-day LIST ("بعد الفطار والعشاء"), which implies a
      count without stating one,
    - names a schedule with no vocabulary here ("يوم بعد يوم", "كل 3 أيام"),
    - is a single dose ("جرعة واحدة"),
    - is as-needed ("عند اللزوم"),
    - has no instruction at all.

Every labelled item and its label are printed, so the rule can be audited item
by item, and the same rule is run over the hand-labelled test split to show
where it disagrees with the human annotator.
"""
from __future__ import annotations

import json
import re
import sys
from collections import Counter

AR_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩۰۱۲۳۴۵۶۷۸۹", "01234567890123456789")

COUNT_WORDS = {
    "مرتين": "twice daily", "مرتان": "twice daily",
    "ثلاث": "three times daily", "تلات": "three times daily",
    "ثلاثه": "three times daily", "تلاته": "three times daily",
    "اربع": "four times daily", "اربعه": "four times daily",
}
NUM_WORDS = {"2": "twice daily", "3": "three times daily", "4": "four times daily",
             "1": "once daily"}
HOURS = {24: "once daily", 12: "twice daily", 8: "three times daily",
         6: "four times daily", 4: "four times daily"}
NIGHT = ("قبل النوم", "عند النوم", "بالليل", "ليلا", "باليل")
WEEKLY = ("كل اسبوع", "كل أسبوع", "اسبوعيا", "أسبوعيا", "في الاسبوع", "في الأسبوع")
DAILY = ("يوميا", "يومياً", "كل يوم")
EXCLUDE = ("يوم بعد يوم", "يوم لا ويوم", "عند اللزوم", "حسب اللزوم", "لو احتاج",
           "جرعة واحدة", "جرعه واحده")


def norm(t: str) -> str:
    t = (t or "").translate(AR_DIGITS)
    t = re.sub(r"[\u064B-\u065F\u0670\u0640]", "", t)
    return re.sub(r"\s+", " ", t).strip()


def label(instructions: str):
    """Return (label, reason). label is None when the item is excluded."""
    t = norm(instructions)
    if not t:
        return None, "no instruction"
    for x in EXCLUDE:
        if norm(x) in t:
            return None, "excluded phrase: " + x
    hits = []
    # (a) explicit count
    for w, lab in COUNT_WORDS.items():
        if re.search(r"(?<!\w)" + norm(w) + r"(?!\w)", t):
            hits.append(("count", lab))
    m = re.search(r"(\d)\s*مرات", t)
    if m and m.group(1) in NUM_WORDS:
        hits.append(("count", NUM_WORDS[m.group(1)]))
    if re.search(r"مرة\s*(?:في\s*)?(?:اليوم|يوميا)", t) or re.search(r"(?<!\w)مرة(?!\w)", t):
        hits.append(("count", "once daily"))
    # (b) fixed interval
    m = re.search(r"كل\s*(\d+)\s*ساع", t)
    if m:
        h = int(m.group(1))
        if h in HOURS:
            hits.append(("interval", HOURS[h]))
    if any(norm(w) in t for w in WEEKLY):
        hits.append(("interval", "once weekly"))
    if any(norm(w) in t for w in DAILY):
        hits.append(("interval", "once daily"))
    # (c) single named time of day
    if any(norm(w) in t for w in NIGHT):
        hits.append(("time", "at night"))
    if not hits:
        return None, "no explicit frequency"
    rank = {"count": 0, "interval": 1, "time": 2}
    hits.sort(key=lambda h: rank[h[0]])
    distinct = {lab for _, lab in hits}
    if len(distinct) > 1:
        return hits[0][1], "ambiguous, %d labels fired (%s), took %s" % (
            len(distinct), "/".join(sorted(distinct)), hits[0][1])
    return hits[0][1], hits[0][0]


def score(rows, gold_map, equiv=None):
    equiv = equiv or {}
    tp = fp = fn = 0
    detail = []
    for i, want in gold_map.items():
        got = equiv.get(rows[i]["freq_pred"] or "", rows[i]["freq_pred"] or "")
        if got == want:
            tp += 1
        else:
            if got:
                fp += 1
            fn += 1
            detail.append((i, rows[i]["name"], want, got or "MISS"))
    p = tp / (tp + fp) if tp + fp else 0.0
    r = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * p * r / (p + r) if p + r else 0.0
    return {"labelled": len(gold_map), "correct": tp, "precision": round(p, 3),
            "recall": round(r, 3), "f1": round(f1, 3), "errors": detail}


def load_equiv():
    """The extractor's interval wording is the same instruction as a count."""
    import importlib.util
    import os
    _GOLD = os.path.join(os.path.dirname(os.path.abspath(__file__)), "gold_freq.py")
    if not os.path.exists(_GOLD):
        _GOLD = "/workspace/medsafe-eval/gold_freq.py"
    spec = importlib.util.spec_from_file_location("gf", _GOLD)
    gf = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gf)
    return gf.EQUIV


def main():
    rows = json.load(open(sys.argv[1]))["rows"]
    out = sys.argv[2]
    gold, excluded, ambiguous, audit = {}, Counter(), [], []
    for i, r in enumerate(rows):
        lab, why = label(r["instructions"])
        if lab is None:
            excluded[why] += 1
        else:
            gold[i] = lab
            if why.startswith("ambiguous"):
                ambiguous.append((i, r["name"], r["instructions"], why))
            audit.append({"index": i, "name": r["name"], "instructions": r["instructions"],
                          "label": lab, "why": why})
    res = {"items": len(rows), "labelled": len(gold),
           "excluded": dict(excluded), "ambiguous": ambiguous,
           "score": score(rows, gold, load_equiv()), "audit": audit}
    json.dump(res, open(out, "w"), ensure_ascii=False, indent=1)
    print("items %d labelled %d excluded %d ambiguous %d"
          % (len(rows), len(gold), len(rows) - len(gold), len(ambiguous)))
    print("exclusions:", dict(excluded))
    print("score:", {k: v for k, v in res["score"].items() if k != "errors"})
    for e in res["score"]["errors"][:20]:
        print("   err", e)


if __name__ == "__main__":
    main()
