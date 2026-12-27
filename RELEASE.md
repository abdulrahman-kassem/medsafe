# Release v1.0.0-preprint

This tree is the build the manuscript evaluates, frozen by SHA-256 manifest
(`EVALUATED_BUILD.sha256`), together with the evaluation harness, the gold
labels and the scripts that produce every number in the paper.

Reproduce the development numbers:

    python3 evaluation/evalrun.py --build . --parquet /path/to/test.parquet \
        --out /tmp/test.json
    python3 evaluation/frequency_gold_test_split.py /tmp/test.json

Reproduce the pre-fix/post-fix table:

    python3 evaluation/ablate.py        # writes out/ablation.json

Reproduce the held-out draw and its numbers:

    python3 evaluation/fresh_subset.py  # salt medsafe-fresh-2026-12-27
    python3 evaluation/evalrun.py --build . --parquet /path/to/train.parquet \
        --ids out/fresh100_ids.txt --out /tmp/fresh100.json

The rx-pages parquet files are not redistributed here; they are public at
https://huggingface.co/datasets/CreativeGeek/rx-pages under CC BY-NC-SA 4.0.

Not in this tree: the .docx/.pdf manuscript sources, and the two judging sheets,
which ship with the manuscript as supplementary files.

Reproduce the confidence intervals (10,000-resample cluster bootstrap over
whole prescriptions):

    python3 evaluation/rev3_analysis.py  # writes out/rev3_analysis.json
