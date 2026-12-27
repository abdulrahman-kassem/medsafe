"""Classify every unresolved medication item against the source catalogue.

The question the reviewer asks is whether "coverage is the bottleneck" survives a
look at the individual failures. Each unresolved item is matched to the Egyptian
Drug Database (the source the brand layer was generated from) and put in one of
four buckets:

  combination     the catalogue products carrying that name are multi-ingredient
                  (scientific_name contains "+"), which the one-brand-to-one-
                  substance schema cannot represent
  outside62       the catalogue product is single-ingredient and the ingredient
                  is not one of the 62 substances the rule base covers
  matching        the catalogue product is single-ingredient and the ingredient
                  IS one of the 62, so the brand layer had the answer and the
                  matcher missed it; also a spelling variant of a brand that is
                  in the layer (difflib ratio >= 0.85)
  other           no catalogue product carries the name at all

Matching is on the commercial name with strength, form and pack text stripped,
then a prefix comparison on the name tokens. The full per-item table is written
next to the counts so every decision can be inspected.
"""
from __future__ import annotations

import csv
import difflib
import os
import json
import re
import sys
from collections import Counter, defaultdict

def _first(*paths):
    for q in paths:
        if os.path.exists(q):
            return q
    return paths[-1]


ROOT = os.environ.get("REV_BASE") or os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# The Egyptian Drug Database is public (CC0-1.0) and not redistributed here.
EDD = os.environ.get("EDD_CSV") or _first(
    os.path.join(ROOT, "edd.csv"), "/workspace/medsafe-paper/revision/edd.csv")
BRANDS = _first(os.path.join(ROOT, "data", "brands.csv"),
                os.path.join(ROOT, "frozen", "build", "data", "brands.csv"))
DRUGS = _first(os.path.join(ROOT, "data", "drugs.csv"),
               os.path.join(ROOT, "frozen", "build", "data", "drugs.csv"))

STOP = {"tab", "tabs", "cap", "caps", "f", "c", "susp", "syr", "syrup", "amp", "vial",
        "supp", "cream", "oint", "gel", "sol", "sol.", "drops", "ml", "mg", "gm", "g",
        "mcg", "iu", "sachet", "sach", "bot", "bottle", "pcs", "vials", "x", "no"}


def toks(s):
    s = (s or "").lower().replace("\u2019", "'")
    s = re.sub(r"[^a-z0-9\u0600-\u06ff ]+", " ", s)
    return [t for t in s.split() if t and t not in STOP]


def main():
    rows = json.load(open(sys.argv[1]))["rows"]
    out_prefix = sys.argv[2]

    drugs = list(csv.DictReader(open(DRUGS, encoding="utf-8")))
    covered = {d["drug_id"] for d in drugs}
    brands = list(csv.DictReader(open(BRANDS, encoding="utf-8")))
    brand_names = {b["brand_name_en"].lower(): b for b in brands}

    edd = list(csv.DictReader(open(EDD, encoding="utf-8-sig")))
    index = defaultdict(list)
    for p in edd:
        t = toks(p["commercial_name_en"])
        if t:
            index[t[0]].append((t, p["scientific_name"] or ""))

    first_tokens = list(index)
    table, counts = [], Counter()
    for i, r in enumerate(rows):
        if r["drug_id"]:
            continue
        name = r["name"]
        t = toks(name)
        cands = []
        if t:
            for tk, sci in index.get(t[0], []):
                # every token of the written name must appear in the first few
                # tokens of the catalogue name: "Nitromak SR" -> "NITROMAK 2.6 SR"
                if set(t) <= set(tk[:5]):
                    cands.append((tk, sci))
        combo = [c for c in cands if "+" in c[1]]
        single = [c for c in cands if "+" not in c[1]]
        cat, why = "other", ""
        if cands and len(combo) >= len(single):
            cat = "combination"
            sci = sorted({c[1] for c in combo})[:3]
            why = " | ".join(sci)
        elif single:
            ingredients = {re.sub(r"\(.*?\)", "", s).strip().lower() for _, s in single}
            if ingredients & covered:
                cat = "matching_brand_missing"
                why = "substance covered but this brand is not in the layer: " + ", ".join(sorted(ingredients & covered))
            else:
                cat = "outside62"
                why = "ingredient: " + ", ".join(sorted(ingredients)[:3])
        if cat == "other":
            # a spelling variant of a brand that is in the layer is a matcher failure
            best = difflib.get_close_matches(name.lower(), list(brand_names), n=1, cutoff=0.85)
            if best:
                cat, why = "matching_spelling", "spelling variant of layer brand: " + best[0]
            else:
                # a spelling variant of a catalogue product: classify by what that
                # product actually contains, since the written name is the same drug
                near = difflib.get_close_matches(name.lower(), first_tokens, n=1, cutoff=0.8)
                if near:
                    sci = sorted({s2 for _, s2 in index[near[0]]})
                    if any("+" in x for x in sci):
                        cat, why = "combination", "spelling variant of %s (%s)" % (near[0], sci[0][:40])
                    else:
                        ing = {re.sub(r"\(.*?\)", "", x).strip().lower() for x in sci}
                        if ing & covered:
                            cat = "matching_spelling"
                            why = "spelling variant of %s, substance covered: %s" % (near[0], ", ".join(sorted(ing & covered)))
                        else:
                            cat = "outside62"
                            why = "spelling variant of %s, substance: %s" % (near[0], ", ".join(sorted(ing)[:2]))
                else:
                    cat, why = "other", "no catalogue product with this name"
        counts[cat] += 1
        table.append({"index": i, "name": name, "instructions": r["instructions"],
                      "category": cat, "evidence": why})

    with open(out_prefix + ".csv", "w", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=["index", "name", "instructions", "category", "evidence"])
        w.writeheader()
        w.writerows(table)
    json.dump({"counts": dict(counts), "total_unresolved": len(table),
               "rows": table}, open(out_prefix + ".json", "w"), ensure_ascii=False, indent=1)
    print("unresolved:", len(table), dict(counts))
    for cat in ("combination", "outside62", "matching_brand_missing", "matching_spelling", "other"):
        ex = [t["name"] for t in table if t["category"] == cat][:8]
        print(" ", cat, counts[cat], ex)


if __name__ == "__main__":
    main()
