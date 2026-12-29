# MedSafe — medication safety and interaction review

A working local web app for a pharmacist: patient medication profiles, prescriptions and allergies as
structured data, interaction checking that explains itself (severity + mechanism + management), an
interaction map drawn from the patient's own medication list, renal dosing from a computed eGFR, dose-ceiling
and drug-disease checks, allergy and duplicate-therapy alerts, free-text prescription extraction in Arabic
and English, an Arabic pharmacist chat, and a review / acknowledge / sign-off workflow on every patient.

Built as the platform for the medication-safety graduation project. It runs on Python with SQLite, seeds
itself with demo data, and opens with real content to click.

**Two layers, two standards.** The brand dictionary is real: 1,863 Egyptian brand names built from the
open [Egyptian Drug Database](https://github.com/karem505/egyptian-drug-database) (CC0-1.0, 25,070 products,
updated June 2026), every one with an Arabic alias. The clinical rules on top of it — 55 interactions, 22
renal rules, 41 dose ceilings, 13 drug-disease rules — are a hand-written sample following standard
published pharmacology. They are not a licensed interaction database and are not for patient care. See
[Sample data](#sample-data) and [`data/SOURCES.md`](data/SOURCES.md).

---

**Licences and data attribution.** The code is MIT (`LICENSE`). The evaluation text derived from the
rx-pages dataset is CC BY-NC-SA 4.0, non-commercial and share-alike, and is listed file by file in
[`NOTICE.md`](NOTICE.md). The demo patients are synthetic.

---

## The paper

The manuscript this repository supports:

> KassemRx: an Arabic-first, explainable medication-safety workbench built on an Egyptian brand lexicon

Abdulrahman Ahmed Mohamed, Delta University for Science and Technology, 2026.

- The paper: [`paper_clean.pdf`](paper_clean.pdf)
- Preprint record (Zenodo): https://zenodo.org/records/25754425
- Concept DOI, which always resolves to the latest version: [10.5281/zenodo.25753905](https://doi.org/10.5281/zenodo.25753905)

---

## The Arabic chat (مساعد الصيدلي)

`/chat` is a conversation window in front of the same engine. The pharmacist
types two drug names — Arabic, English or Franco — or pastes a prescription
line, and gets back: whether there is an interaction, how severe, the
mechanism, what to do, and a catalogue alternative.

    ./start.sh          # or: python -m medsafe
    http://127.0.0.1:8000/chat

How it answers:

* Names are resolved through the same brand lexicon the rest of the app uses,
  with a fuzzy pass for spelling variation and a transliteration pass so
  "banadol" and "بنادول" reach the same drug.
* The pair goes through `engine.check_interactions` and
  `engine.check_duplicates` — the rules in `data/`, nothing else.
* The Arabic wording for every rule lives in `data/interactions_ar.psv` and
  `data/duplicate_ar.psv`, keyed by rule id, so a translator can revise it
  without touching code.
* Alternatives come from `data/alternatives.psv` (class → substitute). A
  substitute is only offered if it does not itself trigger a rule against the
  partner drug.
* When a name is not in the catalogue, or no rule covers the pair, the answer
  says so in plain Arabic and says what that means: no rule is not the same as
  safe.

The session keeps the drugs the pharmacist has entered, so a third drug is
checked against the ones already there. `امسح` starts over, `شيل <name>`
removes one.

### What it does not do

No patient record, no allergies, no renal dosing in the chat: those live on the
patient pages. No dose advice beyond what the rule text says. The data is a
sample — 62 substances, 78 Egyptian brand names, 55 interaction rules — and the
interface says so on every screen.

## Run it

```bash
python3 -m venv .venv && source .venv/bin/activate    # Windows: .venv\Scripts\activate
pip install -r requirements.txt
python -m medsafe
```

Then open <http://127.0.0.1:8000>. The database is created and seeded on first start
(`var/medsafe.db`).

Useful flags:

```bash
python -m medsafe --port 9000      # different port
python -m medsafe --reload         # reload on code change
python -m medsafe --reset          # delete var/medsafe.db and rebuild from data/
```

Tests:

```bash
python -m unittest discover -s tests -v
```

## What to click first

1. **Dashboard** — 8 patients, 21 open alerts, broken down by severity and by check type.
2. **Mahmoud El-Sayed** (`/patients/p-1002`) — CKD stage 4 with seven medications. Eight findings: a
   contraindicated renal flag on metformin, amiodarone + digoxin, spironolactone + enalapril, two more
   digoxin findings and a diuretic interaction. Each one shows its mechanism and the management step.
3. **Screen a candidate** on any patient page — pick a drug from the dropdown and press *Check*. Nothing is
   saved; it answers "what happens if I add this?".
4. **Ahmed Kamal → Prescriptions → the unprocessed prescription** (`كلاسيد` + `ديفلوكان`). The extractor
   resolves both Arabic brand names, and confirming the import adds them and raises two contraindicated
   alerts: clarithromycin against his recorded clarithromycin allergy, and clarithromycin with simvastatin.
5. **Acknowledge** an alert with a note. It moves to *Acknowledged*, stays acknowledged when the checks
   re-run, and is written to the audit log.
6. **Prescriptions → Extract a prescription** — paste anything. `ماريفان 5 مجم قرص مرة يوميا`,
   `Concor 5 mg tab once daily`, `سيبتريم فورت قرص كل 12 ساعة لمدة 5 أيام` all resolve; a line with an
   unknown name is kept and flagged instead of being dropped.
7. **Data** — every loaded file with its row count and SHA-256, the full rule list, and the brand
   dictionary.

## How it is put together

```
medsafe/
  app.py            FastAPI routes: dashboard, patient view, prescriptions, alerts, JSON API
  engine.py         the three checks: interactions, allergies, duplicates (+ a small renal rule set)
  extract.py        free-text prescription extraction (Arabic + English)
  terminology.py    Arabic normalisation and fuzzy matching helpers
  alerts.py         persists findings as alerts, acknowledge/reopen, audit log
  seed.py           demo patients, prescriptions, and the prescription import action
  dataset.py        loads and validates data/*.csv and data/*.psv
  db.py             SQLite schema and bootstrap
  templates/        Jinja2 pages
  static/style.css  styling
data/               the clinical knowledge files (swappable)
tests/              unit tests for the engine, the extractor and the alert lifecycle
```

Request flow for a check: `engine.check_patient()` reads the patient's active medications, allergies and
`eGFR`, produces `Finding` objects, and `alerts.sync_patient()` reconciles them into the `alerts` table.
Reconciliation is keyed on a stable `trigger_key` (`ix:<rule>:<drugA>:<drugB>`, `al:<allergy>:<drug>`,
`dup:<rule>:<a>:<b>`, `renal:<drug>:<egfr>`), so a check can be re-run as often as you like without
duplicating alerts, and an acknowledged alert is never silently reset. When a finding disappears the alert
is marked `resolved`; if the same combination comes back, it reopens.

### Severity scale

| Severity | Meaning in this app |
| --- | --- |
| contraindicated | Do not combine. The rule text says why. |
| major | Clinically significant; avoid, or use only with monitoring. |
| moderate | Manageable with a dose change, spacing or monitoring. |
| minor | Worth knowing, low risk. |

### The checks

- **Interactions** — substance/substance, substance/class and class/class. The rule index is keyed on both
  sides of each pair, so a class rule fires for every member of the class without duplicating rows.
- **Allergy** — direct match on the substance, same-class match, and cross-reactivity rules
  (`Penicillin` → `Cephalosporin`, `NSAID` ↔ `Aspirin`, and so on). The recorded allergy is matched on a
  substance or class key, with free text kept for display.
- **Duplicate therapy** — the same substance recorded twice, or two drugs sharing a class that has a
  duplicate rule (two NSAIDs, two PPIs, two SSRIs, two statins, …).
- **Renal dosing** — eGFR is computed from serum creatinine with the CKD-EPI 2021 race-free equation
  (`142 × min(Scr/κ,1)^α × max(Scr/κ,1)^-1.200 × 0.9938^age × 1.012 if female`), so the recorded creatinine
  is the input and the number on screen is derived, not typed in. `data/renal_rules.psv` holds 22 drug rules
  with a threshold and an action (avoid / reduce / monitor); the tightest applicable threshold wins, so
  metformin at eGFR 26 raises one finding, not two.
- **Dose ceilings** — `data/dose_rules.psv` holds a maximum single and maximum daily dose per drug. The
  daily total is computed from the recorded dose and frequency (`four times daily` → ×4, `every 8 hours` →
  ×3, `as needed` → not assessed), converted between mg, g and mcg, and compared with the ceiling.
- **Drug–disease** — `data/condition_rules.psv` matches the patient's problem list by keyword against drug
  or class rules (NSAID in heart failure or CKD, aspirin with gastritis, beta blocker in asthma, thiazide in
  gout, corticosteroid in diabetes or osteoporosis, NSAID in hypertension). One finding per drug and
  condition, keeping the most severe wording.
- **Interaction map** — the patient page draws the active substances as an SVG graph and the interaction
  findings as edges coloured by severity, from a small deterministic force layout in
  `static/interaction-map.js`. No external library and no network. Node labels are letters only and
  lengthen only where two drugs would collide (`LAS` / `LAN` for Lasix and Lanoxin, `C` for Concor).

### Prescription extraction

Text is normalised first: Arabic-Indic digits to ASCII, diacritics and tatweel removed, `أ إ آ → ا`,
`ى → ي`, `ة → ه`, `ئ → ي`, `ؤ → و`, punctuation flattened, lowercased. Matching then runs longest-first
over 1–4 token n-grams against brand names (English and Arabic), aliases and generic names, with a
`difflib` fuzzy fallback above 0.90 similarity for spelling variation (`بنادول` / `بانادول`), compared only
against entries that start with the same letter so a 1,900-brand dictionary stays fast. A fuzzy match is
always flagged for review; a name the dictionary does not recognise stays unresolved instead of being
forced onto the nearest brand.

Per item it pulls out dose (number + unit in either script, `مجم` = mg, decimals preserved so `0.25 mg`
stays 0.25 and not 25), form (قرص، كبسولة، شراب، امبول…),
frequency (`مرة يوميا`, `مرتين`, `كل 8 ساعات`, `عند اللزوم`, `قبل النوم`, OD/BD/TDS/QID/PRN/q8h), route
(فم، وريد، عضل، تحت الجلد، موضعي، شرج، استنشاق) and duration (`لمدة 7 أيام`, `for 5 days`).

Items the extractor is unsure about are flagged with a reason rather than dropped: fuzzy match, no dose
found, matched only on a generic name, or no known drug in the line at all. Tokens it could not place are
listed next to the raw text so the pharmacist can resolve them by hand.

## Sample data

`data/` holds a hand-built sample, version `v0.1-sample`:

| File | Rows | Contents |
| --- | --- | --- |
| `drugs.csv` | 62 | substance, Arabic name, ATC code, classes, high-alert flag |
| `brands.csv` | 1,863 | Egyptian brand → substance, with the Arabic trade name as a search alias. Real data: [Egyptian Drug Database](https://github.com/karem505/egyptian-drug-database), CC0-1.0, filtered by `tools/build_brands.py` |
| `interactions.psv` | 55 | pair rule, severity, onset, mechanism, management, evidence |
| `duplicate_rules.psv` | 13 | class-level duplicate rules |
| `allergy_rules.psv` | 15 | cross-reactivity rules |
| `renal_rules.psv` | 22 | drug, eGFR threshold, action, advice |
| `dose_rules.psv` | 41 | maximum single and daily dose per drug |
| `condition_rules.psv` | 13 | drug–disease rules matched on the problem list |

The interaction text follows standard, widely published pharmacology (warfarin + NSAID bleeding risk,
clarithromycin + simvastatin rhabdomyolysis, allopurinol + azathioprine marrow suppression, and so on),
but it was written for this project. It has not been checked against a licensed interaction database, and
the brand list is a sample of common Egyptian products, not a catalogue. **Do not use it for patient
care.** Every page carries the sample badge, and the *Data* page prints the row count and hash of each
loaded file so nobody has to guess what they are looking at.

### The brand layer

`brands.csv` is generated, not written by hand:

```bash
git clone --depth 1 https://github.com/karem505/egyptian-drug-database /tmp/edd
python tools/build_brands.py --source /tmp/edd/data/egyptian-drugs.csv
```

The builder resolves each product's `scientific_name` — as written, with salts and dosage forms stripped,
and with the parenthesised synonym (`PARACETAMOL(ACETAMINOPHEN)`) — and keeps only products that land on
exactly one of this platform's 62 substances, or on one of the named combinations that exist here as a
single entry. Combination products and ingredients outside this catalogue are counted and reported, never
guessed at. On the current catalogue: 25,070 products, 1,988 resolve (7.9%), giving 1,863 brand rows with a
median of 19 brands per substance and 155 for diclofenac. Every row carries an Arabic alias, which is what
makes بنادول, بانادول and Panadol all reach paracetamol. 26 rows survive from the earlier hand-written list
where the catalogue has no product under the same trade name.

The earlier Egyptian brand-to-interaction crosswalk from the project's earlier phase is not in this
repository. The loading path is written so it drops in without code changes: keep the column names in
[`data/`](data/), replace the rows, and run `python -m medsafe --reset`. The loader validates every key at
start-up — a brand pointing at an unknown substance, a rule naming an unknown class, or an unknown
severity stops the app with a message that names the row.

## Status

**Works end to end:** patient list and profile, interaction map, medication add/stop with immediate
re-check, allergies, prescription extraction (Arabic and English), prescription import, interaction,
allergy, duplicate, renal, dose-ceiling and drug-disease checks with mechanism and management, candidate
screening, alert list with filters, acknowledge and reopen, per-patient sign-off, audit page, dataset
provenance page, the Arabic chat page and `/api/chat`, and the JSON API (`/api/health`, `/api/patients`,
`/api/patients/{id}/check?drug=…`, `POST /api/extract`). 54 unit tests pass.

**Stubbed or deliberately thin:**

- Interaction, renal, dose and drug-disease data are a sample, not a licensed database (above).
- Renal rules cover 22 drugs and eGFR only: no dialysis, acute kidney injury, transplant or paediatric
  patients.
- Dose checking uses a fixed adult ceiling: no weight-based, paediatric, body-surface-area or weekly
  cumulative limits, and an `as needed` frequency is reported as not assessed rather than guessed.
- Drug–disease matching is keyword matching over a free-text problem list, not coded diagnoses (no ICD-10
  or SNOMED mapping). Drug–food interactions are not modelled.
- No authentication: the app assumes one pharmacist on a local machine, and the actor on acknowledgements
  and sign-offs is a fixed string.
- The candidate screen is not persisted; it is a what-if, recomputed per request.
- Prescription items can be included or excluded at import, but cannot be corrected inline (a wrong match
  is fixed by excluding it and adding the medication by hand).

**Next step:** replace `data/` with licensed sources and a real Egyptian brand catalogue, keeping the same
eight file shapes; then coded problem lists (ICD-10) instead of keyword matching, and weight-based
paediatric dosing.

## API

```bash
curl localhost:8000/api/health
curl localhost:8000/api/patients
curl "localhost:8000/api/patients/p-1002/check?drug=ibuprofen"   # candidate screen, nothing saved
curl -X POST localhost:8000/api/extract -H 'content-type: application/json' \
     -d '{"text":"كونكور 5 مجم قرص مرة يوميا"}'
```

## Notes

- SQLite file lives in `var/medsafe.db`; delete it or use `--reset` to start clean.
- `MEDSAFE_DB=/path/to/file.db` points the app at a different database file.
- Python 3.10+.
