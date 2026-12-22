"""Audit the design exports before preparing the prototype quotation."""

import csv
import json
import re
import shutil
import sys
import xml.etree.ElementTree as ET
from collections import defaultdict
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

if __package__:
    from .pcb import check_drills, read_board
else:
    from pcb import check_drills, read_board

SOURCE = Path("board/manufacturing")
REVIEW = Path("build/review")
CATALOG = json.loads((SOURCE / "catalog.json").read_text())


def write(name, fields, rows):
    (SOURCE / name).parent.mkdir(exist_ok=True)
    with (SOURCE / name).open("w", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(fields)
        writer.writerows(rows)


JACKS = {"J4", "J5", "J6", "J7"}
SLIDERS = {"SW1", "SW7"}
HAND = {
    "hand-jacks": JACKS,
    "hand-sliders": SLIDERS,
    "hand-all-seven": JACKS | SLIDERS | {"J2"},
}


# Rotation to take the supplier library's top view to the KiCad footprint
# at zero degrees. Verify in the assembler's placement preview before release.
ANGLE = {
    "C256866": -90,  # MBI5124
    "C2693492": -90,  # GD25Q16E
    "C109322": -90,  # TPS63070
    "C2860896": -90,  # THVD1450
    "C7843": 180,  # level shifters
    "C15127": 180,  # AO3401A
    "C8545": 180,  # 2N7002
    "C173752": 180,  # JST PH side entry, pin 1 on the left
    "C53699807": 180,  # BXCONN pin 1 at lower right
    "C709673": 180,  # DOSIN supplier footprint opens toward the top
}


def check_interfaces(pins, components):
    # Keep the switched divider off the battery when the RP2040 is unpowered.
    # Check actual order codes since nominal capacitance alone misses DC bias.
    for ref, part in {"C22": "C19666", "C23": "C12891"}.items():
        assert components[ref][2] == part, ref
    for ref in ("C28", "C29", "C30"):
        assert components[ref] == components["C23"]
    for ref, signal in {
        "D77": "USB_N",
        "D78": "USB_P",
        "D80": "DOUT1",
        "D81": "DOUT2",
    }.items():
        assert components[ref][2] == "C53161160"
        assert (pins[ref, "1"], pins[ref, "2"]) == (signal, "GND")
    assert {r for r in components if r.startswith("D") and int(r[1:]) > 76} == {
        "D77",
        "D78",
        "D80",
        "D81",
    }
    assert components["U8"][2] == "C15464"
    for ref, nets in {
        "C22": "VBUS GND",
        "C23": "BAT GND",
        "C24": "SYS GND",
        "Q1": "GATE BAT PACK",
        "Q2": "PACK GND GATE",
        "R23": "PWR CELL",
        "R24": "CELL GND",
        "R27": "CE_N SYS",
        "JP1": "CE_N GND",
        "SW1": "- PWR SYS",
        "SW7": "ROLE1 ROLE2 ROLE3 ROLE4",
        "U6": (
            "3V3 TX RX SER CLK LATCH EDGE EDGE_IN BLANK 3V3 DRIVE CODE1 CODE2 "
            "BOOST0 BOOST1 BOOST2 BOOST3 RUN_KEY GND XIN XOUT 3V3 CORE SWCLK "
            "SWDIO RESET_N MODE UP DOWN ROLE1 ROLE2 ROLE3 3V3 ROLE4 - PG_N - "
            "CELL - - - 3V3 3V3 3V3 CORE DM DP 3V3 3V3 CORE IO3 SCK IO0 IO2 IO1 CS_N GND"
        ),
        "U7": "CS_N IO1 IO2 GND IO0 SCK IO3 3V3",
        "U8": "TS BAT BAT CE_N GND SYS PG_N GND CHG_N SYS SYS ILIM VBUS - GND CHARGE_I GND",
        "U9": "GND - VAUX GND FB GND 3V3 3V3 LX2 GND LX1 SYS SYS PWR GND",
        "U10": "EDGE_IN DRIVE DRIVE EDGE GND T_P T_N 3V3",
        "U11": "RX DRIVE DRIVE TX GND D_P D_N 3V3",
        "U12": "3V3 GND CODE1 OUT1 3V3 VIO1",
        "U13": "3V3 GND CODE2 OUT2 3V3 VIO2",
        "J2": "PACK GND",
        "J3": "TS GND",
        "J4": "T_P T_N D_P GND GND D_N GND GND",
        "J5": "T_P T_N D_P GND GND D_N GND GND",
        "J6": "DOUT1 GND",
        "J7": "DOUT2 GND",
        "Y1": "XIN GND XTAL GND",
    }.items():
        for i, net in enumerate(nets.split(), 1):
            actual = pins[ref, str(i)]
            assert actual.startswith("unconnected-") if net == "-" else actual == net, (
                ref,
                i,
                net,
                actual,
            )
    for pin, net in {
        "A6": "USB_P",
        "B6": "USB_P",
        "A7": "USB_N",
        "B7": "USB_N",
        "A5": "CC1",
        "B5": "CC2",
        **{
            side + pin: net
            for side in "AB"
            for pin, net in (("1", "GND"), ("4", "VBUS"), ("9", "VBUS"), ("12", "GND"))
        },
    }.items():
        assert pins["J1", pin] == net
    for i in range(5):
        ref = f"U{i + 1}"
        assert [pins[ref, str(n)] for n in (1, 2, 3, 4, 21, 23, 24)] == [
            "GND",
            f"SD{i}",
            "SCLK",
            "LE",
            "BLANK",
            f"ISET{i}",
            "3V3",
        ]
        if i < 4:
            assert pins[ref, "22"] == f"SD{i + 1}"

    for n in range(1, 77):
        ref = f"D{n}"
        bank, i = divmod(n - 1, 38)
        driver = 2 * bank + i // 16 + 1 if i < 32 else 5
        index = i % 16 if i < 32 else bank * 6 + i - 32
        net = ("IR" if bank else "RED") + str(i)
        if (pins[ref, "1"], pins[ref, "2"]) != (net, "3V3") or pins[
            f"U{driver}", str(index + 5)
        ] != net:
            raise ValueError(f"{ref}: expected {net} from U{driver} and 3V3")


def placement(ref, fp, code, x, y, rot):
    """Convert top-side KiCad placement (positive Y up) to the supplier origin."""
    # Use supplier origins. The USB-C shell center is 2.30 mm from its
    # locating pegs, which are 2.59 mm above the footprint origin.
    if ref == "J1":
        assert rot == 0 and code == "C165948"
        y += 0.29
    elif ref == "J2":
        assert rot == 0 and code == "C173752"
        assert fp == "JST_PH_S2B-PH-K_Edge"
        # The supplier origin is midway between the two pins.
        x += 1
    elif ref == "SW1":
        assert rot == 90 and code == "C431541"
        # In the supplier footprint the locating pegs are 0.55 mm
        # below its origin. Rotating 90 degrees puts them to its right.
        x -= 0.55
    elif ref in ("J4", "J5"):
        assert rot == 180 and code == "C53699807"
        x -= 3.57
        y -= 0.04
    elif ref in ("J6", "J7"):
        assert rot == 0 and code == "C709673"
        assert fp == "BNC_DOSIN_801_0038"
        # KiCad origin is pin 1. The supplier uses the midpoint
        # between the signal row and the stakes 5.05 mm outboard.
        y -= 5.05 / 2
    rot = (rot + ANGLE.get(code, 0)) % 360
    return x, y, rot


def parts():
    root = ET.parse(REVIEW / "netlist.xml")
    groups, locations = defaultdict(list), []
    components = {}
    for c in root.findall(".//components/comp"):
        ref = c.attrib["ref"]
        code = c.findtext("fields/field[@name='LCSC']")
        if not code:
            assert ref == "J3" or ref.startswith(("TP", "JP", "H")), ref
            continue
        model = c.findtext("value")
        fp = c.findtext("footprint").split(":")[1]
        components[ref] = (model, fp, code)
        groups[code].append(ref)
    assert len(components) == 189 and set(groups) == CATALOG.keys()
    assert all(p["pcba_type"] == "economic" for p in CATALOG.values())
    pins = {
        (p.get("ref"), p.get("pin")): n.get("name").lstrip("/")
        for n in root.findall("nets/net")
        for p in n.findall("node")
    }
    assert root.findtext("design/sheet/title_block/rev") == "B"
    check_interfaces(pins, components)
    with (REVIEW / "positions.csv").open() as stream:
        for row in csv.DictReader(stream):
            ref = row["Ref"]
            model, fp, code = components[ref]
            assert (row["Val"], row["Package"], row["Side"]) == (model, fp, "top")
            x, y = float(row["PosX"]), float(row["PosY"])
            rot = float(row["Rot"]) % 360
            assert 0 < x < 150 and -100 < y < 0 and rot % 90 == 0
            if ref.startswith("D") and int(ref[1:]) <= 76:
                assert rot == 90
            x, y, rot = placement(ref, fp, code, x, y, rot)
            locations.append([ref, f"{x:.4f}mm", f"{y:.4f}mm", "Top", int(rot)])
    assert sorted(p[0] for p in locations) == sorted(components)
    for folder, omit in {"": set(), **HAND}.items():
        assert omit <= components.keys()
        selected = [row for row in locations if row[0] not in omit]
        write(
            Path(folder) / "CPL.csv",
            ["Designator", "Mid X", "Mid Y", "Layer", "Rotation"],
            selected,
        )
        rows = []
        for code, refs in sorted(groups.items()):
            model, fp, _ = components[refs[0]]
            assert all(components[r] == (model, fp, code) for r in refs)
            installed = [r for r in refs if r not in omit]
            if installed:
                p = CATALOG[code]
                rows.append(
                    [
                        model,
                        ",".join(installed),
                        fp,
                        code,
                        p["model"],
                        p["manufacturer"],
                        len(installed),
                    ]
                )
        write(
            Path(folder) / "BOM.csv",
            [
                "Comment",
                "Designator",
                "Footprint",
                "LCSC Part #",
                "Manufacturer Part Number",
                "Manufacturer",
                "Quantity",
            ],
            rows,
        )
    return groups


def price(part, qty):
    eligible = [int(k) for k in part["tiers"] if int(k) <= qty]
    return part["tiers"][str(max(eligible))] if eligible else part["price"]


LOTS = {3: 34, 5: 34, 10: 40}  # Board count to bare PCB allowance in USD


def read_allowances():
    allowances = {}
    with (SOURCE / "JLCPCB-allowances.csv").open() as stream:
        for row in csv.DictReader(stream):
            code = row["LCSC Part #"]
            values = int(row["Minimum"]), int(row["Extra per lot"])
            if code in allowances or min(values) < 0:
                raise ValueError(f"{code}: duplicate or negative assembly allowance")
            allowances[code] = values
    return allowances


def budget_quantity(used, allowance):
    minimum, loss = allowance
    return max(minimum, used + loss) if used else 0


def estimate(groups):
    allowances = read_allowances()
    assert allowances.keys() == groups.keys()
    rows, detail = [], []
    for boards, bare in LOTS.items():
        for variant, omit in {"complete": set(), **HAND}.items():
            parts_usd = hand = feeders = extra = 0
            short = []
            for code, refs in sorted(groups.items()):
                p = CATALOG[code]
                installed = len(set(refs) - omit)
                used = boards * installed
                qty = budget_quantity(used, allowances[code])
                manual_qty = boards * (len(refs) - installed)
                if qty + manual_qty > p["stock"]:
                    short.append(code)
                catalog = price(p, qty)
                parts_usd += catalog * installed
                extra += catalog * (qty - used) / boards
                hand += price(p, manual_qty) * manual_qty / boards
                feeder = (
                    installed > 0
                    and p["library_type"] == "extended"
                    and not p["preferred"]
                    and p["mounting_type"] == "smd"
                )
                feeders += feeder
                if variant == "complete":
                    detail.append(
                        [
                            boards,
                            code,
                            p["model"],
                            ",".join(refs),
                            p["stock"],
                            used,
                            qty,
                            catalog,
                            round(catalog * qty, 4),
                            3.07 if feeder else 0,
                        ]
                    )
            setup = (8.18 + 1.53 + feeders * 3.07) / boards
            # 626 numbered SMT pads include four pairs on shared USB lands.
            smt = (622 - (15 if SLIDERS <= omit else 0)) * 0.0016
            # USB shield, battery header, two 14-pin RJ45s and two 4-pin BNCs.
            pins = 4 + (0 if "J2" in omit else 2)
            if not JACKS <= omit:
                pins += 2 * 14 + 2 * 4
            manual = pins * 0.0164 + 3.58 / boards
            inspection = 3 * (1.64 if 3 * boards <= 10 else 0.82)  # QFN tier
            subtotal = parts_usd + extra + hand + setup + smt + manual + inspection
            rows.append(
                [
                    boards,
                    variant,
                    round(parts_usd, 4),
                    round(extra, 4),
                    round(hand, 4),
                    feeders,
                    round(setup, 4),
                    round(smt, 4),
                    round(manual, 4),
                    inspection,
                    round(subtotal, 2),
                    bare,
                    round(subtotal + bare / boards, 2),
                    round(subtotal * boards + bare, 2),
                    ",".join(short),
                ]
            )
    write(
        "Estimate-USD.csv",
        [
            "Boards",
            "Variant",
            "Installed parts each",
            "Extra parts each",
            "Hand parts each",
            "Extended SMT types",
            "Setup + stencil + feeders each",
            "SMT each",
            "Manual each",
            "X-ray allowance each",
            "Subtotal each before PCB",
            "PCB allowance per lot",
            "Estimate each",
            "Estimate per lot",
            "Short C numbers",
        ],
        rows,
    )
    write(
        "Component-costs-USD.csv",
        [
            "Boards",
            "LCSC Part #",
            "Model",
            "Designator",
            "Stock",
            "Used per lot",
            "Budget quantity per lot",
            "Unit price",
            "Parts per lot",
            "Feeder per lot",
        ],
        detail,
    )


def check_connector_drills(drills, placements):
    """Compare supplier origins and rotations with the plated drill file."""
    mounts = {h.start for h in drills["NPTH"] if h.diameter == 3.2 and h.start == h.end}
    assert mounts >= {(x, y) for x in (4.5, 145.5) for y in (4.5, 95.5)}
    plated = drills["PTH"]
    assert sum(n for h, n in plated.items() if h.start != h.end) == 4
    assert any(h.diameter == 0.25 for h in plated)
    holes = {(h.start[0], -h.start[1]): h.diameter for h in plated if h.start == h.end}
    battery = placements["J2"]
    assert battery["Rotation"] == "180" and battery["Layer"] == "Top"
    x, y = (float(battery[k].removesuffix("mm")) for k in ("Mid X", "Mid Y"))
    assert (x, y) == (94, -84.7)
    for offset in (-1, 1):
        assert holes.get((x + offset, y)) == 0.75

    # Keep OUT 2 clear of the mounting screw and allow 28 mm for the pair.
    for ref, expected_x in (("J6", 106), ("J7", 134)):
        row = placements[ref]
        assert row["Rotation"] == "180" and row["Layer"] == "Top"
        x, y = (float(row[k].removesuffix("mm")) for k in ("Mid X", "Mid Y"))
        assert (x, y) == (expected_x, -90.775), ref
        # Pin 1 and ground are inboard. The two stakes are toward the edge.
        for dx, dy, size in (
            (0, 2.525, 0.95),
            (2.5, 2.525, 0.95),
            (-5.05, -2.525, 2.0),
            (5.05, -2.525, 2.0),
        ):
            point = (round(x + dx, 4), round(y + dy, 4))
            assert holes.get(point) == size, (ref, point, size)


def check_paste(paste, placements):
    # J1 has surface mount contacts as well as four plated shield slots.
    printed = set(re.findall(r"^%TO\.C,([^*]+)\*%", paste, re.MULTILINE))
    expected = set(placements) - JACKS - {"J2"}
    if printed != expected:
        raise ValueError(f"paste reference mismatch: {sorted(printed ^ expected)}")


def archive(plot):
    files = sorted(plot.iterdir())
    required = {"gtl", "g1", "g2", "gbl", "gtp", "gto", "gbo", "gts", "gbs", "gm1"}
    assert {p.suffix[1:] for p in files} >= required, files
    with (SOURCE / "CPL.csv").open() as stream:
        placements = {row["Designator"]: row for row in csv.DictReader(stream)}
    paste = next(p for p in files if p.suffix == ".gtp").read_text()
    check_paste(paste, placements)
    drills = {
        side: (plot / f"OptiSync-{side}.drl").read_text() for side in ("PTH", "NPTH")
    }
    if len(list(plot.glob("*.drl"))) != 2:
        raise ValueError("expected separate PTH and NPTH drill files")
    parts, vias = read_board(Path("board/OptiSync.kicad_pcb"))
    verified = check_drills(parts, vias, drills)
    check_connector_drills(verified, placements)
    with ZipFile(REVIEW / "OptiSync-B-review.zip", "w", ZIP_DEFLATED) as z:
        for p in files:
            if p.suffix[1:] in required:
                assert "M02*" in p.read_text()
            z.write(p, p.name)
    order = REVIEW.parent / "order"
    order.mkdir(exist_ok=True)
    shutil.copyfile(REVIEW / "OptiSync-B-review.zip", order / "OptiSync-B-Gerbers.zip")
    for filename in ("BOM.csv", "CPL.csv"):
        shutil.copyfile(SOURCE / filename, order / filename)


if __name__ == "__main__":
    estimate(parts())
    archive(Path(sys.argv[1]))
