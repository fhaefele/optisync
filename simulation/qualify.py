"""Deterministic design-screening experiments, no measured performance implied."""

import json

import numpy as np
from optisync.optics import MOD, SLOTS, compare, decode, delta
from optisync.vision import locate, trace

from simulation.model import image, integrate, project

rng = np.random.default_rng(20261219)


def timing():
    rows = []
    for slot in SLOTS:
        for exposure in (slot, 5 * slot, 10 * slot):
            errors, bias = [], []
            for fps in (30, 200, 500, 1000):
                if exposure > 1e6 / fps:
                    continue
                times = np.arange(100) * 1e6 / fps + rng.random() * slot - 10000
                offset = rng.uniform(-slot, slot)
                pair = []
                for delay in (0, offset):
                    frames = [
                        decode(
                            integrate(t + delay, exposure, slot)
                            + rng.normal(0, 0.01, 38),
                            slot,
                        )
                        for t in times
                    ]
                    pair.append(frames)
                diff = [
                    delta(b.start - a.start - offset, MOD * slot)
                    for a, b in zip(*pair)
                    if a and b
                ]
                errors.extend(diff)
                bias.append(abs(float(np.mean(diff))))
            rows.append(
                {
                    "slot_us": slot,
                    "exposure_us": exposure,
                    "coverage": len(errors) / (100 * len(bias)),
                    "p95_us": float(np.percentile(np.abs(errors), 95)),
                    "worst_bias_us": max(bias),
                }
            )
    return rows


def imaging():
    rows = []
    for d, yaw, pitch, roll, blur, gain, noise in (
        (500, 0, 0, 0, 2, 170, 2),
        (2800, 0, 0, 27, 1.3, 175, 2),
        (5000, 60, 0, 0, 1.05, 125, 1),
        (5000, 0, -60, 90, 1, 120, 1),
        (5000, 0, 0, 175, 1.1, 140, 1),
        (10000, 75, 0, 0, 1.6, 40, 4),
        (2800, 0, 0, 0, 1.3, 400, 2),
    ):
        p = project(
            0, d, yaw, pitch, roll, center=(1024, 512) if d == 500 else (240, 160)
        )
        shape = (1024, 2048) if d == 500 else (320, 480)
        times = np.arange(24) * 1000.0 + 317
        frames = [
            image(p, integrate(t, 500, board=3), rng, shape, blur, gain, noise)
            for t in times
        ]
        fits = locate(frames[:16])
        decoded = trace(frames, fits[0][1], 100) if fits else []
        errors = [
            abs(float(delta(f.start - t, 100 * MOD)))
            for f, t in zip(decoded, times)
            if f
        ]
        rows.append(
            {
                "distance_mm": d,
                "yaw": yaw,
                "pitch": pitch,
                "roll": roll,
                "gain": gain,
                "blur": blur,
                "noise": noise,
                "decoded": len(errors),
                "frames": len(times),
                "max_error_us": max(errors, default=None),
            }
        )
    return rows


def faults():
    times = np.arange(64) * 1000 + 17

    def series(t):
        return [decode(integrate(x, 500)) for x in t]

    ref = series(times)
    cases = {
        "offset": series(times + 125),
        "drop": series(np.delete(times, 20)),
        "duplicate": series(np.insert(times, 20, times[19])[:-1]),
        "slip": series(times + 1000 * (times > 20000)),
        "occlusion": ref[:40] + [None] * 24,
        "spam": [None] * len(ref),
    }
    verdicts = {
        k: compare(ref, v, 1000, max_offset_us=10000)["verdict"]
        for k, v in cases.items()
    }
    assert "pass" not in verdicts.values()
    assert compare(ref, ref, 1000, max_offset_us=10000)["verdict"] == "pass"
    return verdicts


if __name__ == "__main__":
    data = {"timing": timing(), "imaging": imaging(), "faults": faults()}
    print(json.dumps(data, indent=2))
