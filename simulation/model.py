"""Independent, piecewise-constant global shutter and image model."""

import cv2
import numpy as np
from optisync.optics import layout


def integrate(t, exposure, slot=100, board=1):
    if not 0 < exposure < 16 * slot:
        raise ValueError("a complete sweep cannot resolve timing")
    state = np.zeros(38)
    end = t + exposure
    for tick in range(int(t // slot), int(end // slot) + 1):
        overlap = min(end, (tick + 1) * slot) - max(t, tick * slot)
        n = tick // 16 & 65535
        code = n ^ (n // 2)
        for i in range(16):
            if (code >> i) & 1:
                state[i] += overlap / exposure
        state[16 + tick % 16] += overlap / slot
    state[32:36] = 1
    state[36:] = board & 1, (board >> 1) & 1
    return state


def project(bank, distance=2800, yaw=0, pitch=0, roll=0, center=(240, 160), focal=5924):
    xyz = np.column_stack((layout(bank) - [75, 35], np.zeros(38)))
    for axis, angle in zip(np.eye(3)[[1, 0, 2]], (yaw, pitch, roll)):
        xyz = xyz @ cv2.Rodrigues(axis * np.deg2rad(angle))[0].T
    return xyz[:, :2] * focal / (distance + xyz[:, 2:]) + center


def image(points, levels, rng, shape=(320, 480), sigma=1.15, gain=155, noise=1):
    # Independently blurred point sources, linear sensor, black level, Mono8 clip.
    frame = rng.normal(12, noise, shape).astype(np.float32)
    for (x, y), value in zip(points, levels, strict=True):
        if value == 0:
            continue
        r = int(np.ceil(4 * sigma))
        i, j = int(x), int(y)
        if i < r or j < r or i + r >= shape[1] or j + r >= shape[0]:
            continue
        v, u = np.mgrid[j - r : j + r + 1, i - r : i + r + 1]
        frame[j - r : j + r + 1, i - r : i + r + 1] += (
            value * gain * np.exp(-((u - x) ** 2 + (v - y) ** 2) / (2 * sigma**2))
        )
    return np.clip(frame, 0, 255).astype(np.uint8)
