"""Small scientific regressions, independent of a Quarto output directory."""

from collections import Counter
from xml.etree import ElementTree as ET

import pytest

import column
import expeditions
import metadata
import ocean


def test_cruise_rosters():
    entries = ocean.rows("hot-cruises.csv")
    rows = [r for r in entries if int(r["cruise"]) <= 368]
    # Public HOT participants and chief scientist tables through HOT-368.
    expected = [
        311,
        *range(316, 327),
        *range(328, 334),
        *range(335, 343),
        *range(344, 354),
        *range(355, 369),
    ]
    assert [int(r["cruise"]) for r in rows] == expected
    assert [int(r["cruise"]) for r in rows if r["role"] == "Chief scientist"] == [
        338,
        344,
        348,
        351,
        358,
        366,
    ]
    assert Counter(r["vessel"] for r in rows) == {"Kilo Moana": 47, "Oceanus": 1, "Sikuliaq": 2}
    assert expeditions.annual({r["cruise"]: r for r in rows}) == dict(
        enumerate((3, 8, 7, 5, 8, 6, 7, 6), start=2019)
    )
    output = ocean.cruise_log(expeditions.roster())
    assert output.count('class="sailing"') == len(expeditions.roster())
    assert "cruise-HOT-334" not in output
    from catalog import read_records, visible

    report = next(r for r in read_records()[1] if r["id"] == "hot-salt-329")
    assert (
        "#hot-salt-329" if visible(report) else report.get("evidence", report["url"])
    ) in output
    for number in (338, 344, 348, 351, 358, 366):
        assert f"csreports/cs{number}.pdf" in output
    _, trips = expeditions.records()
    assert expeditions.dates(trips["HOT-358"]) == "2025-09"
    assert expeditions.dates(trips["HOT-366"]) == "2026-09-16–21"
    for key, new in [("role", "Scheduled"), ("cruise", "367"), ("start_month", "2020-01")]:
        with pytest.raises(ValueError):
            ocean.cruise_log([*rows[:-1], {**rows[-1], key: new}])


def test_spots_coverage():
    sites = ocean.rows("spots.csv")
    assert len(sites) == 12
    assert max(int(site["start_year"]) for site in sites) == 2013
    assert min(int(site["end_year"]) for site in sites) == 2015
    assert max(sites, key=lambda r: int(r["visits"]))["site"] == "ALOHA"
    with pytest.raises(ValueError):
        ocean.spots_chart([*sites, sites[0]])


def test_whots_depth_axis():
    rows = ocean.rows("whots-depths.csv")
    assert Counter(r["instrument"] for r in rows) == {"MicroCAT": 16, "VMCM": 2, "ADCP": 2}
    assert [float(r["depth_m"]) for r in rows if r["instrument"] == "ADCP"] == [47.5, 125]
    chart = ocean.whots_chart(rows)
    depth_positions = [float(point.get("cy")) for point in chart.findall("circle")]
    assert len(depth_positions) == 16
    assert sorted(depth_positions) == depth_positions
    with pytest.raises(ValueError):
        ocean.whots_chart(rows[::-1])


def test_wave_leads():
    rows = ocean.rows("aloha-waves.csv")
    assert [int(r["lead_hours"]) for r in rows] == list(range(0, 157, 3))
    lowest = min(rows, key=lambda r: float(r["htsgw_m"]))
    assert (lowest["htsgw_m"], lowest["lead_hours"], lowest["valid_utc"]) == (
        "2.29",
        "114",
        "2026-12-14T06:00:00Z",
    )
    assert (rows[0]["htsgw_m"], rows[-1]["htsgw_m"]) == ("3.97", "2.41")
    for key, bad in [
        ("cycle_utc", rows[2]["valid_utc"]),
        ("valid_utc", rows[1]["valid_utc"]),
        ("lead_hours", "1"),
        ("longitude", "158"),
        ("htsgw_m", "nan"),
    ]:
        with pytest.raises(ValueError):
            ocean.waves_chart([{**rows[0], key: bad}, *rows[1:]])


