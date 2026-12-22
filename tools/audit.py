"""Read-only checks for the Rev B order. Run python -m tools.audit from the repo root."""

import argparse
import csv
import json
import math
import re
from pathlib import Path
from zipfile import ZipFile

from . import assembly
from .pcb import check_drills, children, field, geometry, parse, position

ORDER = Path("order/Rev-B")
BOARD = Path("board/OptiSync.kicad_pcb")


def rows(path):
    with path.open(newline="") as stream:
        return list(csv.DictReader(stream))


def check_layout(board, project, models=None):
    """Check markings, pin assignments and model links directly on the PCB."""
    marks = {
        tuple(round(float(v), 4) for key in ("start", "end") for v in field(line, key))
        for line in children(board, "gr_line")
        if field(line, "layer") == ["F.SilkS"]
    }
    expected = {
        f"{prefix}{i}"
        for prefix, n in (("D", 76), ("U", 13), ("TP", 31), ("JP", 5))
        for i in range(1, n + 1)
    }
    components, pins = {}, {}
    for fp in children(board, "footprint"):
        props = {p[1]: p for p in children(fp, "property")}
        label = props["Reference"]
        ref = label[2]
        if ref in expected:
            if field(label, "layer") != ["F.SilkS"] or ["hide", "yes"] in label:
                raise ValueError(f"{ref}: reference missing from front silkscreen")
            expected.remove(ref)
            if ref.startswith("D"):
                x, y, angle = position(fp)
                # The cathode stripe faces pad 1 on both LED packages.
                y = round(y + (1.84 if int(ref[1:]) <= 38 else 2.64), 4)
                stripe = (round(x - 0.61, 4), y, round(x + 0.61, 4), y)
                cathode = next(p for p in children(fp, "pad") if p[1] == "1")
                if angle != 90 or position(cathode)[0] >= 0 or stripe not in marks:
                    raise ValueError(f"{ref}: check rotation or cathode stripe")
        for pad in children(fp, "pad"):
            if not pad[1]:
                continue
            key = ref, pad[1]
            for net in children(pad, "net"):
                name = net[1].lstrip("/")
                if pins.setdefault(key, name) != name:
                    raise ValueError(f"{ref}.{pad[1]}: inconsistent nets")
        if "LCSC" not in props or not props["LCSC"][2]:
            continue
        components[ref] = props["Value"][2], fp[1].split(":")[-1], props["LCSC"][2]
        links = [m[1] for m in children(fp, "model")]
        if not links:
            raise ValueError(f"{ref}: no 3D model")
        for link in links:
            root, _, name = link.partition("/")
            folder = {"${KIPRJMOD}": project, "${KICAD10_3DMODEL_DIR}": models}[root]
            if folder is not None and not (folder / name).is_file():
                raise ValueError(f"{ref}: missing model {link}")
    if expected:
        raise ValueError(f"missing marked footprints: {sorted(expected)}")
    assembly.check_interfaces(pins, components)


def check_assembly(parts, bom, cpl):
    """Match the exact set of fitted parts, order codes, packages and poses."""
    fitted = {ref for ref, part in parts.items() if part.code}
    groups = {}
    seen = set()
    for row in bom:
        code = row["LCSC Part #"]
        refs = row["Designator"].split(",")
        if code in groups or len(refs) != int(row["Quantity"]):
            raise ValueError(f"{code}: duplicate BOM line or wrong quantity")
        spec = assembly.CATALOG[code]
        if (row["Manufacturer Part Number"], row["Manufacturer"]) != (
            spec["model"],
            spec["manufacturer"],
        ):
            raise ValueError(f"{code}: manufacturer or model differs from catalog")
        for ref in refs:
            if ref in seen or ref not in fitted:
                raise ValueError(f"{ref}: duplicate or unknown BOM reference")
            if (parts[ref].code, parts[ref].package) != (code, row["Footprint"]):
                raise ValueError(f"{ref}: wrong order code or footprint")
            seen.add(ref)
        groups[code] = refs
    if seen != fitted:
        raise ValueError(f"missing BOM entries: {sorted(fitted - seen)}")
    placements = {}
    for row in cpl:
        ref = row["Designator"]
        if ref in placements or ref not in fitted:
            raise ValueError(f"{ref}: duplicate or unknown placement")
        part = parts[ref]
        x, y, angle = part.origin
        x, y, angle = assembly.placement(ref, part.package, part.code, x, -y, angle)
        expected = (f"{x:.4f}mm", f"{y:.4f}mm", "Top", int(angle))
        pose = (row["Mid X"], row["Mid Y"], row["Layer"], int(row["Rotation"]))
        if pose != expected:
            raise ValueError(f"{ref}: expected {expected}, found {pose}")
        placements[ref] = row
    if placements.keys() != fitted:
        raise ValueError(f"missing placements: {sorted(fitted - placements.keys())}")
    return groups, placements


