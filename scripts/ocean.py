"""Draw original project figures and a compact cruise log from reviewed facts."""

import csv
import json
import shutil
from collections import defaultdict
from datetime import datetime, timedelta
from html import escape
from math import cos, radians
from xml.etree import ElementTree as ET

import expeditions
from catalog import INC, OUT, ROOT, human, read_records, visible

DATA = ROOT / "data" / "phase2"
INPUTS = (
    "hot-cruises.csv",
    "spots.csv",
    "whots-depths.csv",
    "aloha-waves.csv",
    "aloha-grid.csv",
)
EXPORTS = (
    *INPUTS,
    "spots.svg",
    "whots-depths.svg",
    "aloha-waves.svg",
    "aloha-grid.svg",
    "current-errors.svg",
)
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
INK, SEA, RUST = "#143449", "#05716c", "#a74321"


def rows(file):
    with (DATA / file).open(encoding="utf-8", newline="") as source:
        return list(csv.DictReader(source))


def cruise_log(entries, publications=None):
    """Link each numbered sailing to one native, addressable detail block."""
    programs, trips = expeditions.records(entries)
    hot = [trip for trip in trips.values() if trip["program"] == "HOT"]
    years = defaultdict(list)
    by_cruise = defaultdict(list)
    for trip in hot:
        years[trip["start_month"][:4]].append(trip)
    for record in read_records()[1] if publications is None else publications:
        if record.get("cruise") in trips:
            by_cruise[record["cruise"]].append(record)
    first = human(min(t["start_month"] for t in hot))
    chiefs = sum(t["role"] == expeditions.CHIEF for t in hot)
    lines = [
        f"Since {first}, I’ve sailed on **{len(hot)} HOT cruises**, "
        f"including **{chiefs} as chief scientist**.",
        "",
        "```{=html}",
        '<div id="tbl-hot-cruises" class="cruise-log">',
        '<div class="log-key"><span>Participant</span><span><b aria-hidden="true">◆</b> Chief scientist</span></div>',
        '<div class="log-years">',
    ]
    panels = []
    for year in sorted(years, reverse=True):
        lines.append(f'<div class="log-year" data-year="{year}"><span>{year}</span><div>')
        for trip in years[year]:
            key, role = trip["id"], trip["role"]
            target = f"cruise-{key}"
            vessel = escape(trip["vessel"])
            marker = '<b aria-hidden="true">◆</b>' if role == expeditions.CHIEF else ""
            dates = expeditions.dates(trip)
            when = " – ".join(human(part) for part in dates.split(" – "))
            lines.append(
                f'<a class="sailing" data-role="{role}" href="#{target}" '
                f'aria-label="{key}, {when}, {role}" aria-controls="{target}">'
                f"{marker}{trip['cruise']}</a>"
            )
            links = []
            if "report" in trip:
                links.append(
                    f'<a href="{escape(trip["report"])}">Chief scientist report (PDF)</a>'
                )
            for record in by_cruise[key]:
                subject = record.get("instrument") or record.get("subject")
                label = f"{subject} report" if subject else record["name"]
                target_url = (
                    f"../../publications/index.html#{record['id']}"
                    if visible(record)
                    else record.get("evidence") or record["url"]
                )
                links.append(f'<a href="{escape(target_url)}">{escape(label)}</a>')
            detail = [
                f'<div class="log-detail" id="{target}" role="region" aria-label="{key} details" tabindex="-1">',
                f'<a class="log-close" href="#cruises" aria-label="Close {key} details">Close ×</a>',
                f"<strong>{key}</strong> · {role}<br>{when} · R/V {vessel}",
            ]
            if links:
                detail.append("<p>" + " · ".join(links) + "</p>")
            if trip.get("operation"):
                detail.append(f"<p>{escape(trip['operation'])}</p>")
            if trip.get("stations"):
                detail.append(
                    f'<p class="small-note">Stations mentioned · {escape(", ".join(trip["stations"]))}</p>'
                )
            panels.extend([*detail, "</div>"])
        lines.append("</div></div>")
    # Bind keyboard controls as soon as the tracker is parsed. A native link can
    # open its :target before earlier deferred Quarto scripts finish downloading.
    script = (ROOT / "assets/cruises.js").read_text(encoding="utf-8").strip()
    if "</script" in script.lower() or "```" in script:
        raise ValueError("Unsafe cruise script delimiter")
    lines.extend(
        [
            "</div>",
            *panels,
            "</div>",
            '<script id="hot-cruise-controls">',
            script,
            "</script>",
            "```",
            "",
        ]
    )
    return "\n".join(lines)


