# Release v1.0.0-preprint

Everything runs from this tree alone. The harness scripts load the hand labels
from `evaluation/gold_freq.py` (their own directory), and the parquet files are
public but not redistributed: point `RX_PARQUET` at the rx-pages parquet you
want, or pass `--parquet` to `evalrun.py` directly.

This tree is the build the manuscript evaluates, frozen by SHA-256 manifest
(`EVALUATED_BUILD.sha256`), together with the evaluation harness, the gold
labels and the scripts that produce every number in the paper.

Reproduce the development numbers:

    python3 evaluation/evalrun.py --build . --parquet /path/to/test.parquet \
        --out /tmp/test.json
    python3 evaluation/frequency_gold_test_split.py /tmp/test.json

Reproduce the pre-fix/post-fix table:

    RX_PARQUET=/path/to/test.parquet python3 evaluation/ablate.py   # writes out/ablation.json

Reproduce the held-out draw and its numbers:

    python3 evaluation/fresh_subset.py  # salt medsafe-fresh-2026-12-27
    python3 evaluation/evalrun.py --build . --parquet /path/to/train.parquet \
        --ids out/fresh100_ids.txt --out /tmp/fresh100.json

The rx-pages parquet files are not redistributed here; they are public at
https://huggingface.co/datasets/CreativeGeek/rx-pages under CC BY-NC-SA 4.0.

Licences: the code is MIT (`LICENSE`); the evaluation text derived from rx-pages is CC BY-NC-SA 4.0,
listed file by file in `NOTICE.md`; the demo patients are synthetic.

The Egyptian Drug Database CSV (`edd.csv`, CC0-1.0) is public and not redistributed either;
point `EDD_CSV` at it for `item3_classify.py` and pass `--source` to `tools/build_brands.py`.

Not in this tree: the .docx/.pdf manuscript sources, and the two judging sheets,
which ship with the manuscript as supplementary files.

Reproduce the confidence intervals (10,000-resample cluster bootstrap over
whole prescriptions):

    python3 evaluation/rev3_analysis.py  # writes out/rev3_analysis.json

`rev3_analysis.py` needs `out/test_frozen.json` and `out/fresh100.json`, which
`evalrun.py` produces on the test split and on the held-out ids above.