# Maximum center offsets (mm) between the supplier and KiCad land patterns
# reviewed for Rev B. Q1 has different land lengths in the two libraries.
PAD_LIMITS = {"C53161160": 0.03, "C15127": 0.24, "C173752": 0.003, "C709673": 0.003}


# Reviewed EasyEDA pad centers (supplier pin, X mm, Y mm), relative to
# the CPL origin before rotation. Keep only the measurements needed here.
SUPPLIER_PADS = {
    "C173752": [("1", 0.999998, 0), ("2", -0.999998, 0)],
    "C709673": [
        ("1", 0, 2.5249886),
        ("2", -2.499868, 2.5249886),
        ("3", -5.050028, -2.5250394),
        ("4", 5.050028, -2.5250394),
    ],
    "C53161160": [("2", 0.324993, 0), ("1", -0.324993, 0)],
    "C15127": [
        ("2", 1.149985, -0.94996),
        ("3", -1.149985, 0),
        ("1", 1.149985, 0.94996),
    ],
}


def easyeda_pads(package):
    """Convert EasyEDA coordinates from 10 mil units with Y down to mm."""
    head = package["head"]
    for shape in package["shape"]:
        if shape.startswith("PAD~"):
            fields = shape.split("~")
            u = (float(fields[2]) - float(head["x"])) * 0.254
            v = (float(fields[3]) - float(head["y"])) * 0.254
            yield fields[8], u, v


def check_supplier(part, row, pads):
    """Project supplier pad centers onto the board using the exported CPL."""
    x, y = (float(row[k].removesuffix("mm")) for k in ("Mid X", "Mid Y"))
    angle = math.radians(int(row["Rotation"]))
    c, s = math.cos(angle), math.sin(angle)
    unmatched = list(part.pads)
    for pin, u, v in pads:
        px, py = x + u * c + v * s, -y + v * c - u * s
        number = pin
        if part.code == "C709673" and number in ("3", "4"):
            number = "2"  # DOSIN numbers the grounded mounting stakes separately.
        distances = [
            (math.hypot(p.x - px, p.y - py), p) for p in unmatched if p.number == number
        ]
        if not distances:
            raise ValueError(f"{row['Designator']}: unexpected supplier pad {pin}")
        distance, pad = min(distances, key=lambda pair: pair[0])
        if not distance <= PAD_LIMITS[part.code]:
            raise ValueError(f"{row['Designator']}.{number}: offset {distance:.4f} mm")
        unmatched.remove(pad)
    if unmatched:
        raise ValueError(f"{row['Designator']}: missing supplier pads")


def check_stock(groups, snapshot, costs):
    """Check complete assembly lots against a saved tools.parts snapshot."""
    allowances = assembly.read_allowances()
    if (
        not groups.keys()
        == snapshot.keys()
        == allowances.keys()
        == assembly.CATALOG.keys()
    ):
        raise ValueError("part codes differ between BOM, catalog, stock or allowances")
    for code, part in snapshot.items():
        for key in (
            "model",
            "manufacturer",
            "package",
            "pcba_type",
            "library_type",
            "preferred",
            "mounting_type",
        ):
            if part[key] != assembly.CATALOG[code][key]:
                raise ValueError(f"{code}: changed {key} in snapshot")
        if type(part["stock"]) is not int or part["stock"] < 0:
            raise ValueError(f"{code}: invalid stock")

    seen = set()
    coverage = {n: [] for n in assembly.LOTS}
    for row in costs:
        boards = int(row["Boards"])
        code = row["LCSC Part #"]
        if boards not in coverage or code not in groups or (boards, code) in seen:
            raise ValueError(
                f"{boards} boards: unexpected or duplicate cost row for {code}"
            )
        seen.add((boards, code))
        used = boards * len(groups[code])
        needed = assembly.budget_quantity(used, allowances[code])
        if (int(row["Used per lot"]), int(row["Budget quantity per lot"])) != (
            used,
            needed,
        ):
            raise ValueError(f"{boards} boards: stale usage or budget for {code}")
        stock = snapshot[code]["stock"]
        coverage[boards].append((stock / needed, code, stock, needed))
    if len(seen) != len(groups) * len(coverage):
        raise ValueError("incomplete cost table")
    shortages = [
        f"{n} boards: {code} has {stock}, needs {needed}"
        for n, items in coverage.items()
        for _, code, stock, needed in items
        if stock < needed
    ]
    if shortages:
        raise ValueError("\n".join(shortages))
    return {n: min(items) for n, items in coverage.items()}


