import csv
import unittest
from pathlib import Path
from zipfile import ZipFile

from tools.assembly import check_connector_drills
from tools.pcb import (
    Footprint,
    Pad,
    check_drills,
    excellon,
    hole,
    pad_geometry,
    parse,
    read_board,
)


def drill_file(*operations):
    return "\n".join(
        ("M48", "METRIC", "T1C0.600", "%", "G90", "T1", *operations, "M30")
    )


class Geometry(unittest.TestCase):
    def test_local_center_and_absolute_pad_angle(self):
        pad = parse(
            '(pad "SH" thru_hole oval (at 1 -2 90) (size 1 2) (drill oval 0.6 1.4))'
        )
        actual = pad_geometry(pad, (8, 10, 90))
        self.assertEqual(
            (actual.x, actual.y, actual.width, actual.height), (6, 9, 2, 1)
        )
        self.assertEqual(actual.drill, hole(0.6, (5.6, 9), (6.4, 9)))
        self.assertEqual(
            list(excellon(drill_file("X6.4Y-9.0G85X5.6Y-9.0"))), [actual.drill]
        )

    def test_unsupported_geometry_fails_closed(self):
        with self.assertRaisesRegex(ValueError, "angle"):
            pad_geometry(parse('(pad "1" smd rect (at 0 0 45) (size 1 2))'), (0, 0, 0))
        for bad in ("G91", "INCH", "T9", "X1Y2"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                list(excellon(drill_file(bad)))

    def test_via_near_smd_corner(self):
        pad = Pad("1", 0, 0, 1, 1, "smd", None)
        parts = {"Q1": Footprint("C1", "test", (0, 0, 0), [pad])}
        data = {"PTH": drill_file("X0.75Y-0.75"), "NPTH": drill_file()}
        via = hole(0.6, (0.75, 0.75), (0.75, 0.75))
        with self.assertRaisesRegex(ValueError, "Q1.1: via"):
            check_drills(parts, [via], data)


class PublishedBoard(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.parts, cls.vias = read_board(Path("board/OptiSync.kicad_pcb"))
        with ZipFile("order/Rev-B/OptiSync-B-Gerbers.zip") as archive:
            cls.files = {
                side: archive.read(f"OptiSync-{side}.drl").decode()
                for side in ("PTH", "NPTH")
            }

    def test_all_drills_match(self):
        result = check_drills(self.parts, self.vias, self.files)
        with Path("order/Rev-B/CPL.csv").open() as stream:
            placements = {r["Designator"]: r for r in csv.DictReader(stream)}
        check_connector_drills(result, placements)
        self.assertEqual(
            sum(n for h, n in result["PTH"].items() if h.start != h.end), 4
        )

    def test_reject_duplicate_and_wrong_slot_length(self):
        plated = self.files["PTH"]
        slot = next(line for line in plated.splitlines() if "G85" in line)
        for replacement in (slot + "\n" + slot, "X68.675Y-93.26G85X68.675Y-94.16"):
            with (
                self.subTest(replacement=replacement),
                self.assertRaisesRegex(ValueError, "PTH drill mismatch"),
            ):
                check_drills(
                    self.parts, self.vias, {"PTH": plated.replace(slot, replacement)}
                )
