import csv
import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
from optisync.audio import map_samples, packets
from optisync.optics import MOD, SLOTS, compare, decode, delta, layout
from optisync.vision import locate, pulse_reference, trace

from simulation.model import image, integrate, project
from simulation.qualify import engineering, faults, stressed_images


class Target(unittest.TestCase):
    def test_review_checksums(self):
        review = Path("prototype")
        for line in (review / "SHA256SUMS").read_text().splitlines():
            expected, name = line.split(maxsplit=1)
            with self.subTest(file=name), (review / name).open("rb") as stream:
                self.assertEqual(
                    hashlib.file_digest(stream, "sha256").hexdigest(), expected
                )

    def test_published_order_files(self):
        order = Path("order/Rev-B")
        reviewed = {
            "OptiSync-B-Gerbers.zip": Path("prototype/OptiSync-B-review.zip"),
            "BOM.csv": Path("board/manufacturing/BOM.csv"),
            "CPL.csv": Path("board/manufacturing/CPL.csv"),
        }
        self.assertCountEqual([p.name for p in order.iterdir()], reviewed.keys())
        for name, source in reviewed.items():
            with self.subTest(file=name):
                self.assertTrue((order / name).read_bytes() == source.read_bytes())

    def test_assembly_options(self):
        source = Path("board/manufacturing")

        def read(name):
            with (source / name).open() as stream:
                return list(csv.DictReader(stream))

        all_refs = {r["Designator"] for r in read("CPL.csv")}
        jacks = {"J4", "J5", "J6", "J7"}
        sliders = {"SW1", "SW7"}
        for folder, skip in {
            "": set(),
            "hand-jacks": jacks,
            "hand-sliders": sliders,
            "hand-all-seven": jacks | sliders | {"J2"},
        }.items():
            bom = read(Path(folder) / "BOM.csv")
            cpl = read(Path(folder) / "CPL.csv")
            refs = []
            for row in bom:
                names = row["Designator"].split(",")
                self.assertEqual(len(names), int(row["Quantity"]))
                refs.extend(names)
            self.assertCountEqual(refs, all_refs - skip)
            self.assertCountEqual(refs, [r["Designator"] for r in cpl])
            self.assertTrue(all(r["Layer"] == "Top" for r in cpl))

        costs = read("Component-costs-USD.csv")
        for row in read("Estimate-USD.csv"):
            if row["Variant"] != "complete":
                continue
            batch = [r for r in costs if r["Boards"] == row["Boards"]]
            self.assertEqual(
                sum(int(r["Used per lot"]) for r in batch),
                len(all_refs) * int(row["Boards"]),
            )
            self.assertEqual(
                sum(float(r["Feeder per lot"]) > 0 for r in batch),
                int(row["Extended SMT types"]),
            )
            self.assertAlmostEqual(
                sum(float(r["Parts per lot"]) for r in batch) / int(row["Boards"]),
                float(row["Installed parts each"]) + float(row["Extra parts each"]),
                delta=0.00011,
            )

    def test_pulse_calibration(self):
        for row in stressed_images():
            self.assertGreaterEqual(row["decoded"] / row["frames"], 0.99)
            self.assertLess(row["p95_us"], 50)
            self.assertLess(abs(row["bias_us"]), 10)
        for readings in (np.ones((32, 38)) * 100, np.full((32, 38), np.nan)):
            with self.assertRaises(ValueError):
                pulse_reference(readings)
        s = integrate(0, 500)
        s[26] = 0.08
        self.assertAlmostEqual(decode(s).start, 0)
        s[26] = 0.5
        self.assertIsNone(decode(s))

    def test_chain_budget(self):
        model = engineering()
        self.assertLess(model["worst_latch_skew_ns"], 1000)
        self.assertGreater(model["minimum_early_wait_ns"], 0)
        self.assertLess(max(model["estimated_usb_mA"].values()), 450)

    def test_positions(self):
        with Path("board/manufacturing/CPL.csv").open() as stream:
            parts = {r["Designator"]: r for r in csv.DictReader(stream)}
        self.assertEqual(len(parts), 189)
        for bank in (0, 1):
            for i, (x, y) in enumerate(layout(bank)):
                part = parts[f"D{1 + i + bank * 38}"]
                self.assertEqual(float(part["Mid X"][:-2]), x)
                self.assertEqual(-float(part["Mid Y"][:-2]), y)

    def test_wrapping(self):
        for slot in SLOTS:
            for t in np.arange(-18, 18, 0.25) * slot:
                for duration in [slot, slot * 5, slot * 10]:
                    f = decode(integrate(t, duration, slot, 3), slot)
                    self.assertIsNotNone(f)
                    self.assertAlmostEqual(delta(f.start - t, MOD * slot), 0)
                    self.assertEqual(f.duration, duration)
                    self.assertEqual(f.board, 3)

    def test_no_evidence(self):
        self.assertIsNone(decode(integrate(20, 50)))
        self.assertIsNone(decode(integrate(30, 1550)))
        self.assertIsNone(decode(np.ones(38)))
        for i in range(38):
            levels = integrate(0, 500)
            levels[i] = np.nan
            self.assertIsNone(decode(levels))
        ref = [decode(integrate(i * 1000, 500)) for i in range(30)]
        self.assertEqual(compare(ref, ref, 1000)["verdict"], "inconclusive")
        self.assertNotIn("pass", faults().values())

    def test_separate_targets(self):
        rng = np.random.default_rng(411)
        frames = []
        for t in np.arange(24) * 1000 + 323:
            frame = np.hstack(
                [
                    image(project(b, roll=178 * b), integrate(t, 500, board=b + 1), rng)
                    for b in [0, 1]
                ]
            )
            frames.append(frame)
        for bank in (0, 1):
            fits = locate(frames[:16], bank, (480 * bank, 0, 480, 320))
            self.assertTrue(fits)
            result = trace(frames, fits[0][1], 100)
            self.assertTrue(all(x and x.board == bank + 1 for x in result))
            self.assertLess(
                max(abs(x.start - i * 1000 - 323) for i, x in enumerate(result)), 10
            )

    def test_firmware_packets_and_mapping(self):
        with tempfile.TemporaryDirectory() as tmp:
            exe = Path(tmp) / "vectors"
            subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "ziglang",
                    "cc",
                    "-Wall",
                    "-Wextra",
                    "-Werror",
                    "-O2",
                    "-UNDEBUG",  # Zig defines NDEBUG at -O2. Keep the protocol assertions.
                    "-Ifirmware",
                    "firmware/protocol.c",
                    "tests/protocol_test.c",
                    "-o",
                    exe,
                ],
                check=True,
            )
            data = np.frombuffer(subprocess.check_output([exe]), dtype=np.uint8)
        rate = 375000
        din = data[np.floor(np.arange(45000) * 1e5 / rate).astype(int)]
        for stream in (din, 1 - din):
            markers = list(packets(stream[731:], rate))
            self.assertEqual([m.epoch for m in markers], list(range(1, 12)))
            self.assertEqual(markers[0].sample, 3750 - 731)
            self.assertEqual(markers[0].run, "0123456789abcdef")
            frames = [decode(integrate(i * 1000 + 10000, 500)) for i in range(60)]
            pairs = map_samples(frames, markers, 1000, rate, 100)
            self.assertAlmostEqual(pairs[-1]["sample"], 69000 * 0.375 - 731)
        bad = din.copy()
        bad[3750 + 200 : 3750 + 207] ^= 1
        self.assertNotIn(1, [m.epoch for m in packets(bad, rate)])

    def test_cli(self):
        rng = np.random.default_rng(455)
        points = project(0)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            np.savetxt(root / "xy", points, delimiter=",")
            np.save(root / "flat", [image(points, np.ones(38), rng, noise=0)])

            def run(*args):
                return subprocess.check_output(
                    [sys.executable, "-m", "optisync.cli", *args]
                )

            cal = run(
                "trace",
                root / "flat.npy",
                "--calibrate",
                "500",
                "--points",
                root / "xy",
            )
            self.assertEqual(json.loads(cal)["hardware"], "B")
            (root / "cal").write_bytes(cal)
            for i in [0, 1]:
                frames = []
                for t in np.arange(26) * 1000 + 317 + 12 * i:
                    levels = integrate(t, 500)
                    levels[16:32] /= 5
                    frames.append(image(points, levels, rng, noise=0.1))
                np.save(root / "clip", frames)
                (root / str(i)).write_bytes(
                    run(
                        "trace",
                        root / "clip.npy",
                        "--calibration",
                        root / "cal",
                        "--points",
                        root / "xy",
                    )
                )
            result = json.loads(
                run(
                    "compare",
                    root / "0",
                    root / "1",
                    "--fps",
                    "1000",
                    "--bound",
                    "2000",
                    "--common-run",
                )
            )
            self.assertEqual(result["verdict"], "pass", result)
            self.assertAlmostEqual(result["start_offset_us"], 12, delta=4)


if __name__ == "__main__":
    unittest.main()
