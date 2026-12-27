"""Agreement scoring for the two judging sheets.

Two jobs:

  1. inter-annotator agreement between the filled sheets - percent agreement,
     Cohen's kappa for exactly two coders, and Krippendorff's alpha (nominal)
     for two or more, computed from the coincidence matrix so a missing judgement
     does not silently become a category;
  2. agreement of each annotator with a reference label, when one is supplied -
     per-class counts, precision, recall and F1.

Nothing is pre-filled: until a sheet comes back with judgements in it, every
function here reports "no judgements" rather than a number.

usage
  python3 agreement.py --sheet sheets/frequency_blind.xlsx --column D --selftest
  python3 agreement.py --sheet A.xlsx --column D --other B.xlsx --other-column D
  python3 agreement.py --sheet A.xlsx --column D --reference gold.csv --key item_id --ref-column label
"""
from __future__ import annotations

import argparse
import csv
import sys
from collections import Counter, defaultdict

from openpyxl import load_workbook


def read_xlsx(path, column, key="item_id"):
    ws = load_workbook(path, data_only=True)[load_workbook(path).sheetnames[-1]]
    header = [c.value for c in ws[1]]
    ki, ci = header.index(key), header.index(column) if column in header else None
    if ci is None:
        raise SystemExit("column %r not in %s (have %s)" % (column, path, header))
    out = {}
    for row in ws.iter_rows(min_row=2, values_only=True):
        if not row or row[ki] is None:
            continue
        val = row[ci]
        out[str(row[ki]).strip()] = str(val).strip() if val not in (None, "") else None
    return out


def read_csv(path, key, column):
    out = {}
    with open(path, newline="", encoding="utf-8-sig") as fh:
        for r in csv.DictReader(fh):
            v = (r.get(column) or "").strip()
            out[r[key].strip()] = v or None
    return out


def pairs(a, b):
    """Items both coders judged."""
    keys = [k for k in a if k in b and a[k] is not None and b[k] is not None]
    return [(a[k], b[k]) for k in keys], keys


def percent_agreement(a, b):
    p, keys = pairs(a, b)
    if not p:
        return None, 0
    return sum(1 for x, y in p if x == y) / len(p), len(p)


def cohen_kappa(a, b):
    p, keys = pairs(a, b)
    if not p:
        return None
    n = len(p)
    po = sum(1 for x, y in p if x == y) / n
    ca, cb = Counter(x for x, _ in p), Counter(y for _, y in p)
    pe = sum(ca[c] * cb[c] for c in set(ca) | set(cb)) / (n * n)
    if pe == 1:
        return 1.0
    return (po - pe) / (1 - pe)


def krippendorff_alpha_nominal(coders):
    """Nominal alpha over a dict of {coder: {item: label}}; missing values skipped.

    Coincidence matrix as in Krippendorff: each unit with m_u judgements
    contributes n_uc * n_uk / (m_u - 1) to cell (c, k), with n_uc (n_uc - 1) on
    the diagonal. Observed disagreement is the off-diagonal mass over n, expected
    disagreement is 1 - sum_c n_c (n_c - 1) / (n (n - 1)).
    """
    units = defaultdict(dict)
    for coder, labels in coders.items():
        for item, lab in labels.items():
            if lab is not None:
                units[item][coder] = lab
    units = {u: v for u, v in units.items() if len(v) >= 2}
    if not units:
        return None, 0
    o = defaultdict(float)
    for vals in units.values():
        m = len(vals)
        cs = Counter(vals.values())
        for c1, n1 in cs.items():
            for c2, n2 in cs.items():
                if c1 == c2:
                    o[(c1, c2)] += n1 * (n1 - 1) / (m - 1)
                else:
                    o[(c1, c2)] += n1 * n2 / (m - 1)
    nc = Counter()
    for (c1, c2), v in o.items():
        if c1 == c2:
            nc[c1] += v          # a diagonal cell belongs to one category only
        else:
            nc[c1] += v
            nc[c2] += v
    n = sum(nc.values())
    if n < 2:
        return None, len(units)
    off = sum(v for (c1, c2), v in o.items() if c1 != c2)
    d_o = off / n
    d_e = 1 - sum(nc[c] * (nc[c] - 1) for c in nc) / (n * (n - 1))
    if d_e == 0:
        return 1.0, len(units)
    return 1 - d_o / d_e, len(units)


