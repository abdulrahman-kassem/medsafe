"""Pre-fix vs post-fix on the test split, by reverting each evaluation-driven fix.

The shipped build (frozen/build) is the post-fix condition. Each variant restores
the code to what it did before one of the four defects was fixed, so the table
shows what each fix is worth instead of asserting it.

The fixes, as section 5.4 of the manuscript describes them:
  1 decimal separator    terminology.normalize() protects the separator between
                         two digits, so "0.5 mg" no longer becomes "0 5 mg"
  2 bare daily word      the once-daily pattern recognises a bare "يوميا"
  3 night word           the at-night pattern recognises "ليلا" on its own
  4 weekly interval      the weekly pattern recognises "كل أسبوع"
  5 pattern order        the once-daily pattern is tested before at-night, which
                         is what makes "قرص يوميا قبل النوم" once daily rather
                         than at night (the shipped build does not do this)
"""
import importlib.util
import json
import os
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
# In the release tree the repository root is itself the frozen build; during
# development the build sat in a separate frozen/build directory.
FROZEN = os.environ.get("FROZEN_BUILD") or (
    os.path.join(ROOT, "frozen", "build") if os.path.isdir(os.path.join(ROOT, "frozen", "build"))
    else ROOT)
OUT = os.environ.get("ABLATE_OUT") or os.path.join(ROOT, "out")
PARQUET = os.environ.get("RX_PARQUET", "/workspace/medsafe-eval/test.parquet")
WORK = "/tmp/abl"

ATNIGHT = ('    (re.compile(r"قبل\\s*النوم|عند\\s*النوم|بالليل|\\bليلا\\b|\\bhs\\b|\\bat night\\b"), "at night"),')
ONCE = ('    (re.compile(r"مره\\s*(?:في\\s*)?(?:اليوم|يوميا)|مره\\s*واحده|\\bيوميا\\b|\\b(?:od|qd|once daily|once a day|daily|nocte)\\b"), "once daily"),')

PATCHES = {
    "postfix_shipped": [],
    "revert_decimal": [("medsafe/terminology.py",
        '    text = THOUSANDS_SEP.sub("", text)\n'
        '    text = DECIMAL_SEP.sub(DECIMAL_MARK, text)\n'
        '    text = NON_WORD.sub(" ", text)\n'
        '    text = text.replace(DECIMAL_MARK, ".")',
        '    text = NON_WORD.sub(" ", text)')],
    "revert_bare_daily": [("medsafe/extract.py", "|\\bيوميا\\b", "")],
    "revert_night_word": [("medsafe/extract.py", "|\\bليلا\\b", "")],
    "revert_weekly": [("medsafe/extract.py",
                       "(?:مره|كل)\\s*(?:في\\s*)?(?:ال)?اسبوع",
                       "مره\\s*(?:في\\s*)?(?:ال)?اسبوع")],
    # deletion first, then insertion: the other order deletes the copy just added
    "add_daily_before_night": [("medsafe/extract.py", "\n" + ONCE, ""),
                               ("medsafe/extract.py", ATNIGHT, ONCE + "\n" + ATNIGHT)],
}

ALL = []
for name in ("revert_decimal", "revert_bare_daily", "revert_night_word", "revert_weekly"):
    ALL += PATCHES[name]
PATCHES["revert_all_four"] = ALL


def build_variant(name, subs):
    dst = os.path.join(WORK, name)
    if os.path.exists(dst):
        shutil.rmtree(dst)
    shutil.copytree(FROZEN, dst)
    for fname, old, new in subs:
        p = os.path.join(dst, fname)
        s = open(p, encoding="utf-8").read()
        if old not in s:
            raise SystemExit("patch target not found in %s for %s: %r" % (fname, name, old[:70]))
        s = s.replace(old, new, 1)
        open(p, "w", encoding="utf-8").write(s)
    return dst


def freq_scores(rows):
    _GOLD = os.path.join(os.path.dirname(os.path.abspath(__file__)), "gold_freq.py")
    if not os.path.exists(_GOLD):
        _GOLD = "/workspace/medsafe-eval/gold_freq.py"
    spec = importlib.util.spec_from_file_location("gf", _GOLD)
    gf = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(gf)
    tp = fp = fn = 0
    errors = []
    for i, want in gf.GOLD.items():
        got = gf.canon(rows[i]["freq_pred"] or "")
        if got == want:
            tp += 1
        elif got == "":
            fn += 1
            errors.append((i, rows[i]["name"], want, "MISS"))
        else:
            fp += 1
            fn += 1
            errors.append((i, rows[i]["name"], want, got))
    p = tp / (tp + fp) if tp + fp else 0.0
    r = tp / (tp + fn) if tp + fn else 0.0
    f1 = 2 * p * r / (p + r) if p + r else 0.0
    return {"labelled": len(gf.GOLD), "correct": tp, "precision": round(p, 3),
            "recall": round(r, 3), "f1": round(f1, 3), "errors": errors}


def main():
    results = {}
    for name, subs in PATCHES.items():
        d = build_variant(name, subs)
        out = os.path.join(OUT, "ablation_%s.json" % name)
        _eval = os.path.join(ROOT, "evaluation", "evalrun.py")
        if not os.path.exists(_eval):
            _eval = os.path.join(ROOT, "scripts", "evalrun.py")
        subprocess.run([sys.executable, _eval,
                        "--build", d, "--parquet", PARQUET,
                        "--out", out], check=True, capture_output=True)
        payload = json.load(open(out))
        m = payload["metrics"]
        m["frequency"] = freq_scores(payload["rows"])
        results[name] = m
        print("%-26s resolved %3d/%3d  strength %2d/%2d  form %2d/%2d  freqF1 %.3f  errors %d"
              % (name, m["resolved"], m["items"], m["strength_correct"], m["strength_scoreable"],
                 m["form_correct"], m["form_scoreable"], m["frequency"]["f1"],
                 len(m["frequency"]["errors"])))
    json.dump(results, open(os.path.join(OUT, "ablation.json"), "w"), ensure_ascii=False, indent=1)
    print("\nwrote out/ablation.json")


if __name__ == "__main__":
    main()
