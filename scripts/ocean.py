"""Draw original project figures and a filterable cruise log from reviewed facts."""

import csv
import json
import shutil
from collections import defaultdict
from datetime import date, datetime, timedelta
from html import escape
from math import cos, radians
from xml.etree import ElementTree as ET

import expeditions
from catalog import INC, OUT, ROOT, human, read_records

DATA = ROOT / "data" / "phase2"
INPUTS = (
    "hot-cruises.csv",
    "spots.csv",
    "whots-depths.csv",
    "aloha-waves.csv",
    "aloha-grid.csv",
)
EXPORTS = (*INPUTS, "spots.svg", "whots-depths.svg", "aloha-waves.svg", "aloha-grid.svg")
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
INK, SEA, RUST = "#143449", "#05716c", "#a74321"


def rows(file):
    with (DATA / file).open(encoding="utf-8", newline="") as source:
        return list(csv.DictReader(source))


def cruise_log(entries, publications=None):
    """Emit a timeline with optional filters. Never infer tracks or days at sea."""
    programs, trips = expeditions.records(entries)
    if publications is None:
        publications = read_records()[1]
    counts = expeditions.annual(trips)
    maximum = max(counts.values())
    by_cruise = defaultdict(list)
    for output in publications:
        if output.get("cruise") in trips:
            by_cruise[output["cruise"]].append(output)
    labels = {
        "year": ("Year", "All years"),
        "role": ("Role", "All roles"),
        "vessel": ("Vessel", "All ships"),
        "program": ("Program", "All programs"),
    }
    hot = programs["HOT"]
    lines = [
        f"I sailed on **{expeditions.summary(trips)}**. "
        "Open a cruise for dates and sources. A chief scientist credit records who led the "
        "science team. The processing reports have their own bylines.",
        "",
        "```{=html}",
        '<form id="cruise-filter" class="pub-controls" aria-label="Filter cruises" hidden>',
        '<label>Find a cruise<input type="search" name="query" placeholder="HOT-366, Kahe…" autocomplete="off"></label>',
    ]
    for field, (name, title) in labels.items():
        control = f'<select name="{field}"><option value="">{title}</option></select>'
        lines.append(f"<label>{name}{control}</label>")
    lines += [
        '<button type="reset" class="btn btn-outline-secondary">Clear filters</button>',
        '<output aria-live="polite"></output>',
        "</form>",
        '<figure class="sea-years">',
        "<figcaption>My cruises by start year. The number in parentheses counts chief scientist assignments within that year’s total.</figcaption>",
        "<ol>",
    ]
    for year in range(min(counts), max(counts) + 1):
        leaders = sum(
            t["role"] == expeditions.CHIEF and t["start_month"].startswith(str(year))
            for t in trips.values()
        )
        lines.append(
            f'<li data-year="{year}"><span>{year}</span>'
            f'<meter value="{counts[year]}" max="{maximum}" aria-label="Cruises in {year}"></meter>'
            f'<span class="year-value">{counts[year]} ({leaders})</span></li>'
        )
    lines += [
        "</ol></figure>",
        # Quarto copies raw table IDs onto both a float and its table.
        '<div id="tbl-hot-cruises" class="cruise-table" role="region" aria-label="Cruise log" tabindex="0">',
        '<table class="table">',
        "<caption>Numbered research cruises, most recent first. Dates are given to the month where exact days are uncertain.</caption>",
        '<thead><tr><th scope="col">Month and vessel</th><th scope="col">Cruise and role</th></tr></thead>',
        "<tbody>",
    ]
    for key, trip in reversed(trips.items()):
        start_month = date.fromisoformat(trip["start_month"] + "-01")
        vessel, role = escape(trip["vessel"]), trip["role"]
        program = programs[trip["program"]]
        chief = role == expeditions.CHIEF
        source = program["chiefs" if chief else "participants"]
        details = []
        if "start" in trip:
            start = date.fromisoformat(trip["start"])
            end = date.fromisoformat(trip["end"])
            dates = (
                human(expeditions.dates(trip))
                if start.month == end.month and start.year == end.year
                else f"{human(trip['start'])} – {human(trip['end'])}"
            )
            details.append(f"<p>{dates}</p>")
        if trip.get("operation"):
            details.append(f"<p>{escape(trip['operation'])}</p>")
        if trip.get("stations"):
            details.append(f"<p>Stations mentioned · {escape(', '.join(trip['stations']))}</p>")
        links = [f'<a href="{source}">{key} role</a>']
        if "report" in trip:
            links.append(
                f'<a href="{escape(trip["report"])}">{key} chief scientist report (PDF)</a>'
            )
        else:
            links.append(f'<a href="{program["archive"]}">Cruise archive</a>')
        for output in by_cruise[key]:
            links.append(
                f'<a href="../../publications/index.html#{output["id"]}">{escape(output["name"])}</a>'
            )
        label = f"{MONTHS[start_month.month - 1]} {start_month.year}"
        role_label = f"<strong>{role}</strong>" if chief else role
        lines.append(
            f'<tr class="sailing" id="cruise-{key}" data-year="{start_month.year}" data-vessel="{vessel}" '
            f'data-program="{trip["program"]}" data-role="{role}">'
            f"<td>{label}<br><span>{vessel}</span></td>"
            f"<td><details><summary>{key} · {role_label}</summary>"
            f"{''.join(details)}<p>{' · '.join(links)}</p></details></td></tr>"
        )
    lines += [
        "</tbody></table></div>",
        "```",
        "",
        f"[{hot['name']} participants]({hot['participants']}) · [Chief scientists]({hot['chiefs']}) · "
        f"[Cruises and vessels]({hot['archive']}) · [Find a cast in HOT-DOGS]({hot['data']})",
        "",
    ]
    return "\n".join(lines)


