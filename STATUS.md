# Status note

**Built:** a running local app (`python -m medsafe`), FastAPI + Jinja2 + SQLite, seeded on first start.

## Works

- Patient medication profile: brand, substance, dose, route, frequency, start date, prescriber, high-alert
  flag, stop action.
- Prescriptions and allergies as first-class tables, with prescription items stored per line.
- Interaction checking with severity, onset, mechanism, management and an evidence line — substance,
  substance/class and class/class rules.
- Allergy checking: same substance, same class, and cross-reactivity (penicillin → cephalosporin, NSAID ↔
  aspirin, and so on).
- Duplicate therapy: same substance twice, and class duplicates (two NSAIDs, two PPIs, two SSRIs, …).
- Free-text extraction from Arabic and English prescription text: brand → substance, dose, form, frequency,
  route, duration, with per-item confidence and review flags. Unresolved lines are kept and shown.
- Pharmacist dashboard: patient list ranked by worst open alert, severity breakdown, newest alerts.
- Patient view with the interaction panel, candidate-drug screening, and acknowledge/reopen on each alert
  with a note, an actor and an audit-log entry. Acknowledgement survives re-checks.
- Dataset page: file rows and SHA-256 for what is actually loaded, full rule list, brand dictionary.
- JSON API for health, patients, candidate check and extraction.
- 22 unit tests over the dataset, extractor, checks and alert lifecycle.

## Stubbed or thin

- The clinical data is a hand-built sample (58 substances, 65 Egyptian brands, 49 interaction rules), not a
  licensed interaction database. It is labelled as such on every page.
- Renal checking is three explicit rules on the recorded eGFR, not a dosing engine.
- No dose-range or weight-based/paediatric dose checking.
- No authentication; the actor on acknowledgements is a free-text field. One pharmacist, one machine.
- Drug–disease and drug–food interactions are not modelled.
- Candidate screening is a what-if and is not persisted.
- `audit_log` is written but has no page yet.
- A wrong extraction can be excluded at import but not corrected inline.

## Next step

Swap `data/` for a licensed interaction source and a real Egyptian brand catalogue — same five file shapes,
validated on load — then add dose-range checking, an audit-log page, and a per-patient sign-off state.

## Chat layer (25 Dec, 03:45)

Added `/chat`: an Arabic, right-to-left conversation window in front of the same
engine. `medsafe/chat.py` holds the conversation logic; `templates/chat.html`,
`static/chat.css`, `static/chat.js` hold the interface; `data/interactions_ar.psv`,
`data/duplicate_ar.psv` and `data/alternatives.psv` hold the Arabic wording and
the substitute list.

- 59 substances, 75 Egyptian brand names, 49 interaction rules, 13 duplicate rules.
- All 21 engine tests pass (`python -m unittest discover -s tests`).
- Every one of the 1,711 drug pairs runs without an error; 134 pairs (8%) have a
  rule, and the other 92% get an explicit "no rule for these two, which is not
  the same as safe".
- Arabic rule text is a translation of the English rule text, not new clinical
  content. It needs a pharmacist's review before anyone relies on it.
- Brand names are sample data. They need checking against a real Egyptian
  catalogue before use, and the app says so on the page.

Not in the chat on purpose: patient records, allergies, renal dosing. Those stay
on the patient pages, where there is a patient to apply them to.

## Fixes (25 Dec)

- Chat: Arabic prefixes (`ال`, `و`, `بال`, `لل`) are stripped before matching, only when the rest is a known name.
- Chat: filler words no longer reported as unknown drugs; pregnancy / age / allergy / chronic-disease words now
  trigger an explicit "the chat does not check this" notice.
- Chat: "remove X" for a drug not in the list no longer adds it.
- Data: `amiodarone` was missing the `QT-prolonging` class, so amiodarone + clarithromycin (and + azithromycin,
  ciprofloxacin, citalopram, ondansetron) returned "no rule". Fixed in `drugs.csv`; pairs with a rule: 134 -> 141.
  Sources checked: Micromedex-based QT-DDI table (PMC8324728), HSE antimicrobial interactions table, FDA label
  summaries. Still needs pharmacist sign-off.
- 31 tests pass (was 21).

- Data: added nitroglycerin (so sildenafil + nitroglycerin is now contraindicated, through the existing nitrate
  class rule), erythromycin and haloperidol; fluconazole now carries the QT-prolonging class. Six new interaction
  rules with Arabic text (simvastatin / atorvastatin / warfarin / carbamazepine / theophylline with erythromycin,
  and digoxin with the macrolide class). Catalogue is now 62 substances, 78 brands, 55 interaction rules; pairs with
  a rule: 141 -> 177 of 1,891. Demo patients are unchanged (21 open alerts).
- Tests: 43 pass. New guards fail the build if any interaction or duplicate rule lacks Arabic text, or any drug
  class lacks an Arabic label.

Unverified in the new rows: the three new brands (Nitrolingual, Erythrocin, Haldol) and their strengths are
placeholders to check against the Egyptian register; manufacturer is left blank where not known.
Known gaps: QT coverage is still only as wide as the 62 substances (no domperidone, quetiapine, moxifloxacin ...).

