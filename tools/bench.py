"""Summarize common-scope transition captures in microseconds."""

import argparse
import csv
import json
from pathlib import Path

import numpy as np


def summarize(rows, period):
    channels = ["leader_us", "b_us", "c_us", "bnc_us", "din_us"]
    x = np.array([[float(row[k]) for k in channels] for row in rows])
    if len(x) < 3 or not np.isfinite(x).all():
        return {"verdict": "inconclusive"}
    timing = np.diff(x, axis=0)
    skew = np.ptp(x[:, :3], axis=1)
    sampled = x[:, 4] - x[:, 3]
    skips = np.argwhere(abs(timing - period) > period * 0.25)
    failed = len(skips) > 0 or skew.max() > 1 or abs(sampled).max() > 5
    return {
        "verdict": "fail" if failed else "pass",
        "transitions": len(rows),
        "worst_skew_us": float(skew.max()),
        "din_peak_us": float(abs(sampled).max()),
        "offsets_us": np.median(x - x[:, :1], axis=0).tolist(),
        "discontinuities": skips.tolist(),
        "columns": channels,
        "clock_ppm": float((period / np.mean(timing[:, 0]) - 1) * 1e6),
    }


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("capture", type=Path)
    p.add_argument("--period", type=float, required=True)
    p.add_argument("--boards", required=True)
    p.add_argument("--hardware", choices=("A", "B"), default="B")
    p.add_argument("--firmware", required=True)
    args = p.parse_args()
    with args.capture.open() as stream:
        result = summarize(list(csv.DictReader(stream)), args.period)
    print(
        json.dumps(
            dict(
                hardware=args.hardware,
                boards=args.boards,
                firmware=args.firmware,
                **result,
            ),
            indent=2,
        )
    )
