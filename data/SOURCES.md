# Where the data comes from

| File | Source | Status |
| --- | --- | --- |
| `brands.csv` | [Egyptian Drug Database](https://github.com/karem505/egyptian-drug-database) — CC0-1.0, 25,070 registered Egyptian products, updated June 2026 | Real open dataset, filtered (see below) |
| `drugs.csv` | Written for this project | Sample |
| `interactions.psv` | Written for this project from standard published pharmacology | Sample, not a licensed reference |
| `duplicate_rules.psv` | Written for this project | Sample |
| `allergy_rules.psv` | Written for this project | Sample |
| `renal_rules.psv` | Written for this project | Sample |
| `dose_rules.psv` | Written for this project | Sample |
| `condition_rules.psv` | Written for this project | Sample |
| `interactions_ar.psv`, `duplicate_ar.psv`, `alternatives.psv` | Written for this project (Arabic chat layer) | Sample |
| `brands_curated_residual.csv` | The project's earlier hand-written brand list, kept only where the open catalogue has no product under the same trade name | Legacy, 26 rows |

## How `brands.csv` is built

```bash
git clone --depth 1 https://github.com/karem505/egyptian-drug-database /tmp/edd
python tools/build_brands.py --source /tmp/edd/data/egyptian-drugs.csv
```

The builder:

1. reads each product's `scientific_name`, splits it on `+`, `/` and `;`, and tries the
   composition as written, with salts and dosage forms stripped, and with the
   parenthesised synonym (`PARACETAMOL(ACETAMINOPHEN)`);
2. keeps only products that resolve to **exactly one** substance in `data/drugs.csv`, or to one
   of the named combinations that exist there as a single entry (amoxicillin/clavulanate,
   co-trimoxazole, ethinylestradiol/levonorgestrel);
3. cleans the trade name (drops strength, pack size and dosage form), keeps the Arabic trade
   name as an alias, and writes one row per brand, substance and strength;
4. reuses the old curated `brand_id` where the same trade name and substance exist, so the demo
   data and the tests keep their identifiers;
5. writes the brands the catalogue could not cover to `brands_curated_residual.csv` and keeps
   them in the dictionary, labelled `curated`.

Result: 1,988 of 25,070 products resolve to one of this platform's 62 substances, giving 1,863
brand rows (1,837 from the open catalogue, 26 curated residuals), every one with an Arabic alias,
a median of 19 brands per substance and 155 for the widest (diclofenac).

Combination products (9,571 products, 38%) and products whose ingredient is outside this
platform's 62-substance catalogue are counted and reported by the builder, never guessed at.

## What is still a sample

The interaction, duplicate, allergy, renal, dose and drug-disease rules are hand-written for this
project. They follow standard published pharmacology, but they are not a licensed interaction
database and they must not be used for patient care. The brand layer is real; the clinical
knowledge on top of it is not.
