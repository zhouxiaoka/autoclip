"""Pair two offline render runs. Never score missing samples as zero."""

import argparse
import json
from pathlib import Path
from statistics import median


def compare(before, after):
    def load(root):
        return {
            p.parent.name: json.loads(p.read_text())
            for p in root.glob("*/metrics.json")
        }

    old, new = load(before), load(after)
    if not old or old.keys() != new.keys():
        raise ValueError("missing or unpaired cases")
    rows = []
    for name, a in sorted(old.items()):
        b = new[name]
        if (
            not a.get("input_sha256")
            or a["input_sha256"] != b.get("input_sha256")
            or a["split"] != b["split"]
        ):
            raise ValueError(f"failed or changed inputs for {name}")

        def valid_frames(record):
            return [
                line["frame"] for line in record["lines"] if line["score"] is not None
            ]

        if valid_frames(a) != valid_frames(b):
            raise ValueError(f"changed measurement coverage for {name}")
        x, y = a["edge_median"], b["edge_median"]
        delta = None if x is None or y is None else round(y - x, 5)
        rows.append(
            {"id": name, "split": a["split"], "before": x, "after": y, "delta": delta}
        )
    groups = {}
    for group in sorted({r["split"] for r in rows}):
        batch = [r for r in rows if r["split"] == group]
        ds = [r["delta"] for r in batch if r["delta"] is not None]
        groups[group] = {
            "total": len(batch),
            "scored": len(ds),
            "higher": sum(v > 0 for v in ds),
            "lower": sum(v < 0 for v in ds),
            "equal": ds.count(0),
            "median_delta": median(ds) if ds else None,
        }
    return {"groups": groups, "cases": rows}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("before", type=Path)
    parser.add_argument("after", type=Path)
    args = parser.parse_args()
    print(json.dumps(compare(args.before, args.after), indent=2))
