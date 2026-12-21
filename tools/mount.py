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

    with Path("board/manufacturing/CPL.csv").open() as f:
        positions = {
            row["Designator"]: (float(row["Mid X"][:-2]), -float(row["Mid Y"][:-2]))
            for row in csv.DictReader(f)
        }
    points = [(0, 0), (150, 0)]
    if front:
        # Keep all four mounting tabs. The left rail passes between the
        # button column and J4. The right rail steps around SW1 and OUT 2.
        points += [
            (150, 56), (141.25, 56), (141.25, 70.5), (150, 70.5),
            (150, 100), (142.5, 100), (142.5, 91.5), (146.5, 91.5),
            (146.5, 73), (138.5, 73), (138.5, 63.5),
            # Clear the ground and 3V3 probe pads between the LED windows.
            (79, 63.5), (77.75, 62), (73, 62), (71.75, 63.5), (13, 63.5),
            (13, 100), (0, 100), (0, 91.5), (10.25, 91.5),
            (10.25, 37), (0, 37),
        ]
        centers = [positions[f"D{i}"] for i in range(1, 77)]
        for i in range(2, 7):
            x, y = positions[f"SW{i}"]
            assert x + 3.75 < 10.25 and 37 < y - 5 and y + 3 < 91.5
        x, y = positions["SW1"]
        assert x - 2.85 > 141.25 and 56 < y - 4.45 and y + 4.45 < 70.5
        for i, p in enumerate(centers):
            assert all(math.dist(p, q) >= 8 for q in centers[:i])
            hole(*p, 3.0)
    else:
        # Clear the 6 × 9 mm J2 recess by 0.75 mm per side and 1 mm in depth.
        center = positions["J2"][0]
        left, right = center - 3.75, center + 3.75
        points += [
            (150, 100), (right + 1, 100), (right, 99), (right, 91),
            (right - 1, 90), (left + 1, 90), (left, 91), (left, 99), (left - 1, 100),
            (0, 100),
        ]
        # Two pairs of strap slots. Use insulating standoffs clear of THT tails.
        for x in (32, 115):
            for y in (16, 52):
                line(x, y, x + 3, y)
                line(x + 3, y, x + 3, y + 13)
                line(x + 3, y + 13, x, y + 13)
                line(x, y + 13, x, y)
        hole(75, 84, 3.4)  # clearance for 1/4-20 through bolt with captive nut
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
