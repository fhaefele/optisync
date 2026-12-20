"""OptiSync console and recorder-independent analysis commands."""

import argparse
import json
from dataclasses import asdict, replace
from itertools import chain, islice
from pathlib import Path

import cv2
import numpy as np

from .audio import map_samples, read_din
from .optics import MOD, SLOTS, Exposure, compare, decode
from .vision import locate, pulse_reference, sample


def images(path, dataset):
    if path.suffix == ".npy":
        yield from np.load(path, mmap_mode="r")
    elif path.suffix in (".h5", ".hdf5"):
        import h5py

        with h5py.File(path) as f:
            yield from f[dataset]
    else:
        cap = cv2.VideoCapture(str(path))
        try:
            if not cap.isOpened():
                raise ValueError(f"cannot open {path}")
            while True:
                ok, image = cap.read()
                if not ok:
                    break
                yield cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
        finally:
            cap.release()


def read(path):
    data = json.loads(path.read_text())
    frames = [Exposure(**row) if row else None for row in data["frames"]]
    return data, frames


def extract(args):
    src = iter(images(args.path, args.dataset))
    first = list(islice(src, args.search))
    if not first or first[0].ndim != 2 or first[0].dtype != np.uint8:
        raise ValueError("use Mono8 frames or a supported video")
    bank = int(args.bank == "ir")
    if args.pulsed and (
        not args.calibrate or not 5 <= args.calibrate / args.slot <= 10
    ):
        raise ValueError("--pulsed needs --calibrate with a 5–10 slot exposure")
    if args.calibrate and not args.points:
        raise ValueError("supply registered points from a normal run to calibrate")
    if args.points:
        points = np.loadtxt(args.points, delimiter=",")
    else:
        fits = locate(first, bank, args.roi)
        if not fits or (len(fits) > 1 and fits[0][0] == fits[1][0]):
            raise ValueError("no unique target, specify --roi or --points")
        points = fits[0][1]
    if args.save_points:
        np.savetxt(args.save_points, points, delimiter=",", fmt="%.6f")
    if points.shape != (38, 2):
        raise ValueError("expected 38 x,y centers in driver order")
    raw = np.stack([sample(im, points) for im in chain(first, src)])
    if args.calibrate:
        # Individual or all-on captures, same camera exposure and group currents.
        if args.calibrate <= 0:
            raise ValueError("use a positive exposure")
        if args.pulsed:
            high = pulse_reference(raw)
        else:
            high = np.max(raw, axis=0)
            high[16:32] *= args.slot / args.calibrate
        if not np.isfinite(raw).all() or np.min(high) < 10:
            raise ValueError(
                "clipped or underexposed calibration, change exposure or gain"
            )
        return {
            "hardware": args.hardware,
            "version": 1,
            "firmware": args.firmware or ("0.2" if args.hardware == "B" else "0.1"),
            "board": args.board,
            "bank": args.bank,
            "slot": args.slot,
            "exposure_us": args.calibrate,
            "levels": high.tolist(),
            "delay_us": args.delay,
            "clock_ppm": args.ppm,
        }
    cal = None
    if args.calibration:
        cal = json.loads(args.calibration.read_text())
        if (cal["bank"], cal["slot"], cal["hardware"], cal["version"]) != (
            args.bank,
            args.slot,
            args.hardware,
            1,
        ):
            raise ValueError("mismatched calibration")
        high = np.array(cal["levels"])
        if high.shape != (38,) or not np.isfinite(high).all() or high.min() < 10:
            raise ValueError("invalid calibration")
    else:
        from .vision import estimate

        high = estimate(raw)
    phase = -(args.slot / 2) if args.stagger and bank else 0
    frames = []
    for row in raw:
        frame = decode(row / high, args.slot, phase) if np.min(high) >= 10 else None
        if frame and cal:
            if (
                frame.board != cal["board"]
                or abs(frame.duration - cal["exposure_us"]) > 0.2 * args.slot
            ):
                frame = None
            else:
                frame = replace(
                    frame, start=(frame.start - cal["delay_us"]) % (MOD * args.slot)
                )
        frames.append(asdict(frame) if frame else None)
    return {
        "slot": args.slot,
        "bank": args.bank,
        "points": points.tolist(),
        "calibration": cal,
        "frames": frames,
    }


