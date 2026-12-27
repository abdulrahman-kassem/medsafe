#!/usr/bin/env python3
"""Build the platform's brand dictionary from an open Egyptian drug catalogue.

Source: https://github.com/karem505/egyptian-drug-database (CC0-1.0), 25,070
registered Egyptian products with English and Arabic trade names, the scientific
composition, manufacturer, route and price.

The platform's brand row is one brand -> one substance, so only products whose
composition resolves to exactly one of the substances in ``data/drugs.csv`` (or
to one of the named combinations that exist there as a single entry, such as
amoxicillin/clavulanate) are kept. Combination products are counted and
reported, never guessed at.

Usage:
    python tools/build_brands.py --source /path/to/egyptian-drugs.csv
    python tools/build_brands.py --source ... --report     # numbers only

The loader still validates every row (brand -> known drug_id) at start-up.
"""

from __future__ import annotations

import argparse
import csv
import json
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "data"

SALT_WORDS = {
    "sodium", "potassium", "hydrochloride", "hcl", "dihydrate", "monohydrate", "anhydrous",
    "sulfate", "sulphate", "tartrate", "maleate", "citrate", "mesylate", "besylate", "fumarate",
    "succinate", "phosphate", "acetate", "calcium", "magnesium", "zinc", "chloride", "hydrate",
    "base", "free", "xr", "sr", "er", "mr", "cr", "forte", "plus", "compound", "tablet",
    "tablets", "tabs", "tab", "caps", "capsule", "capsules", "syrup", "susp", "suspension",
    "inj", "injection", "amp", "ampoule", "vial", "cream", "oint", "ointment", "gel", "drops",
    "spray", "supp", "suppository", "eff", "film", "coated", "retard", "modified", "release",
    "prolonged", "sustained", "oral", "solution", "sachet", "granules", "powder", "lotion",
    "shampoo", "emulgel", "emulsion", "gel", "foam", "patch", "inhaler", "nebules", "respimat",
    "turbuhaler", "diskus", "fctabs", "fctab", "fc", "hfa", "sp", "prefilled", "pen", "cartridge",
    "trometamol", "tromethamine", "mg", "gm", "g", "ml", "mcg", "ug", "iu", "percent",
}

# ingredient spelling -> drug_id in data/drugs.csv
SYNONYMS = {
    "acetaminophen": "paracetamol",
    "paracetamol": "paracetamol",
    "acetylsalicylicacid": "aspirin",
    "aspirin": "aspirin",
    "frusemide": "furosemide",
    "furosemide": "furosemide",
    "lithiumcarbonate": "lithium",
    "lithium": "lithium",
    "levothyroxinesodium": "levothyroxine",
    "thyroxine": "levothyroxine",
    "levothyroxine": "levothyroxine",
    "insulinglargine": "insulin_glargine",
    "insulin": "insulin_glargine",
    "isosorbidedinitrate": "isosorbide_dinitrate",
    "isosorbidedinitrate": "isosorbide_dinitrate",
    "cotrimoxazole": "cotrimoxazole",
    "sulfamethoxazole": "cotrimoxazole",
    "trimethoprim": "cotrimoxazole",
    "ethinylestradiol": "ethinylestradiol_levonorgestrel",
    "levonorgestrel": "ethinylestradiol_levonorgestrel",
    "amoxicillin": "amoxicillin",
    "clavulanicacid": "amoxicillin_clavulanate",
    "clavulanate": "amoxicillin_clavulanate",
    "amoxicillinclavulanate": "amoxicillin_clavulanate",
    "amoxicillinclavulanicacid": "amoxicillin_clavulanate",
    "cefalexin": "cephalexin",
    "cefalexine": "cephalexin",
    "calciumcarbonate": "calcium_carbonate",
    "ferroussulfate": "ferrous_sulfate",
    "ferroussulphate": "ferrous_sulfate",
    "ferrousgluconate": "ferrous_sulfate",
    "digoxine": "digoxin",
    "sulphamethoxazole": "cotrimoxazole",
    "sulfamethoxazol": "cotrimoxazole",
    "sulpha": "cotrimoxazole",
    "cotrimoxazol": "cotrimoxazole",
    "trimethoprime": "cotrimoxazole",
}

# compositions that are one substance in this platform's model
COMBINATIONS = {
    frozenset({"amoxicillin", "amoxicillin_clavulanate"}): "amoxicillin_clavulanate",
    frozenset({"amoxicillin", "clavulanicacid"}): "amoxicillin_clavulanate",
    frozenset({"cotrimoxazole"}): "cotrimoxazole",
    frozenset({"ethinylestradiol_levonorgestrel"}): "ethinylestradiol_levonorgestrel",
}

