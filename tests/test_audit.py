import copy
import io
import unittest
from zipfile import ZipFile

from tools import assembly
from tools.audit import (
    BOARD,
    ORDER,
    PAD_LIMITS,
    SUPPLIER_PADS,
    check_assembly,
    check_layout,
    check_plots,
    check_stock,
    check_supplier,
    easyeda_pads,
    rows,
)
from tools.pcb import children, geometry, parse


def supplier(*pins):
    """Make EasyEDA records from offsets in mm, using a nonzero origin."""
    package = {
        "head": {"x": 20, "y": 10},
        "shape": [
            f"PAD~RECT~{20 + x / 0.254}~{10 + y / 0.254}~1~1~1~~{n}" for n, x, y in pins
        ],
    }
    return list(easyeda_pads(package))


class AssemblyAudit(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.board = parse(BOARD.read_text())
        cls.parts, _ = geometry(cls.board)
        cls.bom = rows(ORDER / "BOM.csv")
        cls.cpl = rows(ORDER / "CPL.csv")
        cls.groups, cls.placements = check_assembly(cls.parts, cls.bom, cls.cpl)

    def test_layout_and_local_model_links(self):
        check_layout(self.board, BOARD.parent)
        with self.assertRaisesRegex(ValueError, "missing model"):
            check_layout(self.board, BOARD.parent, BOARD.parent / "missing-library")

    def test_missing_stripe_and_hidden_reference(self):
        stripes = list(children(self.board, "gr_line"))
        with self.assertRaisesRegex(ValueError, "cathode stripe"):
            check_layout(
                [node for node in self.board if node not in stripes], BOARD.parent
            )
        led = next(
            fp
            for fp in children(self.board, "footprint")
            if next(children(fp, "property"))[2] == "D1"
        )
        modified = copy.deepcopy(led)
        board = [node if node is not led else modified for node in self.board]
        next(children(modified, "property")).append(["hide", "yes"])
        with self.assertRaisesRegex(ValueError, "D1: reference"):
            check_layout(board, BOARD.parent)
        modified = copy.deepcopy(led)
        pad = next(children(modified, "pad"))
        next(children(pad, "net"))[1] = "/IR0"
        with self.assertRaisesRegex(ValueError, "D1: expected RED0"):
            check_layout(
                [node if node is not led else modified for node in self.board],
                BOARD.parent,
            )

    def test_reviewed_supplier_measurements(self):
        self.assertEqual(SUPPLIER_PADS.keys(), PAD_LIMITS.keys())
        for code, pads in SUPPLIER_PADS.items():
            for ref in self.groups[code]:
                with self.subTest(ref=ref):
                    check_supplier(self.parts[ref], self.placements[ref], pads)

    def test_published_order(self):
        self.assertEqual(len(self.groups), 41)
        self.assertEqual(len(self.placements), 189)
        self.assertEqual(set(self.groups["C709673"]), {"J6", "J7"})

    def test_reject_incomplete_or_incorrect_bom(self):
        first, *rest = self.bom
        for changes in (
            {"Quantity": "0"},
            {"Manufacturer": "wrong"},
            {"Footprint": "wrong"},
        ):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                check_assembly(self.parts, [first | changes, *rest], self.cpl)
        for bom in (rest, [first, *self.bom]):
            with self.assertRaises(ValueError):
                check_assembly(self.parts, bom, self.cpl)

    def test_reject_stale_or_duplicate_placement(self):
        first, *rest = self.cpl
        for changes in (
            {"Mid Y": "0.0000mm"},
            {"Rotation": "45"},
            {"Layer": "Bottom"},
            {"Designator": rest[0]["Designator"]},
        ):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                check_assembly(self.parts, self.bom, [first | changes, *rest])
        with self.assertRaisesRegex(ValueError, "missing placements"):
            check_assembly(self.parts, self.bom, rest)

    def test_rotated_diode_rejects_reversed_polarity_and_offset(self):
        part, row = self.parts["D80"], self.placements["D80"]
        package = supplier((1, -0.35, 0), (2, 0.35, 0))
        check_supplier(part, row, package)
        for changes in ({"Rotation": "270"}, {"Mid X": "108mm"}):
            with (
                self.subTest(changes=changes),
                self.assertRaisesRegex(ValueError, "offset"),
            ):
                check_supplier(part, row | changes, package)

    def test_bnc_stakes_are_matched_individually(self):
        part, row = self.parts["J6"], self.placements["J6"]
        pins = [(1, 0, 2.525), (2, -2.5, 2.525), (3, 5.05, -2.525), (4, -5.05, -2.525)]
        check_supplier(part, row, supplier(*pins))
        for bad in (pins[:-1], [*pins[:-1], pins[2]], pins + [pins[0]]):
            with self.assertRaises(ValueError):
                check_supplier(part, row, supplier(*bad))

    def test_published_quantities_and_allowances(self):
        costs = rows(assembly.SOURCE / "Component-costs-USD.csv")
        coverage = check_stock(self.groups, assembly.CATALOG, costs)
        self.assertEqual(set(coverage), {3, 5, 10})
        self.assertEqual(assembly.budget_quantity(0, (5, 4)), 0)
        self.assertEqual(assembly.budget_quantity(1, (20, 10)), 20)
        self.assertEqual(assembly.budget_quantity(10, (5, 4)), 14)

    def test_stock_includes_lot_loss_and_detects_part_changes(self):
        costs = rows(assembly.SOURCE / "Component-costs-USD.csv")
        code = "C112971"  # One crystal per board, plus four per lot.
        for change, reason in (
            ({"stock": 10}, "needs 14"),
            ({"preferred": True}, "changed preferred"),
            ({"model": "other"}, "changed model"),
        ):
            snapshot = assembly.CATALOG | {code: assembly.CATALOG[code] | change}
            with (
                self.subTest(change=change),
                self.assertRaisesRegex(ValueError, reason),
            ):
                check_stock(self.groups, snapshot, costs)

    def test_incomplete_duplicate_and_stale_cost_rows(self):
        first, *rest = rows(assembly.SOURCE / "Component-costs-USD.csv")
        for costs in (
            rest,
            [first, first, *rest],
            [first | {"Budget quantity per lot": "0"}, *rest],
        ):
            with self.assertRaises(ValueError):
                check_stock(self.groups, assembly.CATALOG, costs)


def plots(*members):
    buf = io.BytesIO()
    with ZipFile(buf, "w") as archive:
        archive.writestr("OptiSync-F_Paste.gtp", b"%TO.C,D1*%\n")
        for name, data in members:
            archive.writestr(name, data)
    return ZipFile(buf)


class ReviewComparison(unittest.TestCase):
    def test_only_dates_are_ignored(self):
        text = (
            b"%TF.CreationDate,2026-12-21T13:51:10+01:00*%\n"
            b"G04 Created by KiCad (PCBNEW 10.0.5) date 2026-12-21 13:51:10*\n"
            b"; DRILL file KiCad 10.0.5 date 2026-12-21T13:51:10\n"
            b"; #@! TF.CreationDate,2026-12-21T13:51:10+01:00\n"
            b'    "CreationDate": "2026-12-21T13:51:10+01:00"\n'
            b"X1.000Y-2.000\n"
        )
        with plots(("layer", text)) as ref:
            with plots(("layer", text.replace(b"2026", b"2027"))) as actual:
                check_plots(actual, ref, {"D1", "J2"})
            for old, new in ((b"10.0.5", b"10.0.6"), (b"X1", b"X2")):
                with (
                    plots(("layer", text.replace(old, new))) as actual,
                    self.assertRaisesRegex(ValueError, "changed plots: layer"),
                ):
                    check_plots(actual, ref, {"D1"})

    def test_missing_layer_and_paste_reference(self):
        with plots(("layer", b"M02*")) as ref, plots() as actual:
            with self.assertRaisesRegex(ValueError, "file set"):
                check_plots(actual, ref, {"D1"})
            with self.assertRaisesRegex(ValueError, "paste reference"):
                check_plots(ref, ref, {"D1", "D2"})
