"""Decode sampled OptiSync DIN edges and relate optical time to sample index."""

import binascii
import itertools
import struct
import wave
from dataclasses import dataclass

import numpy as np

from .optics import MOD, SLOTS, delta


@dataclass(frozen=True)
class Marker:
    sample: int
    run: str
    epoch: int
    slot: int
    inverted: bool


def packets(samples, rate):
    """Scan both polarities. Report the first observed active sample."""
    stream = np.asarray(samples, dtype=bool)
    if rate < 150000 or stream.ndim != 1:
        raise ValueError("use a 1D DIN recording at 150 kHz or faster")
    unit = rate / 1e6
    edges = np.flatnonzero(stream[1:] != stream[:-1]) + 1
    # A Manchester symbol spans 40 us. Only the preamble remains high for 80 us.
    for k in np.flatnonzero(abs(np.diff(edges) - unit * 80) < 1.5):
        edge = int(edges[k])
        if k and edge - edges[k - 1] < unit * 200:
            continue
        times = np.arange(256) * 20 + 130
        indices = edge + np.floor(times * unit).astype(int)
        if indices[-1] >= len(stream):
            break
        halves = stream[indices] == stream[edge]
        if np.any(halves[::2] == halves[1::2]):
            continue
        raw = np.packbits(halves[1::2], bitorder="little").tobytes()
        magic, flags, token, epoch = struct.unpack("<BBQI", raw[:14])
        check = binascii.crc_hqx(raw[:14], 65535)
        if (
            magic != 0x4F
            or not 16 <= flags <= 20
            or not token
            or check != int.from_bytes(raw[14:], "big")
        ):
            continue
        yield Marker(
            edge, f"{token:016x}", epoch, SLOTS[flags - 16], not bool(stream[edge])
        )


def read_din(path, channel=0, bit=0):
    """16-bit interleaved PCM, zero-based channel and bit."""
    with wave.open(str(path), "rb") as wav:
        if (
            wav.getsampwidth() != 2
            or not 0 <= channel < wav.getnchannels()
            or not 0 <= bit < 16
        ):
            raise ValueError("expected PCM16, valid channel and bit")
        rate = wav.getframerate()
        data = np.frombuffer(wav.readframes(wav.getnframes()), dtype="<u2").reshape(
            -1, wav.getnchannels()
        )
        return rate, list(packets((data[:, channel] >> bit) & 1, rate))


def map_samples(trace, anchors, fps, rate, slot, analog_delay_us=0):
    """Map only if exactly one wrap places the complete optical clip inside this run."""
    if (
        len(anchors) < 2
        or len({(a.run, a.slot, a.inverted) for a in anchors}) != 1
        or anchors[0].slot != slot
    ):
        raise ValueError(
            "need a single matching run with at least two valid DIN packets"
        )
    x = np.asarray([a.epoch * 10000 for a in anchors], dtype=float)
    y = np.asarray([a.sample for a in anchors])
    if np.any(np.diff(x) <= 0) or np.any(
        abs(np.diff(y) - np.diff(x) * rate / 1e6) > 2 + np.diff(y) * 0.001
    ):
        raise ValueError("inconsistent sample or packet timing")
    valid = [(i, f.start) for i, f in enumerate(trace) if f]
    if not valid or fps <= 0:
        raise ValueError("no optical timing")
    period = MOD * slot
    times = [valid[0][1]]
    for (i, t), (j, u) in itertools.pairwise(valid):
        expected = (j - i) * 1e6 / fps
        if expected >= period / 2:
            raise ValueError("gap too long to resolve wraps")
        diff = float(delta(u - t - expected, period))
        if abs(diff) > 0.45e6 / fps:
            raise ValueError("frame discontinuity")
        times.append(times[-1] + expected + diff)
    lo = int(np.ceil((x[0] - times[0]) / period))
    hi = int(np.floor((x[-1] - times[-1]) / period))
    if lo != hi:
        raise ValueError("no unique wrap inside audio markers")
    samples = (
        np.interp(np.asarray(times) + lo * period, x, y) + analog_delay_us * rate / 1e6
    )
    return [{"frame": i, "sample": float(s)} for (i, _), s in zip(valid, samples)]
