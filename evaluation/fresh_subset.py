"""Draw the fresh evaluation subset from the rx-pages train split.

Selection is a rule fixed before anything was measured: every document id in the
train split is hashed with a published salt, the hashes are sorted, and the
first N ids are taken. The rule uses ids only. No page image, annotation or
Arabic text was read while choosing, and the draw is reproducible by anyone who
runs this script on the same parquet file.
"""
import hashlib
import json
import os

import pyarrow.parquet as pq

SALT = "medsafe-fresh-2026-12-27"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def draw(ids, n):
    keyed = sorted((hashlib.sha256((SALT + "|" + i).encode()).hexdigest(), i) for i in ids)
    return [i for _, i in keyed[:n]]


def main():
    path = "/workspace/medsafe-eval/train.parquet"
    ids = list(pq.read_table(path, columns=["id"]).to_pandas()["id"])
    primary = draw(ids, 100)
    matched = draw(ids, 32)
    os.makedirs(os.path.join(ROOT, "out"), exist_ok=True)
    for name, sel in (("fresh100", primary), ("fresh32", matched)):
        with open(os.path.join(ROOT, "out", name + "_ids.txt"), "w") as fh:
            fh.write("\n".join(sel) + "\n")
        print(name, len(sel), "documents; first three:", sel[:3])
    json.dump({"salt": SALT, "train_documents": len(ids),
               "fresh100": primary, "fresh32": matched},
              open(os.path.join(ROOT, "out", "fresh_selection.json"), "w"), indent=1)


if __name__ == "__main__":
    main()