## Interaction map and clinical depth (25 Dec)

Ported onto this baseline on top of the chat layer, keeping every existing test green.

- Interaction map on the patient page: SVG nodes for the active substances, edges for interaction findings
  coloured by severity, hover to isolate a drug's edges, click to jump to the finding. Labels are letters
  only and lengthen only where two drugs collide. A regression test asserts the rendered page ships the
  script tag, the svg, the `#ixmap-data` payload and an edges array.
- eGFR is computed with CKD-EPI 2021 from serum creatinine instead of being stored.
- Renal dosing from `data/renal_rules.psv` (22 rules, avoid / reduce / monitor, tightest threshold wins).
- Dose ceilings from `data/dose_rules.psv` (41 drugs, daily total computed from dose and frequency).
- Drug-disease rules from `data/condition_rules.psv` (13 rules matched on the problem list).
- `/audit` page and per-patient sign-off (reviewed / follow-up / reopen), both written to the audit trail.
- 54 tests pass: the 43 that came with this baseline plus 11 for the map, labels, eGFR, renal, dose,
  drug-disease, sign-off and audit.

Still thin after this pass: renal covers 22 drugs and eGFR only (no dialysis, AKI, transplant or
paediatrics); dose checking uses a fixed adult ceiling (no weight-based, paediatric or weekly cumulative
limits, and `as needed` is not assessed); drug-disease matching is keyword matching over free text, not
coded diagnoses; no authentication; candidate screening is not persisted; a wrong extraction can be
excluded but not corrected inline.

## Brand layer replaced with an open dataset (27 Dec)

- `data/brands.csv` is now generated from the open Egyptian Drug Database (CC0-1.0, 25,070 registered
  products, June 2026) by `tools/build_brands.py`, instead of written by hand.
- 1,988 products resolve to one of this platform's 62 substances (7.9% of the catalogue, 8.7% of the
  22,762 products that record an ingredient); 9,571 products are combination products and are reported,
  not guessed at; 2,308 record no ingredient.
- 1,863 brand rows, all with an Arabic alias, median 19 brands per substance, 155 for diclofenac.
- Every one of the 55 interaction rules has a resolvable Egyptian brand on both sides, before and after;
  the change is depth, not coverage: 45 of the 55 rules had a substance side with one brand or fewer before.
- The 26 rows the catalogue could not cover keep their old ids in `data/brands_curated_residual.csv`, so the
  demo data and the tests still resolve.
- The clinical rules are unchanged and still labelled as a sample; the badge now reads "Sample clinical
  data" rather than implying the brand list is invented too.
- Two bugs the larger dictionary exposed, both fixed: the frequency parser read "twice daily" as once
  daily (pattern order), and a five-thousand-key lexicon made fuzzy matching guess (threshold raised to
  0.90 and bucketed by first letter). 62 tests pass.

## Extractor defects found on real prescriptions (27 Dec)

Four defects, reported from measuring the extractor against 32 real Egyptian prescriptions, fixed with
tests for each:

- **Decimal doses were multiplied.** `normalize()` replaced every non-word character with a space, so
  `0.5 mg` became `0 5 mg` and the dose parser read 5 mg; `0.25 mg` read as 25 mg, silently and with no
  review flag. Decimal separators between digits are now preserved through normalisation (including the
  Arabic decimal separator `٫`), and a test asserts `0.25 mg`, `2.5 mg` and `٠٫٥` survive.
- **Bare Arabic `يوميا`** matched no frequency. Now once daily, with `مرتين يوميا` still twice daily.
- **`ليلًا`** was missing from the night pattern. Now at night.
- **`كل أسبوع`** was missing from the weekly pattern (the pattern required the definite article). Now once
  weekly, with `كل الأسبوع`, `مرة في الأسبوع` and `أسبوعيا` all covered.

69 tests pass (was 62).

## What growing the substance list would cost

`tools/analyse_catalogue.py` answers it from the catalogue. The 62 substances cover 1,784 single-ingredient
products: 7.1% of the catalogue, 13.6% of the single-ingredient products. They were chosen to demonstrate
the checks, not by prescribing frequency. Growing to the N most common ingredients:

| substances | products covered | share of catalogue | share of single-ingredient | brand names |
| --- | --- | --- | --- | --- |
| 62 (current) | 3,328 | 13.3% | 25.3% | 2,078 |
| 100 | 4,448 | 17.7% | 33.8% | 2,763 |
| 200 | 6,466 | 25.8% | 49.2% | 4,203 |
| 300 | 7,781 | 31.0% | 59.2% | 5,105 |
| 500 | 9,441 | 37.7% | 71.8% | 6,420 |
| 1,000 | 11,184 | 44.6% | 85.0% | 7,876 |

The catalogue holds 1,829 distinct single ingredients, 9,607 combination products (38%, which the
one-substance-per-brand model cannot represent) and 2,310 products with no ingredient recorded. A rule base
sized for 300 substances is about 1,800 rules to write and verify; 1,000 substances is about 6,000. At a
conservative 5 minutes per rule including verification against a source, 300 substances is roughly 150
person-hours of data work, and the binding constraint is a licensed source rather than the matcher.