# Ignore only KiCad timestamp values. Keep version numbers and all other bytes.
CREATED = re.compile(
    rb'^(%TF\.CreationDate,|; #@! TF\.CreationDate,|    "CreationDate": "|'
    rb"G04 Created by KiCad \(PCBNEW [\d.]+\) date |; DRILL file KiCad [\d.]+ date )"
    rb'\d{4}-\d\d-\d\d[T ]\d\d:\d\d:\d\d(?:[+-]\d\d:\d\d)?(?=\*%?$|"$|$)',
    re.MULTILINE,
)


def check_plots(archive, reference, placements):
    """Compare every layer, job and drill file to a reviewed archive."""
    for package in (archive, reference):
        if len(set(package.namelist())) != len(package.namelist()):
            raise ValueError("duplicate plot file name")
    names = set(reference.namelist())
    if names != set(archive.namelist()):
        raise ValueError(
            f"plot file set changed: {sorted(names ^ set(archive.namelist()))}"
        )
    changed = [
        name
        for name in sorted(names)
        if CREATED.sub(rb"\1", archive.read(name))
        != CREATED.sub(rb"\1", reference.read(name))
    ]
    if changed:
        raise ValueError(f"changed plots: {', '.join(changed)}")
    assembly.check_paste(archive.read("OptiSync-F_Paste.gtp").decode(), placements)


def audit():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--order", type=Path, default=ORDER)
    parser.add_argument("--board", type=Path, default=BOARD)
    parser.add_argument(
        "--eda",
        action="append",
        default=[],
        type=Path,
        help="additional supplier check using a saved C-number.eda JSON file",
    )
    parser.add_argument(
        "--stock",
        type=Path,
        default=assembly.SOURCE / "catalog.json",
        help="saved tools.parts snapshot (defaults to the dated repository catalog)",
    )
    parser.add_argument(
        "--compare",
        type=Path,
        default=Path("prototype/OptiSync-B-review.zip"),
        help="reviewed plot archive to compare with the order, ignoring KiCad timestamps",
    )
    parser.add_argument(
        "--models",
        type=Path,
        help="also resolve external KiCad 10 models under this directory",
    )
    args = parser.parse_args()
    if not __debug__:
        parser.error("enable Python assertions for the assembly checks")
    board = parse(args.board.read_text())
    parts, vias = geometry(board)
    check_layout(board, args.board.parent, args.models)
    print("Front references, LED stripes and interface nets checked")
    print(
        "3D model paths checked:",
        "project and library" if args.models else "project only",
    )
    groups, placements = check_assembly(
        parts, rows(args.order / "BOM.csv"), rows(args.order / "CPL.csv")
    )
    print(
        f"{len(groups)} BOM codes, {len(placements)} top-side placements match the PCB"
    )
    snapshot = json.loads(args.stock.read_text())
    coverage = check_stock(
        groups, snapshot, rows(assembly.SOURCE / "Component-costs-USD.csv")
    )
    print(f"Stock from {args.stock} (offline snapshot)")
    for boards, (ratio, code, stock, needed) in coverage.items():
        print(
            f"{boards} boards: lowest coverage {code} {stock}/{needed} ({ratio:.2f}x)"
        )
    for code, pads in SUPPLIER_PADS.items():
        for ref in groups[code]:
            check_supplier(parts[ref], placements[ref], pads)
        print(f"{code}: reviewed supplier pads match {', '.join(groups[code])}")
    for path in args.eda:
        code = path.stem
        if code not in PAD_LIMITS or code not in groups:
            raise ValueError(f"{code}: no reviewed supplier mapping")
        result = json.loads(path.read_text())["result"]
        if result["lcsc"]["number"] != code:
            raise ValueError(f"{path}: LCSC number differs from filename")
        pads = list(easyeda_pads(result["packageDetail"]["dataStr"]))
        for ref in groups[code]:
            check_supplier(parts[ref], placements[ref], pads)
        print(f"{code}: supplier pads match {', '.join(groups[code])}")
    with (
        ZipFile(args.order / "OptiSync-B-Gerbers.zip") as archive,
        ZipFile(args.compare) as reference,
    ):
        check_plots(archive, reference, placements)
        print(
            f"{len(archive.namelist())} plot files match the review, paste references match the CPL"
        )
        files = {
            side: archive.read(f"OptiSync-{side}.drl").decode()
            for side in ("PTH", "NPTH")
        }
    drills = check_drills(parts, vias, files)
    assembly.check_connector_drills(drills, placements)
    print(
        f"{drills['PTH'].total()} plated and {drills['NPTH'].total()} unplated operations match the PCB"
    )


if __name__ == "__main__":
    audit()