FORM_BY_ROUTE = {
    "oral.solid": "tablet", "eff": "tablet", "oral.liquid": "syrup", "injection": "ampoule",
    "topical": "cream", "eye": "drops", "ear": "drops", "spray": "inhaler", "inhalation": "inhaler",
    "supp": "suppository", "rectal": "suppository",
}

STRENGTH_RE = re.compile(r"\b\d+(?:[.,]\d+)?\s*(?:mg|gm|g|mcg|ug|iu|ml|%|mg/ml|iu/ml)\b", re.I)
PACK_RE = re.compile(r"\b\d+\s*(?:f\.?c\.?\s*)?(?:tabs?|caps?|sachets?|amp|vials?|ml|gm|g)\b\.?", re.I)


GENERIC_LOOKUP: dict[str, str] = {}


def norm(text: str) -> str:
    text = unicodedata.normalize("NFKC", text or "").lower()
    return re.sub(r"[^a-z0-9]+", " ", text).strip()


def ingredient_parts(scientific_name: str) -> list[set[str]]:
    """Split a composition into its parts.

    Each part yields several candidate spellings, tried in order: the words as
    written (so "CALCIUM CARBONATE" survives), the same words with salt and
    dosage forms stripped ("WARFARIN SODIUM" -> "warfarin"), and whatever was in
    parentheses, which is how the catalogue records synonyms
    ("PARACETAMOL(ACETAMINOPHEN)").
    """
    parts: list[set[str]] = []
    for chunk in re.split(r"[+,/;]", scientific_name or ""):
        chunk = chunk.strip()
        if not chunk:
            continue
        variants = re.findall(r"\(([^)]*)\)", chunk)
        base = re.sub(r"\([^)]*\)", " ", chunk)
        words = [w for w in re.split(r"[^A-Za-z0-9]+", base) if w]
        words = [w for w in words if not re.fullmatch(r"\d+", w)]
        if not words:
            continue
        full = re.sub(r"[^a-z]", "", " ".join(words).lower())
        stripped = re.sub(r"[^a-z]", "",
                          " ".join(w for w in words if w.lower() not in SALT_WORDS).lower())
        names = [n for n in (full, stripped) if n]
        for v in variants:
            v = re.sub(r"[^a-z]", "", v.lower())
            if v:
                names.append(v)
        if names:
            parts.append(names)
    return parts


def resolve(scientific_name: str, drug_ids: set[str]) -> tuple[str | None, str]:
    """Return (drug_id, reason) for a composition. reason explains a miss."""
    if not (scientific_name or "").strip():
        return None, "no ingredient recorded"
    parts = ingredient_parts(scientific_name)
    if not parts:
        return None, "ingredient not parseable"
    resolved: list[str] = []
    for variants in parts:
        hit = None
        for name in variants:
            if name in SYNONYMS:
                hit = SYNONYMS[name]
                break
            if name in drug_ids:
                hit = name
                break
            if name in GENERIC_LOOKUP:
                hit = GENERIC_LOOKUP[name]
                break
        if hit is None:
            return None, f"ingredient outside the catalogue: {variants[0]}"
        resolved.append(hit)
    unique = sorted(set(resolved))
    if len(unique) == 1:
        return unique[0], "single substance"
    combo = COMBINATIONS.get(frozenset(unique))
    if combo:
        return combo, "named combination"
    return None, "combination product: " + "+".join(unique)


def clean_brand_name(name: str) -> str:
    name = unicodedata.normalize("NFKC", name or "").upper()
    name = re.sub(r"\([^)]*\)", " ", name)
    name = STRENGTH_RE.sub(" ", name)
    name = PACK_RE.sub(" ", name)
    name = re.sub(r"\b(?:f\.?c\.?\s*tabs?|tabs?|caps?|syrup|susp|amp|vials?|cream|gel|drops)\b\.?", " ", name, flags=re.I)
    name = re.sub(r"[^A-Z0-9\u0600-\u06FF ]+", " ", name)
    name = re.sub(r"\s+", " ", name).strip(" -")
    return name.title() if name.isupper() else name