def analyze(a):
    if a.action == "trace":
        return extract(a)
    if a.action == "compare":
        da, fa = read(a.first)
        db, fb = read(a.second)
        if da["slot"] != db["slot"]:
            raise ValueError("profile mismatch")
        result = compare(fa, fb, a.fps, da["slot"], a.tolerance, a.bound)
        if da.get("calibration") and db.get("calibration"):
            scale = 1 + da["calibration"]["clock_ppm"] * 1e-6
            if scale <= 0:
                raise ValueError("invalid measured clock correction")
            for key in [
                "start_offset_us",
                "midpoint_offset_us",
                "jitter_us",
                "p95_abs_us",
            ]:
                if key in result:
                    result[key] /= scale
        if result["verdict"] == "pass":
            reason = None
            if not da.get("calibration") or not db.get("calibration"):
                reason = "uncalibrated gains"
            elif da["calibration"]["clock_ppm"] != db["calibration"]["clock_ppm"]:
                reason = "different leader clock corrections"
            elif not a.common_run:
                reason = "unconfirmed common run and lock"
            if reason:
                result.update(verdict="inconclusive", ambiguity=reason)
        return result
    rate, markers = read_din(a.path, a.channel, a.bit)
    if a.trace:
        if not a.fps:
            raise ValueError("supply --fps for sample mapping")
        data, frames = read(a.trace)
        return {
            "run": markers[0].run if markers else None,
            "frames": map_samples(frames, markers, a.fps, rate, data["slot"], a.delay),
            "rate": rate,
            "analog_delay_us": a.delay,
        }
    return {"rate": rate, "markers": [asdict(m) for m in markers]}


def main():
    parser = argparse.ArgumentParser(prog="optisync")
    sub = parser.add_subparsers(dest="action", required=True)
    t = sub.add_parser("trace", help="extract Mono8 video or derive a flat field")
    t.add_argument("path", type=Path)
    t.add_argument("--dataset", default="frames")
    t.add_argument("--bank", choices=["red", "ir"], default="red")
    t.add_argument("--slot", type=int, choices=SLOTS, default=100)
    t.add_argument("--search", type=int, default=24)
    t.add_argument("--roi", type=int, nargs=4, metavar=("X", "Y", "W", "H"))
    t.add_argument("--points", type=Path)
    t.add_argument("--save-points", type=Path)
    t.add_argument("--stagger", action="store_true")
    g = t.add_mutually_exclusive_group()
    g.add_argument("--calibration", type=Path)
    g.add_argument("--calibrate", type=float, metavar="EXPOSURE_US")
    t.add_argument("--pulsed", action="store_true", help="calibrate from mode 6")
    t.add_argument("--board", type=int, choices=[1, 2, 3], default=1)
    t.add_argument("--hardware", choices=("A", "B"), default="B")
    t.add_argument("--firmware")
    t.add_argument("--delay", type=float, default=0)
    t.add_argument("--ppm", type=float, default=0)
    c = sub.add_parser("compare", help="compare corresponding saved frames")
    c.add_argument("first", type=Path)
    c.add_argument("second", type=Path)
    c.add_argument("--fps", type=float, required=True)
    c.add_argument(
        "--bound", type=float, help="independent upper bound on offset in us"
    )
    c.add_argument("--common-run", action="store_true")
    c.add_argument("--tolerance", type=float, default=50)
    d = sub.add_parser("audio", help="read DIN from unmodified PCM16 WAV")
    d.add_argument("path", type=Path)
    d.add_argument("--channel", type=int, default=0)
    d.add_argument("--bit", type=int, default=0)
    d.add_argument("--delay", type=float, default=0, help="measured analog lag in us")
    d.add_argument("--trace", type=Path)
    d.add_argument("--fps", type=float)
    u = sub.add_parser("usb", help="send one configuration or diagnostic command")
    u.add_argument("port")
    u.add_argument("command", nargs="+")
    a = parser.parse_args()
    if a.action == "usb":
        import serial

        with serial.Serial(a.port, 115200, timeout=2) as port:
            port.write((" ".join(a.command) + "\n").encode("ascii"))
            reply = port.readline().decode().strip()
            if not reply or reply.startswith("ERR"):
                parser.error(reply or "board timeout")
            print(reply)
        return
    try:
        result = analyze(a)
    except (ValueError, OSError, KeyError, cv2.error) as error:
        print(json.dumps({"verdict": "inconclusive", "reason": str(error)}))
        raise SystemExit(2)
    print(json.dumps(result, allow_nan=False))


if __name__ == "__main__":
    main()