def mark(root, tag, **attributes):
    return ET.SubElement(
        root, tag, {k.replace("_", "-"): str(v) for k, v in attributes.items()}
    )


def text(root, x, y, label, **style):
    mark(root, "text", x=x, y=y, **style).text = str(label)


def chart(width, height, title, description, *, ink=INK, paper="#f2f8f6"):
    root = ET.Element(
        "svg",
        xmlns="http://www.w3.org/2000/svg",
        viewBox=f"0 0 {width} {height}",
        width=str(width),
        height=str(height),
        fill=ink,
    )
    root.set("font-family", "Arial, Helvetica, sans-serif")
    root.set("font-size", "18")
    mark(root, "title").text = title
    mark(root, "desc").text = description
    mark(root, "rect", width=width, height=height, fill=paper)
    text(root, 20, 36, title, font_size=23, font_weight=700)
    return root


def wave_points(entries):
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
    return points


def waves_chart(entries):
    points = wave_points(entries)
    cycle = datetime.fromisoformat(entries[0]["cycle_utc"])
    root = chart(
        660,
        383,
        "Station ALOHA  /  Significant wave height (m)",
        "A single forecast from NOAA/NCEP GFS-Wave. Each dot is a three-hour step "
        "at 22.75° N, 158° W. The line connects model outputs.",
        ink="#eaf7fa",
        paper="#092d45",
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
        mark(root, "path", d=f"M72 {y} H618", stroke="#527689" if height else "#abcbd6")
    for lead in range(0, 157, 24):
        x = 72 + 3.5 * lead
        mark(root, "path", d=f"M{x} 296 v6", stroke="#abcbd6")
        text(root, x, 326, lead, text_anchor="middle")
    text(root, 345, 361, "Hours since model initialization", text_anchor="middle")
    mark(
        root,
        "polyline",
        points=" ".join(f"{x:g},{y:g}" for x, y, _ in points),
        stroke="#8aefe1",
        stroke_width=2,
        fill="none",
    )
    for x, y, _ in points:
        mark(root, "circle", cx=f"{x:g}", cy=f"{y:g}", r=3.5, fill="#8aefe1")
    i, (x, y, value) = min(enumerate(points), key=lambda item: item[1][2])
    mark(root, "path", d=f"M{x:g} {y:g} v38", stroke="#ffbd78")
    mark(root, "circle", cx=f"{x:g}", cy=f"{y:g}", r=6, fill="#ffbd78")
    text(
        root,
        x,
        y + 61,
        f"Low · {value:.2f} m at +{entries[i]['lead_hours']} h",
        text_anchor="middle",
        fill="#ffbd78",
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


def verification():
    """Render the same evidence and calculations that ship in the download."""
    import runpy

    folder = ROOT / "examples/verification"
    experiment = runpy.run_path(str(folder / "verify.py"))
    currents = experiment["load_case"](folder / "currents.json")
    region = experiment["screen_region"](DATA / "aloha-grid.csv")
    if currents["case"] != "synthetic" or region["result"] != "withheld":
        raise ValueError("Review the identification and scope of the two forecast cases")
    sites = {
        "098p1 d25": "Mōkapu Point",
        "233p1 d10": "Pearl Harbor Entrance",
        "238p1 d07": "Barbers Point",
    }
    waves = ["| Buoy | Distance | Secondary flag |", "|:--|--:|--:|"]
    for site in region["nearby_deployments"]:
        rows = [
            r for r in region["samples"] if r["nearby_with_good_primary"] and r["label"] == site
        ]
        if len({(r["flags"][1], r["separation_km"]) for r in rows}) != 1 or [
            r["center_offset_seconds"] for r in rows
        ] != [-1000, 800]:
            raise ValueError("Recheck the sampling intervals and flags in the wave example")
        waves.append(
            f"| {sites[site]} | {rows[0]['separation_km']:.1f} km | {rows[0]['flags'][1]} |"
        )
    waves += [
        "",
        ": Distance from each nominal buoy location to the nearest grid point. A good primary flag leaves other checks to make. {#tbl-buoys}",
    ]
    (INC / "_buoys.md").write_text("\n".join(waves) + "\n", encoding="utf-8")

    pairs = [p for p in currents["windows"] if p["status"] == "paired"]
    table = [
        "| Lead | East | North |",
        "|:--|--:|--:|",
    ]
    for pair in pairs:
        comps = [
            f"{f:+.2f} / {o:+.2f}"
            for f, o in zip(pair["forecast_uv"], pair["observed_uv"], strict=True)
        ]
        table.append(f"| +{pair['lead_h']} h | {comps[0]} | {comps[1]} |")
    table += [
        "",
        ": Fictional currents in m/s, forecast first and observation second. A minus sign means westward or southward. {#tbl-pairs}",
        "",
        f"**{currents['paired']} of {currents['scheduled']} windows** met the pairing rules. "
        f"Vector RMSE was **{currents['metrics']['vector_rmse_m_s']:.4f} m/s**. "
        f"Only {currents['metrics']['direction_count']} pairs supported a direction comparison.",
    ]
    (INC / "_pairs.md").write_text("\n".join(table) + "\n", encoding="utf-8")
    return component_chart(pairs)


def component_chart(pairs):
    """Keep the same signed velocity scale in both panels, including zero."""
    bottom = 138 + len(pairs) * 56
    figure = chart(
        750,
        bottom + 69,
        "Synthetic currents at 10–20 m",
        "Forecast squares and observation circles show two components for each paired lead time.",
    )
    mark(figure, "rect", x=24, y=58, width=13, height=13, fill=RUST)
    text(figure, 48, 71, "Forecast", font_weight=600, fill=RUST)
    mark(figure, "circle", cx=180, cy=64, r=7, fill=SEA)
    text(figure, 196, 71, "Observation", font_weight=600, fill=SEA)
    text(figure, 721, 71, "Both axes in m/s", text_anchor="end")
    text(figure, 22, 111, "Lead", font_weight=700)
    for i, row in enumerate(pairs):
        text(figure, 22, 170 + 56 * i, f"+{row['lead_h']} h", font_weight=600)
    for j, title in enumerate(("Eastward", "Northward")):
        left = 99 + 331 * j
        text(figure, left + 140, 111, title, font_weight=700, text_anchor="middle")

        def x(value, origin=left):
            if not -0.25 <= value <= 0.45:
                raise ValueError("Velocity outside the figure scale")
            return round(origin + (value + 0.25) * 400, 3)

        for tick in (-0.2, 0, 0.2, 0.4):
            mark(
                figure,
                "line",
                x1=x(tick),
                x2=x(tick),
                y1=128,
                y2=bottom,
                stroke=INK if tick == 0 else "#bccfcc",
                stroke_width=1.5,
            )
            text(
                figure,
                x(tick),
                bottom + 28,
                f"{tick:g}".replace("-", "−"),
                text_anchor="middle",
            )
        for i, row in enumerate(pairs):
            y = 164 + i * 56
            f = x(row["forecast_uv"][j])
            o = x(row["observed_uv"][j])
            mark(figure, "line", x1=f, x2=o, y1=y - 7, y2=y + 7, stroke=INK, stroke_width=2)
            mark(figure, "rect", x=f - 6, y=y - 13, width=12, height=12, fill=RUST)
            mark(figure, "circle", cx=o, cy=y + 7, r=6, fill=SEA)
    text(
        figure,
        22,
        bottom + 56,
        "Fictional forecast and profiler data · paired windows only",
        font_size=16,
    )
    return figure


def build():
    cruises = cruise_log(expeditions.roster())
    waves = rows("aloha-waves.csv")
    INC.mkdir(exist_ok=True, parents=True)
    figures = {
        "current-errors.svg": verification(),
        "spots.svg": spots_chart(rows("spots.csv")),
        "whots-depths.svg": whots_chart(rows("whots-depths.csv")),
        "aloha-waves.svg": waves_chart(waves),
        "aloha-grid.svg": wave_maps(rows("aloha-grid.csv"), waves),
    }
    OUT.mkdir(exist_ok=True, parents=True)
    (INC / "_cruises.md").write_text(cruises, encoding="utf-8")
    for name in INPUTS:
        if name == "hot-cruises.csv":
            (OUT / name).write_bytes(expeditions.cruise_csv())
        else:
            shutil.copyfile(DATA / name, OUT / name)
    for name, figure in figures.items():
        ET.indent(figure)
        ET.ElementTree(figure).write(OUT / name, encoding="utf-8")
