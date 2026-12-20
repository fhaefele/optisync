"""Deterministic design-screening experiments, no measured performance implied."""

import json
from itertools import product

import numpy as np
from optisync.optics import MOD, SLOTS, compare, decode, delta
from optisync.vision import locate, pulse_reference, sample, trace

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


def stressed_images():
    """Calibrated 5 m views. Values are synthetic Mono8 counts, not radiometry."""
    rows = []
    rng = np.random.default_rng(815)
    shape = (180, 240)
    sky = np.linspace(20, 44, shape[1])
    for bank, yaw, pitch, fps, exposure in (
        (0, 60, 0, 500, 1000),
        (0, -60, 0, 1000, 500),
        (1, 0, 60, 1000, 1000),
        (1, 0, -60, 500, 500),
    ):
        points = project(bank, 5000, yaw, pitch, center=(120, 90))
        # Fixed per-emitter spread, one pixel of horizontal smear, 2 DN noise.
        level = rng.uniform(0.8, 1.2, 38)
        level[16:32] *= 100 / exposure * (1 + 15000 / 2200)

        def capture(v, points=points, level=level):
            f = image(points, v * level, rng, shape, 1.1, 94, 0).astype(float)
            f = (f + np.roll(f, 1, axis=1)) / 2
            return np.clip(f + sky + rng.normal(0, 2, shape), 0, 255).astype(np.uint8)

        times = np.arange(64) * (1e6 / fps) + 3987216
        frames = [capture(integrate(t, exposure, board=bank + 1)) for t in times]
        fits = locate(frames[:24], bank)
        assert fits and (len(fits) == 1 or fits[0][0] > fits[1][0])
        xy = fits[0][1]
        # Mode 6 holds the references high and leaves the timing sweep running.
        calibration = []
        for t in times:
            v = integrate(t, exposure)
            v[:16] = v[32:] = 1
            calibration.append(sample(capture(v), xy))
        ref = pulse_reference(np.array(calibration))
        measured = trace(frames, xy, 100, calibration=ref)
        err = [
            float(delta(f.start - t, 100 * MOD))
            for f, t in zip(measured, times, strict=True)
            if f
        ]
        assert err and all(f.board == bank + 1 for f in measured if f)
        hidden = frames[0].copy()
        x, y = np.rint(xy[32]).astype(int)
        hidden[y - 4 : y + 5, x - 4 : x + 5] = 40
        assert trace([hidden], xy, 100, calibration=ref) == [None]
        rows.append(
            {
                "bank": bank,
                "yaw": yaw,
                "pitch": pitch,
                "fps": fps,
                "exposure_us": exposure,
                "frames": len(times),
                "decoded": len(err),
                "p95_us": float(np.percentile(np.abs(err), 95)),
                "bias_us": float(np.mean(err)),
                "hidden_anchor_rejected": True,
            }
        )
    return rows


def engineering():
    """Evaluate board-level limits. All values here are model inputs, not measurements."""
    # MBI5124 nominal 1.23 V reference and 15x current gain. Assume zero
    # GPIO sink voltage, a conservative setting for the boosted channels.
    low = 1.23 * 15 / 15
    coarse = low + 1.23 * 15 / 3.3
    fine = low + 1.23 * 15 / 2.2
    loads = {
        "default_red": 16 * low + fine + 5 * low,
        "both_max": 2 * (16 * coarse + fine + 6 * low),
        "checker_max": 2 * (8 * coarse + 8 * fine + 3 * low),
        "all_limited": 76 * low,
    }
    # Two 120 ohm ends per pair. Reserve 85 mA for logic and driver ICs
    # as a design assumption. Charging gets only the remaining input current.
    rail = 0.8 * (1 + 150 / 47)
    termination = 2 * rail / 60 * 1000

    def usb(load, chained):
        return (load + 85 + (termination if chained else 0)) * rail / (4.1 * 0.85)

    # Rephase every 10 ms. Sweep independent clock extremes, all positions
    # and both 10 m chain segments. The near board can be close to the source.
    # Includes driver+receiver (3..60 ns envelope), ~5.3 ns/m and 2–3
    # synchronizer cycles plus one WAIT cycle. Optical driver delay is separate.
    worst = 0
    lead_margin = 1e6
    for clocks in product((-33, 33), repeat=3):
        cycles = 1e3 / (80 * (1 + np.array(clocks) * 1e-6))
        for first, second, delay1, delay2 in product(
            (0, 10), (0, 10), (3, 60), (3, 60)
        ):
            propagation = np.array(
                [0, 5.3 * first + delay1, 5.3 * (first + second) + delay2]
            )
            for n, m in product((3, 4), repeat=2):
                start = propagation + cycles * [0, n, m]
                # All slots interpolate linearly between these endpoints.
                worst = max(worst, np.ptp(start), np.ptp(start + cycles * 800000))
                lead_margin = min(
                    lead_margin,
                    cycles[0] * 800000 - max(cycles[1:] * 799890) - np.ptp(start),
                )
    assert lead_margin > 0 and worst < 1000
    return {
        "rail_v": rail,
        "nominal_led_mA": loads,
        "estimated_usb_mA": {
            "solo_default": usb(loads["default_red"], False),
            "leader_both_max": usb(loads["both_max"], True),
            "solo_checker_max": usb(loads["checker_max"], False),
        },
        "clock_ppm_per_board": 33,
        "worst_latch_skew_ns": float(worst),
        "minimum_early_wait_ns": float(lead_margin),
    }


if __name__ == "__main__":
    data = {
        "timing": timing(),
        "imaging": imaging(),
        "stress": stressed_images(),
        "engineering": engineering(),
        "faults": faults(),
    }
    print(json.dumps(data, indent=2))
