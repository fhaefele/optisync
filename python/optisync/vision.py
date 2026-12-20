"""Locate persistent anchors and sample registered LED spots from Mono8 frames."""

from itertools import combinations

import cv2
import numpy as np
from scipy.spatial import cKDTree

from .optics import decode, layout


def blobs(image, contrast):
    _, mask = cv2.threshold(
        image, int(np.median(image)) + contrast, 255, cv2.THRESH_BINARY
    )
    _n, _, stats, centers = cv2.connectedComponentsWithStats(mask)
    return centers[1:][(stats[1:, 4] >= 2) & (stats[1:, 4] <= 2000)].astype(np.float32)


def locate(frames, bank=0, roi=None, contrast=24):
    """Return possible grids sorted by support. Reject close competing fits downstream."""
    x, y, w, h = roi or (0, 0, *frames[0].shape[::-1])
    stack = np.asarray([im[y : y + h, x : x + w] for im in frames])
    stable = blobs(stack.min(0), contrast)
    spots = blobs(stack.max(0), contrast)
    if len(stable) < 5 or len(spots) < 12:
        return []
    if len(stable) > 40:
        raise ValueError("too much stationary clutter, select an ROI")
    # Include the four anchors even if the outboard ID spots extend the hull.
    hull = cv2.convexHull(stable)
    c = cv2.boundingRect(hull)
    boundary = np.array(
        [
            p
            for p in stable
            if cv2.pointPolygonTest(hull, tuple(map(float, p)), True)
            < 0.14 * min(c[2:])
        ]
    )
    tree = cKDTree(spots)
    anchor_tree = cKDTree(stable)
    template = layout(bank)
    fits = []
    for group in combinations(boundary, 4):
        corners = cv2.convexHull(np.float32(group)).reshape(-1, 2)
        if len(corners) != 4:
            continue
        if cv2.contourArea(corners) < 0.28 * cv2.contourArea(hull):
            continue
        for offset in range(4):
            dst = np.roll(corners, offset, axis=0)
            H = cv2.getPerspectiveTransform(template[32:36], dst)
            P = cv2.perspectiveTransform(template[None], H)[0]
            vx, vy = dst[1] - dst[0], dst[3] - dst[0]
            spacing = min(np.linalg.norm(vx) / 10, np.linalg.norm(vy) / 5)
            if (
                spacing < 4
                or np.linalg.norm(dst[0] + dst[2] - dst[1] - dst[3]) > spacing * 2
            ):
                continue
            tol = min(4, max(1.6, 0.24 * spacing))
            if min(anchor_tree.query(P[36:])[0]) > tol:
                continue
            dist, idx = tree.query(P)
            hit = dist < tol
            if len(set(idx[hit])) < 12:
                continue
            H, _ = cv2.findHomography(template[hit], spots[idx[hit]], 0)
            if H is not None:
                refined = cv2.perspectiveTransform(template[None], H)[0]
                fits.append((int(hit.sum()), refined + [x, y]))
    return sorted(fits, key=lambda p: -p[0])


def sample(image, points):
    """Average a 3x3 core after local background subtraction."""
    x, y = np.rint(points).astype(int).T
    if (
        min(x) < 3
        or min(y) < 3
        or max(x) + 3 >= image.shape[1]
        or max(y) + 3 >= image.shape[0]
    ):
        raise ValueError("target clipped")
    v, u = np.mgrid[-3:4, -3:4]
    samples = image[y[:, None, None] + v, x[:, None, None] + u].astype(float)
    core = samples[:, 2:5, 2:5]
    raw = core.mean((1, 2)) - np.median(samples[:, v * v + u * u >= 10], axis=1)
    raw[core.max((1, 2)) >= 254] = np.nan
    return raw


def trace(frames, points, slot, phase=0, calibration=None):
    raw = np.stack([sample(im, points) for im in frames])
    if calibration is None:
        calibration = estimate(raw)
    if not np.isfinite(calibration).all() or np.min(calibration) < 10:
        return [None] * len(raw)
    return [decode(row / calibration, slot, phase) for row in raw]


def estimate(raw):
    # Explicit reference at this exposure is preferable for short clips and
    # phase-locked sampling. Estimate missing highs only from other LEDs of
    # the same group, never replace missing readings with a zero bit.
    calibration = np.max(np.where(np.isfinite(raw), raw, -np.inf), axis=0)
    if not np.isfinite(calibration).all():
        return np.full(38, np.nan)
    for group in (slice(16), slice(16, 32), slice(32, None)):
        high = calibration[group]
        ref = np.percentile(high, 90)
        high[high < 0.7 * ref] = ref
    return calibration


def pulse_reference(raw):
    """Estimate a steady reference and one full pulse from a mode 6 clip."""
    if len(raw) < 24 or not np.isfinite(raw).all():
        raise ValueError("use at least 24 unclipped pulse calibration frames")
    high = np.median(raw, axis=0)
    sweep = raw[:, 16:32]
    # At 5–10 slots per exposure, many samples reach the full plateau.
    peak = np.percentile(sweep, 95, axis=0)
    lit = sweep >= 0.9 * peak
    if (
        np.any(peak < 10)
        or np.any(lit.sum(axis=0) < 3)
        or np.any((sweep < 0.1 * peak).sum(axis=0) < 3)
    ):
        raise ValueError("incomplete sweep calibration, check frame rate and exposure")
    high[16:32] = np.nanmedian(np.where(lit, sweep, np.nan), axis=0)
    return high