def mark(root, tag, **attributes):
    return ET.SubElement(
        root, tag, {k.replace("_", "-"): str(v) for k, v in attributes.items()}
    )


def text(root, x, y, label, **style):
    mark(root, "text", x=x, y=y, **style).text = str(label)


def chart(width, height, title, description):
    root = ET.Element(
        "svg",
        xmlns="http://www.w3.org/2000/svg",
        viewBox=f"0 0 {width} {height}",
        width=str(width),
        height=str(height),
        fill=INK,
    )
    root.set("font-family", "Arial, Helvetica, sans-serif")
    root.set("font-size", "18")
    mark(root, "title").text = title
    mark(root, "desc").text = description
    mark(root, "rect", width=width, height=height, fill="#f2f8f6")
    text(root, 20, 36, title, font_size=23, font_weight=700)
    return root


def waves_chart(entries):
    """One NOAA forecast cycle. Never splice in later cycles for the same valid time."""
    if len(entries) != 53:
        raise ValueError("Expected 53 forecasts from 0 to 156 hours")
    cycle = datetime.fromisoformat(entries[0]["cycle_utc"])
    points = []
    for i, row in enumerate(entries):
        lead, height = int(row["lead_hours"]), float(row["htsgw_m"])
        if (
            row["source"] != "NOAA/NCEP GFS-Wave"
            or row["cycle_utc"] != "2026-12-09T12:00:00Z"
            or lead != i * 3
            or not row["valid_utc"].endswith("Z")
            or datetime.fromisoformat(row["valid_utc"]) != cycle + timedelta(hours=lead)
            or (float(row["latitude"]), float(row["longitude"])) != (22.75, -158.0)
            or not 0 <= height <= 4
        ):
            raise ValueError(
                f"Check the GFS-Wave cycle, lead, time, grid point and height at {lead} h"
            )
        points.append((72 + 3.5 * lead, 296 - 50 * height, height))
    root = chart(
        660,
        383,
        "Station ALOHA  /  Significant wave height (m)",
        "A single forecast from NOAA/NCEP GFS-Wave. Each dot is a three-hour step "
        "at 22.75° N, 158° W. The line connects model outputs.",
    )
    text(
        root,
        20,
        65,
        f"NOAA/NCEP GFS-Wave · {cycle.day} {MONTHS[cycle.month - 1]} "
        f"{cycle.year}, {cycle.hour:02d} UTC cycle",
    )
    for height in range(5):
        y = 296 - 50 * height
        text(root, 48, y + 5, height, text_anchor="end")
        mark(root, "path", d=f"M72 {y} H618", stroke="#b3cdcb" if height else INK)
    for lead in range(0, 157, 24):
        x = 72 + 3.5 * lead
        mark(root, "path", d=f"M{x} 296 v6", stroke=INK)
        text(root, x, 326, lead, text_anchor="middle")
    text(root, 345, 361, "Hours since model initialization", text_anchor="middle")
    mark(
        root,
        "polyline",
        points=" ".join(f"{x:g},{y:g}" for x, y, _ in points),
        stroke=SEA,
        stroke_width=2,
        fill="none",
    )
    for x, y, _ in points:
        mark(root, "circle", cx=f"{x:g}", cy=f"{y:g}", r=3.5, fill=SEA)
    i, (x, y, value) = min(enumerate(points), key=lambda item: item[1][2])
    mark(root, "path", d=f"M{x:g} {y:g} v38", stroke=RUST)
    mark(root, "circle", cx=f"{x:g}", cy=f"{y:g}", r=6, fill=RUST)
    text(
        root,
        x,
        y + 61,
        f"{value:.2f} m at +{entries[i]['lead_hours']} h",
        text_anchor="middle",
        fill=RUST,
        font_weight=700,
    )
    return root


