"""Generate millimetre DXF cutting patterns for a diffuser and insulated rear plate."""

import csv
import math
from pathlib import Path

OUT = Path("build/review")


def draw(filename, front):
    # Edges are in front-view coordinates, y increasing upwards.
    items = ["0\nSECTION\n2\nENTITIES"]

    def line(x, y, u, v):
        items.append(f"0\nLINE\n8\n0\n10\n{x}\n20\n{100 - y}\n11\n{u}\n21\n{100 - v}")

    def hole(x, y, r):
        items.append(f"0\nCIRCLE\n8\n0\n10\n{x}\n20\n{100 - y}\n40\n{r}")

    points = [(0, 0), (150, 0), (150, 100)]
    if front:
        # Keep the control strip open. A thin diffuser rests on a spacer
        # frame above the drivers, not directly on the solder joints.
        points += [(142, 100), (142, 63.5), (8, 63.5), (8, 100)]
        with Path("board/manufacturing/CPL.csv").open() as f:
            centers = [
                (float(row["Mid X"][:-2]), -float(row["Mid Y"][:-2]))
                for row in csv.DictReader(f)
                if row["Designator"].startswith("D")
                and int(row["Designator"][1:]) <= 76
            ]
        assert len(centers) == 76
        for i, p in enumerate(centers):
            assert all(math.dist(p, q) >= 8 for q in centers[:i])
            hole(*p, 3.0)
    else:
        # Two pairs of strap slots. Use insulating standoffs clear of THT tails.
        for x in (32, 115):
            for y in (16, 52):
                line(x, y, x + 3, y)
                line(x + 3, y, x + 3, y + 13)
                line(x + 3, y + 13, x, y + 13)
                line(x, y + 13, x, y)
        hole(75, 84, 3.4)  # clearance for 1/4-20 through bolt with captive nut
    points.append((0, 100))
    for a, b in zip(points, points[1:] + points[:1]):
        line(*a, *b)
    for x in (4.5, 145.5):
        for y in (4.5, 95.5):
            hole(x, y, 1.7)
    (OUT / filename).write_text("\n".join(items) + "\n0\nENDSEC\n0\nEOF\n")


if __name__ == "__main__":
    OUT.mkdir(exist_ok=True, parents=True)
    draw("mask.dxf", True)
    draw("backplate.dxf", False)