def against_reference(annot, ref):
    keys = [k for k in annot if k in ref and annot[k] is not None and ref[k] is not None]
    if not keys:
        return None
    correct = sum(1 for k in keys if annot[k] == ref[k])
    classes = sorted({ref[k] for k in keys} | {annot[k] for k in keys})
    per = {}
    for c in classes:
        tp = sum(1 for k in keys if annot[k] == c and ref[k] == c)
        fp = sum(1 for k in keys if annot[k] == c and ref[k] != c)
        fn = sum(1 for k in keys if annot[k] != c and ref[k] == c)
        prec = tp / (tp + fp) if tp + fp else 0.0
        rec = tp / (tp + fn) if tp + fn else 0.0
        per[c] = {"support": sum(1 for k in keys if ref[k] == c), "precision": round(prec, 3),
                  "recall": round(rec, 3),
                  "f1": round(2 * prec * rec / (prec + rec), 3) if prec + rec else 0.0}
    return {"n": len(keys), "correct": correct, "accuracy": round(correct / len(keys), 3),
            "per_class": per}


def selftest():
    """Prove the arithmetic on labels with a known answer."""
    a = {"1": "once daily", "2": "twice daily", "3": "at night", "4": "twice daily"}
    b = {"1": "once daily", "2": "twice daily", "3": "once daily", "4": "twice daily"}
    pa, n = percent_agreement(a, b)
    k = cohen_kappa(a, b)
    alpha, units = krippendorff_alpha_nominal({"A": a, "B": b})
    # 3 of 4 agree: po = 0.75; pe = (2/4)(2/4)+(1/4)(1/4)+(1/4)(1/4) = 0.375
    # kappa = (0.75-0.375)/(1-0.375) = 0.6
    print("selftest  percent agreement %.3f (n=%d)  expected 0.750" % (pa, n))
    print("selftest  cohen kappa      %.3f          expected 0.600" % k)
    print("selftest  krippendorff     %.3f (units=%d) expected 0.719" % (alpha, units))
    ok = abs(pa - 0.75) < 1e-9 and abs(k - 0.6) < 1e-9 and abs(alpha - 0.71875) < 1e-9
    print("selftest", "PASS" if ok else "FAIL")
    return 0 if ok else 1


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--sheet")
    ap.add_argument("--column")
    ap.add_argument("--key", default="item_id")
    ap.add_argument("--other")
    ap.add_argument("--other-column")
    ap.add_argument("--reference")
    ap.add_argument("--ref-column")
    ap.add_argument("--selftest", action="store_true")
    a = ap.parse_args()
    if a.selftest:
        return selftest()
    if not a.sheet:
        ap.error("--sheet is required unless --selftest")
    first = read_xlsx(a.sheet, a.column, a.key)
    judged = {k: v for k, v in first.items() if v is not None}
    if not judged:
        print("no judgements in %s column %s: %d rows, 0 filled. Nothing to score yet."
              % (a.sheet, a.column, len(first)))
        return 0
    print("judgements in sheet: %d of %d rows" % (len(judged), len(first)))
    print("label distribution:", dict(Counter(judged.values())))
    if a.other:
        second = read_xlsx(a.other, a.other_column or a.column, a.key)
        pa, n = percent_agreement(judged, second)
        k = cohen_kappa(judged, second)
        alpha, units = krippendorff_alpha_nominal({"first": judged, "second": second})
        print("two-coder agreement on %d shared items: percent %.3f, kappa %s, alpha %s"
              % (n, pa, "n/a" if k is None else "%.3f" % k,
                 "n/a" if alpha is None else "%.3f" % alpha))
    if a.reference:
        ref = read_csv(a.reference, a.key, a.ref_column or "label")
        print("against reference:", against_reference(judged, ref))
    return 0


if __name__ == "__main__":
    sys.exit(main())
