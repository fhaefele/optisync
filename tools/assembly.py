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
    with (SOURCE / name).open("w", newline="") as stream:
        writer = csv.writer(stream, lineterminator="\n")
        writer.writerow(fields)
        writer.writerows(rows)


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
    assert len(components) == 190 and set(groups) == CATALOG.keys()
    pins = {
        (p.get("ref"), p.get("pin")): n.get("name").lstrip("/")
        for n in root.findall("nets/net")
        for p in n.findall("node")
    }
    with (REVIEW / "positions.csv").open() as stream:
        for row in csv.DictReader(stream):
            ref = row["Ref"]
            model, fp, _ = components[ref]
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
            if ref in ("J4", "J5"):
                assert rot == 180
                x -= 3.56  # library origin is pin 1, use body center
                y -= 0.125
            locations.append([ref, f"{x:.4f}mm", f"{y:.4f}mm", "Top", int(rot)])
    assert sorted(p[0] for p in locations) == sorted(components)
    write("CPL.csv", ["Designator", "Mid X", "Mid Y", "Layer", "Rotation"], locations)
    rows = []
    for code, refs in sorted(groups.items()):
        model, fp, _ = components[refs[0]]
        assert all(components[r] == (model, fp, code) for r in refs)
        p = CATALOG[code]
        rows.append(
            [model, ",".join(refs), fp, code, p["model"], p["manufacturer"], len(refs)]
        )
    write(
        "BOM.csv",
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


def estimate(groups):
    # USD screening assumptions only. Excludes PCB, supplier minimums, tax and freight.
    rows = []
    for boards in (5, 10):
        for variant, omit in [
            ("complete", set()),
            ("hand RJ45 + BNC", {"J4", "J5", "J6", "J7"}),
            ("omit four keys", {"SW2", "SW3", "SW4", "SW5"}),
        ]:
            parts_usd = hand = feeders = 0
            short = []
            for code, refs in groups.items():
                p = CATALOG[code]
                qty = boards * len(refs)
                if qty > p["stock"]:
                    short.append(code)
                tiers = {int(k): v for k, v in p["tiers"].items()}
                price = tiers.get(
                    max((k for k in tiers if k <= qty), default=0), p["price"]
                )
                installed = len(set(refs) - omit)
                parts_usd += price * installed
                if variant.startswith("hand"):
                    hand += price * (len(refs) - installed)
                if (
                    installed
                    and p["library_type"] == "extended"
                    and p["mounting_type"] == "smd"
                ):
                    feeders += 1
            setup = (8.18 + 1.53 + feeders * 3.07) / boards
            # 637 numbered SMT pads and 42 plated pins including USB shield tabs.
            # Budget the latter as manual. X-ray assumes 3 QFNs per board.
            smt = (637 - 4 * len(omit & {"SW2", "SW3", "SW4", "SW5"})) * 0.0016
            manual = (4 if "J4" in omit else 42) * 0.0164 + 3.58 / boards
            inspection = 3 * 0.82
            total = parts_usd + hand + setup + smt + manual + inspection
            rows.append(
                [
                    boards,
                    variant,
                    round(parts_usd, 3),
                    round(hand, 3),
                    feeders,
                    round(setup, 3),
                    round(smt, 3),
                    round(manual, 3),
                    inspection,
                    round(total, 2),
                    ",".join(short),
                ]
            )
    write(
        "Estimate-USD.csv",
        [
            "Boards",
            "Variant",
            "Catalog parts each",
            "Hand parts each",
            "Extended SMT types",
            "Setup + stencil + feeders each",
            "SMT each",
            "Manual each",
            "X-ray each",
            "Subtotal each before PCB",
            "Short C numbers",
        ],
        rows,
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
    with ZipFile(REVIEW / "OptiSync-A-review.zip", "w", ZIP_DEFLATED) as z:
        for p in files:
            if p.suffix[1:] in required:
                assert "M02*" in p.read_text()
            z.write(p, p.name)


if __name__ == "__main__":
    estimate(parts())
    archive(Path(sys.argv[1]))