def wave_maps(entries, series):
    """Two un-interpolated GFS-Wave fields with a common scale and land overlay."""
    palette = (
        "#f2f8e1",
        "#d8ecce",
        "#a6dfc9",
        "#70ccbd",
        "#40b1b0",
        "#238f9d",
        "#156c8b",
        "#174b70",
        "#102e4a",
    )
    root = chart(
        704,
        466,
        "Significant wave height (m)  /  GFS-Wave",
        "NOAA/NCEP GFS-Wave for 9 December 2026, 12 UTC, and 114 hours later. "
        "North is up. The circles mark Station ALOHA. Blank grid points are missing. "
        "Land from Natural Earth 5.1.2.",
    )
    # Equirectangular at 22° N. Each rectangle is centered on a grid point.
    dx, dy = 22, 22 / cos(radians(22))
    width, height = dx * 13, dy * 11
    land = json.loads((ROOT / "data/islands.geojson").read_text(encoding="utf-8"))
    expected = [(23.5 - j / 4, -159.5 + i / 4) for j in range(11) for i in range(13)]
    if [(float(r["latitude"]), float(r["longitude"])) for r in entries] != expected:
        raise ValueError(
            "The regional wave map requires the original north-to-south 0.25° grid"
        )
    for left, lead in ((68, 0), (390, 114)):
        field = f"htsgw_{lead}h_m"
        station = series[lead // 3]
        if entries[expected.index((22.75, -158.0))][field] != station["htsgw_m"]:
            raise ValueError("The grid and time series disagree at Station ALOHA")
        time = datetime.fromisoformat(station["valid_utc"])
        text(
            root,
            left + width / 2,
            71,
            f"{time.day} {MONTHS[time.month - 1]} {time.year}, {time.hour:02d} UTC (+{lead} h)",
            text_anchor="middle",
            font_weight=700,
        )
        panel = mark(root, "svg", x=left, y=88, width=width, height=height, overflow="hidden")
        cells = mark(panel, "g", shape_rendering="crispEdges")
        for k, row in enumerate(entries):
            j, i = divmod(k, 13)
            value = float(row[field]) if row[field] else None
            if row["cycle_utc"] != station["cycle_utc"] or (
                value is not None and not 0 <= value < len(palette) / 2
            ):
                raise ValueError("Check GFS-Wave map cycle or height range")
            color = "#ffffff" if value is None else palette[int(2 * value)]
            mark(
                cells,
                "rect",
                x=dx * i,
                y=round(dy * j, 3),
                width=dx,
                height=round(dy, 3),
                fill=color,
            )
        for (ring,) in land["coordinates"]:
            points = " ".join(
                f"{(lon + 159.625) * 4 * dx:.1f},{(23.625 - lat) * 4 * dy:.1f}"
                for lon, lat in ring
            )
            mark(panel, "polygon", points=points, fill="#e2b675", stroke="#603319")
        mark(
            panel,
            "circle",
            cx=6.5 * dx,
            cy=3.5 * dy,
            r=7,
            stroke=INK,
            stroke_width=2,
            fill="#fff",
        )
        mark(panel, "circle", cx=6.5 * dx, cy=3.5 * dy, r=3, fill=RUST)
        mark(root, "rect", x=left, y=88, width=width, height=height, fill="none", stroke=INK)
        for lon in (159, 158, 157):
            text(
                root,
                left + (159.625 - lon) * 4 * dx,
                373,
                f"{lon}° W",
                text_anchor="middle",
                font_size=16,
            )
    for lat in (21, 22, 23):
        text(
            root, 60, 93 + (23.625 - lat) * 4 * dy, f"{lat}° N", text_anchor="end", font_size=16
        )
    for i, color in enumerate(palette):
        mark(root, "rect", x=26 + i * 42, y=402, width=42, height=18, fill=color)
        text(root, 26 + i * 42, 443, f"{i / 2:g}", text_anchor="middle", font_size=16)
    mark(root, "rect", x=26, y=402, width=378, height=18, fill="none", stroke=INK)
    text(root, 404, 443, "4.5", text_anchor="middle", font_size=16)
    mark(root, "circle", cx=452, cy=409, r=7, fill="#fff", stroke=INK, stroke_width=2)
    mark(root, "circle", cx=452, cy=409, r=3, fill=RUST)
    text(root, 470, 415, "ALOHA")
    mark(root, "rect", x=445, y=431, width=14, height=14, fill="#e2b675", stroke="#603319")
    text(root, 470, 445, "Land")
    mark(root, "rect", x=560, y=401, width=14, height=14, fill="#fff", stroke=INK)
    text(root, 585, 415, "No value")
    return root


def spots_chart(entries):
    """Report the ranges of sampled years, with no interpolation between visits."""
    values = [
        (r["site"], int(r["start_year"]), int(r["end_year"]), int(r["visits"])) for r in entries
    ]
    if len({v[0] for v in values}) != len(values) or any(
        not 1980 <= start <= stop <= 2025 or count < 1 for _, start, stop, count in values
    ):
        raise ValueError("Check site, time axis and visit totals against SPOTS Table 1")
    height = 130 + 34 * len(values)
    root = chart(
        660,
        height,
        "Ship visits in the SPOTS pilot",
        "Intervals connect the first and last years in each record. "
        "Visit totals are from Table 1 of Lange et al. (2024), "
        "doi:10.5194/essd-16-1901-2024, CC BY 4.0. Redrawn and reordered.",
    )

    def x(year):
        return 140 + 7 * (year - 1980)

    text(root, 20, 80, "Site", font_weight=700)
    text(root, 465, 80, "Years", font_weight=700)
    text(root, 637, 80, "Visits", text_anchor="end", font_weight=700)
    for year in range(1980, 2021, 10):
        text(root, x(year), 80, year, text_anchor="middle", font_size=16)
        mark(root, "path", d=f"M{x(year)} 91 V{height - 40}", stroke="#b3cdcb")
    for i, (site, start, stop, count) in enumerate(sorted(values, key=lambda v: (v[1], v[0]))):
        y = 109 + i * 34
        text(root, 20, y + 6, site)
        mark(root, "path", d=f"M{x(start)} {y} H{x(stop)}", stroke=SEA, stroke_width=5)
        for year in (start, stop):
            mark(root, "circle", cx=x(year), cy=y, r=5, fill=SEA)
        text(root, 465, y + 6, f"{start}–{stop}")
        text(root, 637, y + 6, count, text_anchor="end", font_weight=700)
    text(root, 20, height - 15, "Lange et al. (2024) · Table 1 · CC BY 4.0", font_size=15)
    return root


def whots_chart(entries):
    """Plot mooring installation depths, not ADCP bin depths or a data-return rate."""
    root = chart(
        600,
        676,
        "WHOTS-19  /  Upper-ocean instruments",
        "Selected nominal depths below the sea surface from the WHOTS-19 deployment "
        "inventory, University of Hawaiʻi. Depth increases down the page. "
        "Columns separate instrument types on the same mooring.",
    )
    columns = {"MicroCAT": 160, "VMCM": 336, "ADCP": 496}
    text(root, 20, 78, "Depth (m)", font_size=16)
    for name, x in columns.items():
        text(root, x + 12, 78, name, font_weight=700, text_anchor="middle")
    for depth in range(0, 161, 20):
        y = 108 + 3.25 * depth
        text(root, 60, y + 5, depth, text_anchor="end")
        mark(root, "path", d=f"M74 {y} H577", stroke="#b3cdcb" if depth else SEA)
    previous = 0
    for row in entries:
        depth = float(row["depth_m"])
        kind = row["instrument"]
        if not previous < depth <= 160 or int(row["interval_s"]) <= 0 or kind not in columns:
            raise ValueError("Check WHOTS-19 instrument, depth order, axis and sample interval")
        previous = depth
        x, y = columns[kind], 108 + 3.25 * depth
        if kind == "MicroCAT":
            mark(root, "circle", cx=x, cy=y, r=5.5, fill=SEA)
        elif kind == "VMCM":
            mark(root, "rect", x=x - 6, y=y - 6, width=12, height=12, fill=INK)
        else:
            mark(root, "path", d=f"M{x} {y - 8} l8 14 h-16 Z", fill=RUST)
        text(root, x + 15, y + 5, f"{depth:g}", font_size=16)
    text(root, 20, 659, "WHOTS deployment inventory · June 2023 to June 2024", font_size=15)
    return root


def build():
    cruises = cruise_log(rows("hot-cruises.csv"))
    waves = rows("aloha-waves.csv")
    figures = {
        "spots.svg": spots_chart(rows("spots.csv")),
        "whots-depths.svg": whots_chart(rows("whots-depths.csv")),
        "aloha-waves.svg": waves_chart(waves),
        "aloha-grid.svg": wave_maps(rows("aloha-grid.csv"), waves),
    }
    OUT.mkdir(exist_ok=True, parents=True)
    INC.mkdir(exist_ok=True, parents=True)
    (INC / "_cruises.md").write_text(cruises, encoding="utf-8")
    for name in INPUTS:
        shutil.copyfile(DATA / name, OUT / name)
    for name, figure in figures.items():
        ET.indent(figure)
        ET.ElementTree(figure).write(OUT / name, encoding="utf-8")
