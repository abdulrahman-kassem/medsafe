# Data attribution and licences

This repository contains two different kinds of material, under two different sets of terms.

## 1. The code

The Python application (`medsafe/`), the harness (`evaluation/`), the tests (`tests/`) and the rule
files in `data/` were written by the author and are released under the **MIT licence** (see
`LICENSE`): use, modify and redistribute them freely, keeping the copyright notice.

The MIT licence does **not** extend to the rx-pages-derived files in section 2 below. Those are
CC BY-NC-SA 4.0: non-commercial, share-alike, attribution kept. One repository, two sets of terms.

## 2. Text derived from rx-pages

The evaluation in the manuscript runs on the **rx-pages** dataset of photographed handwritten
Egyptian prescriptions with pharmacist annotations:

- Dataset: <https://huggingface.co/datasets/CreativeGeek/rx-pages>
- Licence: **Creative Commons Attribution-NonCommercial-ShareAlike 4.0 International
  (CC BY-NC-SA 4.0)** — <https://creativecommons.org/licenses/by-nc-sa/4.0/>

The dataset itself is **not** redistributed here. What this repository does contain is annotation
text taken from it — the Arabic instruction strings, the brand names, the gold strength and dosage
form fields, and the document identifiers that select the pages evaluated. Those files are listed
below and are distributed **under CC BY-NC-SA 4.0**, the same licence as the source, with attribution
to the rx-pages authors. If you reuse them, keep the attribution and the licence, and do not use them
commercially.

| File | What it carries |
|---|---|
| `evaluation/test_frozen.json` | 118 items of the development test split: instruction text, brand names, gold fields |
| `evaluation/fresh100.json` | 336 items from the held-out draw, same fields |
| `evaluation/fresh32.json` | the first 32 documents of that draw |
| `evaluation/fresh100_ids.txt`, `evaluation/fresh32_ids.txt` | document ids used for the draw |
| `evaluation/fresh_selection.json` | the draw itself: ids, hashes, selection rule |
| `evaluation/r3/test.json`, `evaluation/r3/fresh100.json` | re-runs of the same two splits |
| `evaluation/r3/item3_test.json`, `evaluation/r3/item3_fresh100.json` | per-item classification of the unresolved items |
| `evaluation/r3/freq_test.json`, `evaluation/r3/freq_fresh.json` | per-item frequency labelling audit, includes instruction text |
| `evaluation/freq_rule_test.json`, `evaluation/freq_rule_fresh100.json` | earlier dumps of the same audit |
| `evaluation/item3_test.csv`, `evaluation/item3_fresh100.csv`, `evaluation/r3/item3_*.csv` | the same classification as CSV |
| `evaluation/gold_freq.py`, `evaluation/frequency_gold_test_split.py` | the author's 66 hand labels, with short quoted Arabic examples in the docstrings |

Nothing else in the tree comes from the dataset. The Egyptian brand catalogue in `data/` comes from
the Egyptian Drug Database (CC0-1.0), credited in `data/SOURCES.md`.

## 3. The demo patients in the application

`medsafe/seed.py` creates eight **synthetic** patients so the application opens with something to
click. The names, dates of birth, weights and phone numbers are invented for that purpose. No real
patient data is in this repository, and the system is not for patient care.
