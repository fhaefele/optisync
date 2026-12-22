"""Read the subset of KiCad 10 board geometry used by OptiSync, in mm."""

import json
import math
import re
from collections import Counter
from dataclasses import dataclass
from typing import NamedTuple


def parse(text):
    """Parse KiCad lists without executing or rewriting the board."""
    stack = [[]]
    for match in re.finditer(r'\(|\)|"(?:[^"\\]|\\.)*"|[^\s()"]+|"', text):
        token = match[0]
        if token == "(":
            stack.append([])
        elif token == ")":
            if len(stack) == 1:
                raise ValueError("unmatched closing parenthesis")
            node = stack.pop()
            stack[-1].append(node)
        else:
            stack[-1].append(json.loads(token) if token.startswith('"') else token)
    if len(stack) != 1 or len(stack[0]) != 1:
        raise ValueError("incomplete or multiple KiCad expressions")
    return stack[0][0]


def children(node, name):
    return (v for v in node if isinstance(v, list) and v and v[0] == name)


def field(node, name):
    item = next(children(node, name), None)
    if not item:
        raise ValueError(f"{node[0]} missing {name}")
    return item[1:]


def position(node):
    x, y, *rotation = field(node, "at")
    angle = float(rotation[0]) if rotation else 0
    if angle % 90:
        raise ValueError(f"unsupported non-orthogonal angle {angle}")
    return float(x), float(y), int(angle) % 360


def rotate(x, y, angle):
    # KiCad's board coordinates increase downwards.
    return {0: (x, y), 90: (y, -x), 180: (-x, -y), 270: (-y, x)}[angle]


class Hole(NamedTuple):
    """Drill diameter and the two cutter center positions (equal for round holes)."""

    diameter: float
    start: tuple[float, float]
    end: tuple[float, float]


def hole(diameter, start, end):
    ends = sorted((round(x, 4), round(y, 4)) for x, y in (start, end))
    return Hole(round(diameter, 4), *ends)


@dataclass(frozen=True)
class Pad:
    number: str
    x: float
    y: float
    width: float
    height: float
    kind: str
    drill: Hole | None

    def distance(self, x, y):
        """Conservative clearance to the pad bounding box, including rounded pads."""
        return math.hypot(
            max(0, abs(x - self.x) - self.width / 2),
            max(0, abs(y - self.y) - self.height / 2),
        )


def pad_geometry(pad, origin):
    fx, fy, rotation = origin
    # Position is local to the footprint. The pad angle is already absolute.
    dx, dy, angle = position(pad)
    dx, dy = rotate(dx, dy, rotation)
    x, y = fx + dx, fy + dy
    w, h = map(float, field(pad, "size"))
    if angle % 180:
        w, h = h, w
    drill = None
    if pad[2] in ("thru_hole", "np_thru_hole"):
        dims = field(pad, "drill")
        if len(dims) == 1:
            diameter = float(dims[0])
            u = v = 0
        elif len(dims) == 3 and dims[0] == "oval":
            a, b = map(float, dims[1:])
            diameter = min(a, b)
            u, v = rotate((a - diameter) / 2, (b - diameter) / 2, angle)
        else:
            raise ValueError(f"unsupported drill geometry {dims}")
        drill = hole(diameter, (x - u, y - v), (x + u, y + v))
    elif pad[2] not in ("smd", "connect"):
        raise ValueError(f"unsupported pad type {pad[2]}")
    return Pad(pad[1], x, y, w, h, pad[2], drill)


@dataclass
class Footprint:
    code: str
    package: str
    origin: tuple[float, float, int]
    pads: list[Pad]


def read_board(path):
    return geometry(parse(path.read_text()))


def geometry(board):
    if board[0] != "kicad_pcb":
        raise ValueError("expected a KiCad board")
    parts = {}
    for fp in children(board, "footprint"):
        props = {p[1]: p[2] for p in children(fp, "property")}
        ref = props["Reference"]
        if ref in parts or field(fp, "layer") != ["F.Cu"]:
            raise ValueError(f"{ref}: expected a unique top-side footprint")
        origin = position(fp)
        parts[ref] = Footprint(
            props.get("LCSC", ""),
            fp[1].split(":")[-1],
            origin,
            [pad_geometry(p, origin) for p in children(fp, "pad")],
        )
    vias = []
    for via in children(board, "via"):
        x, y, _ = position(via)
        vias.append(hole(float(field(via, "drill")[0]), (x, y), (x, y)))
    return parts, vias


def excellon(text):
    """Read KiCad's separate absolute, decimal, metric Excellon output."""
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if not lines or lines[0] != "M48" or lines[-1] != "M30":
        raise ValueError("incomplete Excellon file")
    if "METRIC" not in lines or "G90" not in lines:
        raise ValueError("expected absolute metric Excellon")
    tools = {}
    diameter = None
    point = r"X(-?\d+\.\d+)Y(-?\d+\.\d+)"
    for line in lines[1:-1]:
        if line.startswith(";") or line in ("FMAT,2", "METRIC", "%", "G90", "G05"):
            continue
        if match := re.fullmatch(r"(T\d+)C(\d+\.\d+)", line):
            tools[match[1]] = float(match[2])
        elif line in tools:
            diameter = tools[line]
        elif match := re.fullmatch(point + "(?:G85" + point + ")?", line):
            if diameter is None:
                raise ValueError("drill before tool selection")
            start = (float(match[1]), -float(match[2]))
            end = (float(match[3]), -float(match[4])) if match[3] else start
            yield hole(diameter, start, end)
        else:
            raise ValueError(f"unsupported drill record {line!r}")


def check_drills(parts, vias, files):
    """Compare every plated and unplated drill, preserving duplicates and slots."""
    expected = {"PTH": Counter(vias), "NPTH": Counter()}
    for ref, part in parts.items():
        for pad in part.pads:
            if pad.drill:
                side = "PTH" if pad.kind == "thru_hole" else "NPTH"
                expected[side][pad.drill] += 1
            elif pad.kind == "smd":
                for via in vias:
                    gap = pad.distance(*via.start) - via.diameter / 2
                    if gap <= 0.065:
                        raise ValueError(
                            f"{ref}.{pad.number}: via at {via.start} leaves {gap:.4f} mm"
                        )
    for side, wanted in expected.items():
        actual = Counter(excellon(files[side]))
        if wanted != actual:
            raise ValueError(
                f"{side} drill mismatch: missing {next(iter(wanted - actual), None)}, "
                f"unexpected {next(iter(actual - wanted), None)}"
            )
    return expected
