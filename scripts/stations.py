"""Make a small equirectangular location map with vector labels, offline."""

import csv
import json
from math import cos, pi, radians
from pathlib import Path
from xml.etree import ElementTree as ET

WEST, EAST, NORTH, SOUTH = -160.47, -155.76, 23.40, 20.24
WIDTH = 790
DX = WIDTH / (EAST - WEST)
DY = DX / cos(radians(22))
HEIGHT = round((NORTH - SOUTH) * DY)
PAPER = "#eef6ed"
GRID = "#3b6472"
LAND = "#97cfc3"
DOT = "#ffbe70"


def position(lon, lat):
    return round((lon - WEST) * DX, 2), round((NORTH - lat) * DY, 2)


def draw():
    chart = ET.Element(
        "svg",
        xmlns="http://www.w3.org/2000/svg",
        viewBox=f"0 0 {WIDTH} {HEIGHT}",
        width=str(WIDTH),
        height=str(HEIGHT),
    )
    ET.SubElement(chart, "title").text = "Hawaiʻi Ocean Time-series sampling stations"
    ET.SubElement(chart, "desc").text = (
        "ALOHA lies north of Oʻahu, Kaena to the northwest and Kahe just off its west coast. "
        "Nominal HOT locations with Natural Earth land, v5.1.2. North is up."
    )

    def mark(tag, **values):
        return ET.SubElement(
            chart, tag, {k.replace("_", "-"): str(v) for k, v in values.items()}
        )

    def label(x, y, value, size=19, color=PAPER, **kw):
        mark(
            "text",
            x=x,
            y=y,
            fill=color,
            font_family="Arial, Helvetica, sans-serif",
            font_size=size,
            **kw,
        ).text = value

    def line(x1, y1, x2, y2, color=GRID, **kw):
        mark("line", x1=x1, x2=x2, y1=y1, y2=y2, stroke=color, **kw)

    mark("rect", width=WIDTH, height=HEIGHT, fill="#123e50")
    for lon in range(-160, -155):
        x, _ = position(lon, 0)
        line(x, 0, x, HEIGHT)
        label(x - 7, 26, f"{-lon}° W", 15, "#bfd7d8", text_anchor="end")
    for lat in range(21, 24):
        _, y = position(0, lat)
        line(0, y, WIDTH, y)
        label(13, y - 8, f"{lat}° N", 15, "#bfd7d8")
    for polygon in json.loads(Path("data/islands.geojson").read_text())["coordinates"]:
        points = " ".join(f"{x},{y}" for x, y in (position(*p) for p in polygon[0]))
        mark("polygon", points=points, fill=LAND, stroke=PAPER, stroke_width=1)
    label(174, 197, "Kauaʻi", text_anchor="middle")
    label(495, 341, "Oʻahu")
    label(694, 541, "Maui")
    label(579, 374, "Molokaʻi")
    label(94, 389, "NORTH PACIFIC", 15, "#bad4d8", letter_spacing="3")
    label(94, 413, "OCEAN", 15, "#bad4d8", letter_spacing="3")
    with Path("data/stations.csv").open(encoding="utf8") as f:
        for row in csv.DictReader(f):
            x, y = position(float(row["longitude"]), float(row["latitude"]))
            name = row["name"]
            if name == "ALOHA":
                mark(
                    "circle",
                    cx=x,
                    cy=y,
                    r=13,
                    fill="none",
                    stroke=DOT,
                    stroke_width=1.5,
                )
                label(x + 26, y + 7, "Station ALOHA", 23, PAPER, font_weight=700)
                label(x + 26, y + 32, "22°45′ N   158°00′ W", 16, "#cce6e5")
            else:
                line(x - 8, y, x - 42, y, DOT, stroke_width=1.5)
                label(x - 51, y + 7, name, 21, PAPER, font_weight=700, text_anchor="end")
            mark(
                "circle",
                cx=x,
                cy=y,
                r=7.5,
                fill=DOT,
                stroke="#123e50",
                stroke_width=2.5,
            )
    # Spherical scale at the standard parallel. Coordinates project through DX.
    length = 50 * 180 / (pi * 6371 * cos(radians(22))) * DX
    line(39, HEIGHT - 38, 39 + length, HEIGHT - 38, PAPER, stroke_width=2.6)
    for edge in (39, 39 + length):
        line(edge, HEIGHT - 44, edge, HEIGHT - 33, PAPER, stroke_width=2)
    label(51 + length, HEIGHT - 32, "50 km", 17)
    output = Path("downloads/stations.svg")
    output.parent.mkdir(exist_ok=True)
    ET.indent(chart)
    ET.ElementTree(chart).write(output, encoding="utf-8")


if __name__ == "__main__":
    draw()
