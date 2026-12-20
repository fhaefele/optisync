"""Measure optical traces in units of one timing pulse, before unwrapping."""

from dataclasses import dataclass

import numpy as np

SLOTS = (10, 50, 100, 250, 500)
MOD = 16 * 65536


def layout(bank):
    """Output order: 16 Gray bits, 16 timing positions, 4 anchors, 2 ID bits."""
    grid = [
        (14.5 + 11 * i, 10 + 10 * j)
        for j in range(6)
        for i in range(12)
        if (i + j) % 2 == bank
    ]
    anchors = [grid[k] for k in (0, 5, 35, 30)]
    keys = [(4.5, 23 + 9 * bank), (145.5, 40 + 10 * bank)]
    return np.float32([p for p in grid if p not in anchors] + anchors + keys)


@dataclass(frozen=True)
class Exposure:
    start: float
    duration: float
    board: int
    residual: float

    @property
    def midpoint(self):
        return self.start + self.duration / 2


def gray_bits(counter):
    n = np.asarray(counter, dtype=np.int64) % 65536
    return ((n ^ (n >> 1))[..., None] >> np.arange(16)) & 1


def decode(levels, slot=100, phase=0):
    """Counter/reference units are full exposure. Fine units are full slot.

    Returns None on invalid evidence. Supply per-position calibration from
    the active gain and exposure. Times are µs modulo MOD * slot.
    """
    s = np.asarray(levels, dtype=float)
    if s.shape != (38,) or not np.isfinite(s).all() or slot <= 0:
        return None
    if np.min(s) < -0.18 or np.max(s) > 1.18 or np.min(s[32:36]) < 0.75:
        return None
    if np.min(abs(s[36:] - 0.5)) < 0.28:
        return None
    board = int(s[36] > 0.5) + 2 * int(s[37] > 0.5)
    if not board:
        return None
    bar = np.clip(s[16:32], 0, 1)
    # Circular interval with at most two partial slots. Estimate each end
    # separately so background noise does not accumulate over the sweep.
    lit = bar > 0.065
    # An isolated dim pixel cannot be a partial slot of the main run.
    # Preserve bright disjoint runs as errors and never join across a gap.
    isolated = lit & ~np.roll(lit, 1) & ~np.roll(lit, -1)
    lit[isolated & (bar < 0.10)] = False
    starts = np.flatnonzero(lit & ~np.roll(lit, 1))
    if len(starts) != 1 or lit.sum() >= 16:
        return None
    a = int(starts[0])
    count = int(lit.sum())
    if count == 1 and bar[a] < 0.90:
        return None  # short flash wholly inside one slot has unknown phase
    trail = np.roll(bar, -a)[:count]
    if np.any(trail[1:-1] < 0.8):
        return None
    begin = a + 1 - trail[0]
    end = a + count - 1 + trail[-1]
    if count == 1:
        begin, end = a, a + 1
    fraction = max(0, end - 16) / (end - begin)
    # Only one counter bit changes across a boundary, including the wrap.
    bits = s[:16]
    mid = int(np.dot(bits > 0.5, 1 << np.arange(16)))
    for shift in (1, 2, 4, 8):
        mid ^= mid >> shift
    candidates = np.array([mid - 1, mid])
    expected = (1 - fraction) * gray_bits(candidates) + fraction * gray_bits(
        candidates + 1
    )
    err = np.max(np.abs(expected - bits), axis=1)
    if (err < 0.22).sum() != 1:
        return None
    n = int(candidates[err.argmin()])
    return Exposure(
        ((n * 16 + begin) * slot - phase) % (MOD * slot),
        (end - begin) * slot,
        board,
        float(err.min()),
    )


def delta(x, period):
    return (np.asarray(x) + period / 2) % period - period / 2


def compare(first, second, fps, slot=100, tolerance=50, max_offset_us=None):
    """Compare corresponding indices only. Ambiguous absolute wraps need an anchor."""
    if fps <= 0 or slot <= 0:
        raise ValueError("positive fps and slot required")
    period = MOD * slot
    dt = 1e6 / fps
    result = {"verdict": "inconclusive", "frames": [len(first), len(second)]}
    offsets, centers, indices = [], [], []
    faults = []
    dropped, duplicates = [0, 0], [0, 0]
    for side, trace in enumerate((first, second)):
        prev = None
        for i, frame in enumerate(trace):
            if frame is None:
                continue
            if prev:
                j, old = prev
                expected = dt * (i - j)
                diff = float(delta(frame.start - old.start - expected, period))
                if old.board != frame.board or abs(diff) > dt * 0.45:
                    faults.append([side, i, round(diff, 3)])
                    skipped = round(diff / dt)
                    if abs(diff - skipped * dt) < 0.15 * dt:
                        if skipped > 0:
                            dropped[side] += skipped
                        elif skipped == -1 and i - j == 1:
                            duplicates[side] += 1
            prev = (i, frame)
    for i, (a, b) in enumerate(zip(first, second)):
        if a and b:
            indices.append(i)
            offsets.append(float(delta(b.start - a.start, period)))
            centers.append(float(delta(b.midpoint - a.midpoint, period)))
    coverage = len(offsets) / max(1, len(first), len(second))
    result.update(
        coverage=coverage,
        discontinuities=faults,
        probable_drops=dropped,
        probable_duplicates=duplicates,
        unreadable=[sum(f is None for f in t) for t in (first, second)],
    )
    if faults or len(first) != len(second):
        result["verdict"] = "fail"
    if len(indices) < 3:
        return result
    slope, intercept = np.polyfit(np.asarray(indices) * dt, offsets, 1)
    jitter = np.std(offsets - (slope * np.asarray(indices) * dt + intercept))
    result.update(
        start_offset_us=float(np.mean(offsets)),
        midpoint_offset_us=float(np.mean(centers)),
        jitter_us=float(jitter),
        drift_ppm=float(slope * 1e6),
        exposure_us=[
            float(np.median([f.duration for f in t if f])) for t in (first, second)
        ],
        p95_abs_us=float(np.percentile(np.abs(offsets), 95)),
    )
    if max_offset_us is None or not 0 <= max_offset_us < period / 2:
        result["ambiguity"] = "unresolved optical wraps"
    elif max(map(abs, offsets)) > tolerance:
        result["verdict"] = "fail"
    elif max(map(abs, offsets)) > max_offset_us:
        result["ambiguity"] = "observed deviation exceeds supplied alignment bound"
    elif (
        not faults
        and len(first) == len(second)
        and coverage >= 0.99
        and np.ptp(indices) * dt >= 16 * slot
    ):
        result["verdict"] = "pass"
    return result