def test_deterministic_exports(monkeypatch, tmp_path):
    monkeypatch.setattr(ocean, "OUT", tmp_path / "downloads")
    monkeypatch.setattr(ocean, "INC", tmp_path / "include")
    ocean.build()
    first = {p.name: p.read_bytes() for p in ocean.OUT.iterdir()}
    fragments = {p.name: p.read_bytes() for p in ocean.INC.iterdir()}
    assert "11.9 km" in fragments["_buoys.md"].decode("utf-8")
    assert "0.1140 m/s" in fragments["_pairs.md"].decode("utf-8")
    assert set(first) == set(ocean.EXPORTS)
    assert (ocean.INC / "_cruises.md").read_text(encoding="utf-8").count(
        'class="sailing"'
    ) == len(expeditions.roster())
    for name, data in first.items():
        if name.endswith(".svg"):
            chart = ET.fromstring(data)
            assert chart.findtext("{*}title") and chart.findtext("{*}desc")
            assert not chart.findall(".//{*}script")
        elif name == "hot-cruises.csv":
            assert data == expeditions.cruise_csv()
            assert data.startswith(
                (ocean.DATA / name).read_bytes().splitlines()[0] + b",program"
            )
        else:
            assert data == (ocean.DATA / name).read_bytes()
    ocean.build()
    assert first == {p.name: p.read_bytes() for p in ocean.OUT.iterdir()}
    assert fragments == {p.name: p.read_bytes() for p in ocean.INC.iterdir()}


def test_wave_maps():
    waves = ocean.rows("aloha-waves.csv")
    grid = ocean.rows("aloha-grid.csv")
    # Values read independently from the GRIB2 fields for 0 and 114 hours.
    for field, high, north, south in (
        ("htsgw_0h_m", 4.13, 3.97, 2.56),
        ("htsgw_114h_m", 2.38, 2.29, 1.57),
    ):
        values = {
            (float(p["latitude"]), float(p["longitude"])): float(p[field])
            for p in grid
            if p[field]
        }
        assert len(values) == 136
        assert max(values.values()) == high
        assert values[22.75, -158] == north
        assert values[21, -158] == south
        assert (21.5, -158) not in values
    assert len(ocean.wave_maps(grid, waves).findall("svg")) == 2
    with pytest.raises(ValueError):
        ocean.wave_maps(grid[::-1], waves)
    with pytest.raises(ValueError):
        ocean.wave_maps(grid, [{**waves[0], "htsgw_m": "0.00"}, *waves[1:]])


def test_added_expedition_updates_summary_timeline_and_homepage(tmp_path, monkeypatch):
    rows = expeditions.roster()
    newer = [
        *rows,
        {"cruise": "9999", "start_month": "2099-09", "role": "Participant", "vessel": "Test"},
    ]
    monkeypatch.setattr(expeditions, "roster", lambda: newer)
    monkeypatch.setattr(metadata, "INC", tmp_path)
    metadata.sailings()
    assert "through HOT-9999" in (tmp_path / "_sailings.md").read_text()
    output = ocean.cruise_log(newer, [])
    assert 'id="cruise-HOT-9999"' in output
    assert f"{len(newer)} HOT cruises" in output
    assert 'data-year="2099"' in output
    career, _ = metadata.read_records()
    assert any(f"{len(newer)} HOT cruises" in row["summary"] for row in career["cruises"])
    with pytest.raises(ValueError, match="Cruise details"):
        expeditions.records([r for r in rows if r["cruise"] != "338"])


def test_fictional_chart_locks_scale_and_names_each_velocity():
    pairs = [{"lead_h": 3, "forecast_uv": [-0.2, 0.1], "observed_uv": [0.2, 0.1]}]
    doc = ocean.component_chart(pairs)
    # The two panels use the same 400 px per m/s. Ignore legend symbols.
    squares = doc.findall("rect")[-2:]
    circles = doc.findall("circle")[-2:]
    gaps = [
        float(o.get("cx")) - float(f.get("x")) - 6
        for f, o in zip(squares, circles, strict=True)
    ]
    assert gaps == [160, 0]
    assert "Synthetic" in doc.findtext("title")
    with pytest.raises(ValueError, match="outside"):
        ocean.component_chart([{**pairs[0], "observed_uv": [0, 0.46]}])


def test_teaching_cast():
    assert column.sample(0) == pytest.approx((25.5, 35.1758), abs=0.001)
    assert column.sample(335)[0] == pytest.approx(13.5)
    assert round(column.sample(4800)[1], 2) == 34.68
    for z in (-1, 4801, float("nan")):
        with pytest.raises(ValueError):
            column.sample(z)
    svg = ET.fromstring(column.profile())
    lines = svg.findall("{http://www.w3.org/2000/svg}polyline")
    assert len(lines) == 2
    for i, line in enumerate(lines):
        points = [tuple(map(float, x.split(","))) for x in line.get("points").split()]
        assert len(points) == 97
        for z, _ in column.LEVELS:
            x1, x2, y = column.coord(z)
            assert points[z // 50] == pytest.approx(((x1, x2)[i], y), abs=0.051)
