#!/usr/bin/env python3
"""What it would cost to grow the substance list.

Reads the open Egyptian catalogue and reports how many substances it actually
contains, how much of the catalogue a substance list of a given size would
reach, and what that implies for the rule base. Nothing here changes the app;
it answers "how big does this have to get before it is useful in a real
pharmacy?" with numbers from the data.

Usage:
    python tools/analyse_catalogue.py --source /tmp/edd/data/egyptian-drugs.csv
"""

from __future__ import annotations

import argparse
import csv
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from tools.build_brands import (SYNONYMS, clean_brand_name, ingredient_parts,  # noqa: E402
                                load_catalogue)

# things that are in the catalogue but are not substances you check interactions for
NOT_A_DRUG = ("vitamin", "sunprotection", "milkformula", "sodiumchloride", "dextrose",
              "water", "glycerin", "alcohol", "panthenol", "menthol", "camphor", "paraffin",
              "petrolatum", "zincoxide", "sunscreen", "moistur", "soap", "shampoo")

STEPS = (62, 100, 200, 300, 500, 1000, 2000)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", required=True)
    args = ap.parse_args()

    products = load_catalogue(Path(args.source))
    single = 0
    ingredients: Counter = Counter()
    brands_by_ingredient: dict[str, set[str]] = {}
    no_ingredient = 0
    combinations = 0

    for row in products:
        sci = (row.get("scientific_name") or "").strip()
        if not sci:
            no_ingredient += 1
            continue
        parts = ingredient_parts(sci)
        if len(parts) > 1:
            combinations += 1
            continue
        if not parts:
            no_ingredient += 1
            continue
        single += 1
        key = parts[0][-1] if parts[0] else ""
        key = SYNONYMS.get(key, key)
        if not key or any(bad in key for bad in NOT_A_DRUG):
            continue
        ingredients[key] += 1
        name = clean_brand_name(row.get("commercial_name_en") or "")
        if name:
            brands_by_ingredient.setdefault(key, set()).add(name.lower())

    total = len(products)
    ranked = ingredients.most_common()
    print(f"products in catalogue        {total}")
    print(f"  no ingredient recorded     {no_ingredient} ({100*no_ingredient/total:.1f}%)")
    print(f"  combination products       {combinations} ({100*combinations/total:.1f}%)")
    print(f"  single-ingredient products {single} ({100*single/total:.1f}%)")
    print(f"distinct single ingredients  {len(ranked)}")
    print()
    ours = 0
    for d in csv.DictReader((Path(__file__).resolve().parent.parent / "data" / "drugs.csv").open(encoding="utf-8-sig")):
        key = d["generic_name"].lower().replace(" ", "").replace("/", "").replace("-", "")
        ours += ingredients.get(key, 0)
    print(f"the current 62 substances cover {ours} single-ingredient products "
          f"({100*ours/total:.1f}% of the catalogue, {100*ours/single:.1f}% of single-ingredient products)")
    print("they were chosen to demonstrate the checks, not by prescribing frequency\n")
    print("if the list were grown to the N most common ingredients:")
    print(f"{'substances':>11} {'products covered':>17} {'share of all':>13} {'share of single':>16} {'brand names':>12}")
    cumulative = 0
    brands = 0
    idx = 0
    for n in STEPS:
        while idx < n and idx < len(ranked):
            cumulative += ranked[idx][1]
            brands += len(brands_by_ingredient.get(ranked[idx][0], ()))
            idx += 1
        share_all = 100 * cumulative / total
        share_single = 100 * cumulative / single if single else 0
        print(f"{n:>11} {cumulative:>17} {share_all:>12.1f}% {share_single:>15.1f}% {brands:>12}")

    print()
    print("top ingredients not in the current 62-substance list:")
    current = set()
    drugs = Path(__file__).resolve().parent.parent / "data" / "drugs.csv"
    with drugs.open(encoding="utf-8-sig") as fh:
        for row in csv.DictReader(fh):
            current.add(row["generic_name"].lower().replace(" ", "").replace("/", ""))
    shown = 0
    for name, count in ranked:
        if name in current or name.replace("_", "") in current:
            continue
        print(f"   {count:5} products  {name}")
        shown += 1
        if shown == 20:
            break
    print()
    print("rule-base arithmetic (6 rules per substance is a conservative planning figure for a")
    print("formulary this size; the current sample carries 55 rules for 62 substances):")
    for n in (100, 300, 500, 1000):
        pairs = n * (n - 1) // 2
        print(f"   {n:>5} substances -> {pairs:>9,} pairs -> about {n*6:>6,} rules to write and verify")
    return 0


if __name__ == "__main__":
    sys.exit(main())
