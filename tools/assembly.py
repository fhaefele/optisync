"""Audit the design exports before preparing the prototype quotation."""

import csv
import json
import sys
import xml.etree.ElementTree as ET
from collections import defaultdict
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile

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
    "C131337": 180,  # JST PH
    "C53699807": 180,  # BXCONN pin 1 at lower right
    "C55318123": 45,  # BAT posts lie on the diagonals on this PCB
}


def check_interfaces(pins, components):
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
        "U7": "CS_N IO1 IO2 GND IO0 SCK IO3 3V3",
        "U8": "TS BAT BAT CE_N GND SYS PG_N GND CHG_N SYS SYS ILIM VBUS - GND CHARGE_I GND",
        "U10": "EDGE_IN DRIVE DRIVE EDGE GND T_P T_N 3V3",
        "U11": "RX DRIVE DRIVE TX GND D_P D_N 3V3",
        "J2": "PACK GND",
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
    }.items():
        assert pins["J1", pin] == net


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
                b, i = divmod(int(ref[1:]) - 1, 38)
                assert rot == 90 and pins[ref, "2"] == "3V3"
                assert pins[ref, "1"] == ("IR" if b else "RED") + str(i)
                driver = 2 * b + i // 16 + 1 if i < 32 else 5
                index = i % 16 if i < 32 else b * 6 + i - 32
                assert pins[f"U{driver}", str(index + 5)] == pins[ref, "1"]
            # J2 and the RJ45s have pin-1 origins, use body centers.
            if ref == "J2":
                assert rot == 0 and code == "C131337"
                x += 1
                y -= 0.55
            elif ref in ("J4", "J5"):
                assert rot == 180 and code == "C53699807"
                x -= 3.57
                y -= 0.04
            rot = (rot + ANGLE.get(code, 0)) % 360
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


def estimate(groups):
    with (SOURCE / "JLCPCB-allowances.csv").open() as stream:
        allowances = {
            row["LCSC Part #"]: (int(row["Minimum"]), int(row["Extra per lot"]))
            for row in csv.DictReader(stream)
        }
    assert allowances.keys() == groups.keys()
    rows, detail = [], []
    for boards, bare in [(5, 34), (10, 40)]:
        for variant, omit in {"complete": set(), **HAND}.items():
            parts_usd = hand = feeders = extra = 0
            short = []
            for code, refs in sorted(groups.items()):
                p = CATALOG[code]
                installed = len(set(refs) - omit)
                minimum, loss = allowances[code]
                used = boards * installed
                qty = max(minimum, used + loss) if used else 0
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
            # USB shell, battery header, two RJ45s and two BNCs.
            pins = 4 + (0 if "J2" in omit else 2) + (0 if JACKS <= omit else 38)
            manual = pins * 0.0164 + 3.58 / boards
            inspection = 3 * 0.82  # conservative combined QFN allowance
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


def archive(plot):
    files = sorted(plot.iterdir())
    required = {"gtl", "g1", "g2", "gbl", "gtp", "gto", "gbo", "gts", "gbs", "gm1"}
    assert {p.suffix[1:] for p in files} >= required, files
    drills = [p for p in files if p.suffix == ".drl"]
    assert len(drills) == 2
    for p in drills:
        text = p.read_text()
        assert "METRIC" in text and "M30" in text
        if "NPTH" in p.name:
            assert "C3.2" in text
            for x in (4.5, 145.5):
                for y in (4.5, 95.5):
                    assert f"X{x}Y-{y}" in text
        else:
            assert "C0.250" in text and "G85" in text
    with ZipFile(REVIEW / "OptiSync-B-review.zip", "w", ZIP_DEFLATED) as z:
        for p in files:
            if p.suffix[1:] in required:
                assert "M02*" in p.read_text()
            z.write(p, p.name)


if __name__ == "__main__":
    estimate(parts())
    archive(Path(sys.argv[1]))