def slug(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", (text or "").lower()).strip("-")
    return s or "brand"


def coverage(drug_ids: set[str], classes_by_drug: dict[str, list[str]], rules: list[dict]) -> dict:
    class_covered = set()
    for d in drug_ids:
        class_covered.update(classes_by_drug.get(d, []))
    both = 0
    missing: list[str] = []
    for rule in rules:
        ok = True
        for key in (rule["key_a"], rule["key_b"]):
            if key.startswith("class:"):
                if key[6:] not in class_covered:
                    ok = False
            elif key not in drug_ids:
                ok = False
        if ok:
            both += 1
        else:
            missing.append(rule["rule_id"])
    return {"rules": len(rules), "both_sides": both,
            "share": round(100 * both / len(rules), 1) if rules else 0.0,
            "missing": missing}


def load_catalogue(path: Path) -> list[dict]:
    if path.suffix.lower() == ".json":
        raw = json.loads(path.read_text(encoding="utf-8"))
        return raw if isinstance(raw, list) else raw.get("drugs", [])
    with path.open(encoding="utf-8-sig") as fh:
        return list(csv.DictReader(fh))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", required=True, help="egyptian-drugs.csv or .json")
    ap.add_argument("--out", default=str(DATA / "brands.csv"))
    ap.add_argument("--report", action="store_true", help="print numbers, write nothing")
    args = ap.parse_args()

    source = Path(args.source)
    catalogue = load_catalogue(source)
    with (DATA / "drugs.csv").open(encoding="utf-8-sig") as fh:
        drugs = list(csv.DictReader(fh))
    drug_ids = {d["drug_id"] for d in drugs}
    classes_by_drug = {d["drug_id"]: [c for c in d["classes"].split("|") if c] for d in drugs}
    GENERIC_LOOKUP.clear()
    for d in drugs:
        GENERIC_LOOKUP[re.sub(r"[^a-z]", "", d["generic_name"].lower())] = d["drug_id"]

    with (DATA / "interactions.psv").open(encoding="utf-8-sig") as fh:
        rules = list(csv.DictReader(fh, delimiter="|"))

    legacy: list[dict] = []
    # the residual of the old hand-curated list: brands the open catalogue does not
    # cover under the same trade name, kept so the demo data and the rules still
    # recognise the names they were written against
    legacy_path = DATA / "brands_curated_residual.csv"
    if legacy_path.exists():
        with legacy_path.open(encoding="utf-8-sig") as fh:
            legacy = list(csv.DictReader(fh))

    before = coverage({r["drug_id"] for r in legacy}, classes_by_drug, rules)

    reasons: Counter = Counter()
    per_drug: dict[str, int] = Counter()
    brands: dict[tuple[str, str], dict] = {}
    mapped_products = 0

    for row in catalogue:
        name_en = (row.get("commercial_name_en") or "").strip()
        name_ar = (row.get("commercial_name_ar") or "").strip()
        sci = (row.get("scientific_name") or "").strip()
        drug_id, reason = resolve(sci, drug_ids)
        reasons[reason if drug_id is None else "mapped"] += 1
        if not drug_id:
            continue
        mapped_products += 1
        clean = clean_brand_name(name_en)
        if not clean:
            reasons["no usable brand name"] += 1
            continue
        strength = (STRENGTH_RE.search(name_en) or [""])[0] if STRENGTH_RE.search(name_en) else ""
        key = (clean.lower(), drug_id, strength.lower())
        entry = brands.get(key)
        if entry is None:
            entry = {
                "brand_id": slug(clean) + ("-" + slug(strength) if strength else ""),
                "brand_name_en": clean,
                "brand_name_ar": name_ar,
                "drug_id": drug_id,
                "form": FORM_BY_ROUTE.get((row.get("route") or "").lower(), ""),
                "strength": strength,
                "manufacturer": (row.get("manufacturer") or "").split(">")[0].strip().title(),
                "search_terms": set(),
                "source": "egyptian-drug-database (CC0-1.0)",
            }
            brands[key] = entry
        else:
            if name_ar and name_ar != entry["brand_name_ar"]:
                entry["search_terms"].add(name_ar)
        if name_ar and name_ar != entry["brand_name_ar"]:
            entry["search_terms"].add(name_ar)
        # the full trade name is a useful alias when a prescription writes it out
        entry["search_terms"].add(name_en.title() if name_en.isupper() else name_en)
        per_drug[drug_id] += 1

    # keep the ids the demo data and the tests use, and keep any curated brand the
    # open catalogue does not cover, so nothing that worked before disappears
    by_drug_name = defaultdict(list)
    for entry in brands.values():
        by_drug_name[(entry["drug_id"], entry["brand_name_en"].lower())].append(entry)
    matched_legacy = 0
    kept_legacy = []
    claimed: set[int] = set()
    for row in legacy:
        target = None
        cands = by_drug_name.get((row["drug_id"], row["brand_name_en"].lower()), [])
        legacy_strength = (row.get("strength") or "").strip().lower()
        for cand in cands:
            if id(cand) in claimed:
                continue
            if legacy_strength and cand["strength"].strip().lower() == legacy_strength:
                target = cand
                break
        if target is None:
            for cand in cands:
                if id(cand) not in claimed:
                    target = cand
                    break
        if target is None:
            kept_legacy.append(row)
            continue
        claimed.add(id(target))
        matched_legacy += 1
        target["brand_id"] = row["brand_id"]
        if row.get("brand_name_ar"):
            target["brand_name_ar"] = row["brand_name_ar"]
        for term in (row.get("search_terms") or "").split("|"):
            if term:
                target["search_terms"].add(term)

    for row in kept_legacy:
        brands[("curated:" + row["brand_id"], row["drug_id"])] = {
            "brand_id": row["brand_id"],
            "brand_name_en": row["brand_name_en"],
            "brand_name_ar": row.get("brand_name_ar", ""),
            "drug_id": row["drug_id"],
            "form": row.get("form", ""),
            "strength": row.get("strength", ""),
            "manufacturer": row.get("manufacturer", ""),
            "search_terms": {t for t in (row.get("search_terms") or "").split("|") if t},
            "source": "curated (no open-catalogue product)",
        }

    rows = sorted(brands.values(), key=lambda e: (e["drug_id"], e["brand_name_en"]))
    seen_ids: dict[str, int] = {}
    for e in rows:
        base = e["brand_id"]
        if base in seen_ids:
            seen_ids[base] += 1
            e["brand_id"] = f"{base}-{seen_ids[base]}"
        else:
            seen_ids[base] = 1
    if not args.report:
        with Path(args.out).open("w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh)
            w.writerow(["brand_id", "brand_name_en", "brand_name_ar", "drug_id", "form",
                        "strength", "manufacturer", "search_terms", "source"])
            for e in rows:
                w.writerow([e["brand_id"], e["brand_name_en"], e["brand_name_ar"], e["drug_id"],
                            e["form"], e["strength"], e["manufacturer"],
                            "|".join(sorted(e["search_terms"]))[:400], e["source"]])
        if kept_legacy:
            with legacy_path.open("w", newline="", encoding="utf-8") as fh:
                cols = list(legacy[0].keys())
                w = csv.DictWriter(fh, fieldnames=cols)
                w.writeheader()
                w.writerows(kept_legacy)

    open_only = coverage({e["drug_id"] for e in rows if not e["source"].startswith("curated")},
                         classes_by_drug, rules)
    after = coverage({e["drug_id"] for e in rows}, classes_by_drug, rules)

    print(f"products in catalogue           {len(catalogue)}")
    print(f"products mapped to a substance  {mapped_products} "
          f"({100 * mapped_products / len(catalogue):.1f}%)")
    print(f"brands written                  {len(rows)} distinct brand/substance pairs")
    print(f"substances with a brand         {len({e['drug_id'] for e in rows})} of {len(drug_ids)}")
    print(f"legacy curated rows matched     {matched_legacy}")
    print(f"legacy curated rows kept as is  {len(kept_legacy)}")
    print("unmapped reasons:")
    for reason, count in reasons.most_common(8):
        if reason != "mapped":
            print(f"   {count:6}  {reason}")
    open_drugs = {e["drug_id"] for e in rows if not e["source"].startswith("curated")}
    gaps = sorted(drug_ids - open_drugs)
    arabic = sum(1 for e in rows if e["brand_name_ar"])
    print(f"\nbrands with an Arabic alias     {arabic}/{len(rows)} "
          f"({100 * arabic / len(rows):.1f}%)")
    print(f"substances with no open brand   {', '.join(gaps) if gaps else 'none'}")
    print(f"\ninteraction rules with a brand on both sides:")
    print(f"   before (curated list only)   {before['both_sides']}/{before['rules']}  ({before['share']}%)")
    print(f"   open catalogue only          {open_only['both_sides']}/{open_only['rules']}  ({open_only['share']}%)")
    print(f"   merged (open + residual)     {after['both_sides']}/{after['rules']}  ({after['share']}%)")
    if open_only["missing"]:
        print(f"   open catalogue misses: {', '.join(open_only['missing'])}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
