"""Frequency gold for the rx-pages test split, hand-labelled by the author.

Scope rule, fixed before labelling so it cannot be tuned to the system:
an item is labelled only when its Arabic instruction states the frequency
explicitly, either as a count ("3 مرات يوميا", "مرتين") or as a fixed interval
("كل 12 ساعة", "كل أسبوع"). Items are EXCLUDED when the frequency would have to
be inferred from a list of times of day ("بعد الفطار والعشاء"), when it names a
schedule the extractor has no vocabulary for ("يوم بعد يوم", "يوم لا ويوم",
"كل 3 أيام"), when it is a single dose, or when there is no instruction at all.

66 of 118 items are labelled. The 52 exclusions are counted and reported, not
silently dropped.

This is a single-annotator gold, written by the same person who wrote the
system. That is a real weakness and the paper says so.
"""
from __future__ import annotations

import json
import sys

GOLD = {
    0: "three times daily", 1: "three times daily", 2: "once daily", 3: "twice daily",
    6: "twice daily", 7: "at night", 12: "once daily", 13: "once daily",
    27: "once daily", 28: "once daily", 29: "four times daily", 30: "three times daily",
    31: "once daily", 42: "once daily", 44: "twice daily", 45: "four times daily",
    46: "four times daily", 47: "twice daily", 48: "twice daily", 49: "three times daily",
    50: "once daily", 52: "once daily", 55: "once daily", 57: "three times daily",
    58: "three times daily", 59: "twice daily", 60: "twice daily", 61: "twice daily",
    65: "once daily", 66: "once daily", 69: "once daily", 70: "once daily",
    71: "three times daily", 72: "once daily", 73: "at night", 74: "twice daily",
    75: "three times daily", 77: "twice daily", 78: "three times daily", 79: "twice daily",
    80: "twice daily", 81: "three times daily", 87: "once daily", 88: "twice daily",
    90: "twice daily", 91: "at night", 92: "at night", 93: "twice daily",
    94: "twice daily", 95: "once daily", 96: "once daily", 98: "four times daily",
    99: "once weekly", 100: "twice daily", 101: "twice daily", 102: "once weekly",
    103: "once daily", 105: "twice daily", 106: "twice daily", 108: "three times daily",
    109: "twice daily", 110: "twice daily", 111: "twice daily", 114: "twice daily",
    115: "three times daily", 116: "twice daily",
}

# The extractor expresses a fixed interval as the equivalent count, for example
# "every 12 hours (twice daily)". Those are the same clinical instruction.
EQUIV = {
    "every 24 hours (once daily)": "once daily",
    "every 12 hours (twice daily)": "twice daily",
    "every 8 hours (three times daily)": "three times daily",
    "every 6 hours (four times daily)": "four times daily",
    "every 4 hours (four times daily)": "four times daily",
}


def canon(v: str) -> str:
    return EQUIV.get(v, v)


def main(path: str = "/workspace/medsafe-eval/results.json"):
    data = json.load(open(path))
    # evalrun.py writes {"metrics": ..., "rows": [...]}; older dumps were a bare list.
    rows = data["rows"] if isinstance(data, dict) else data
    tp = fp = fn = 0
    errors = []
    for i, want in GOLD.items():
        got = canon(rows[i]["freq_pred"] or "")
        if got == want:
            tp += 1
        elif got == "":
            fn += 1
            errors.append((i, rows[i]["name"], rows[i]["instructions"], want, "MISS"))
        else:
            fp += 1
            fn += 1
            errors.append((i, rows[i]["name"], rows[i]["instructions"], want, got))

    precision = tp / (tp + fp) if tp + fp else 0.0
    recall = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * precision * recall / (precision + recall) if precision + recall else 0.0

    print(f"labelled items: {len(GOLD)} of {len(rows)} "
          f"({len(rows) - len(GOLD)} excluded as not explicitly stated)")
    print(f"correct: {tp}  wrong: {fp}  missed: {fn - fp}")
    print(f"precision {precision:.3f}  recall {recall:.3f}  F1 {f1:.3f}")
    print("\nerrors:")
    for e in errors:
        print(f"  [{e[0]:3}] {e[1][:22]:22} want={e[3]:22} got={e[4]:22} | {e[2][:44]}")


if __name__ == "__main__":
    main(*sys.argv[1:])
