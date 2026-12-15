"""Editable illustrations for Quarto. Local reviewed data only, no network or runtime plotter."""

import json
from datetime import date, datetime, timedelta
from html import escape
from pathlib import Path

from catalog import ROOT
from ocean import MONTHS, rows, wave_points
from whots_media import player

ART = ROOT / "templates" / "science"
DRAWINGS = ("buoy", "instruments", "salinity", "swell", "oxygen", "sample", "journey")
TABLES = ("whots-depths.csv", "aloha-waves.csv", "spots.csv")
VIEWS = (
    "mooring",
    "coverage",
    "whots-film",
    "salinity",
    "forecast",
    "shared-years",
    "oxygen",
    "sample",
    "journey",
)


def drawing(name):
    return (ART / (name + ".svg")).read_text(encoding="utf-8").strip()


def svg(key, size, title, desc, content):
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {size}" '
        f'role="img" aria-labelledby="{key}-title" aria-describedby="{key}-desc">'
        f'<title id="{key}-title">{escape(title)}</title>'
        f'<desc id="{key}-desc">{escape(desc)}</desc>{content}</svg>'
    )


def waterline(samples):
    """Two units per metre in the upper ocean. Explicit break before deep hardware."""
    grid = []
    for depth in (0, 40, 80, 120, 160):
        y = depth * 2
        grid.append(
            f'<path d="M74 {y}H391" stroke="#b3e0ec" stroke-opacity=".22"/>'
            f'<text x="62" y="{max(15, y + 5)}" text-anchor="end">{depth} m</text>'
        )
    symbols = []
    for r in samples:
        z, instrument = r["depth_m"], r["instrument"]
        y = float(z) * 2
        if instrument == "MicroCAT":
            body = '<path d="M-2 0h14" stroke="#dee9ec" stroke-width="1.5"/><rect x="3.5" y="-3.5" width="6" height="7" rx="1.2" fill="#ffb15d" stroke="#6e390c"/>'
        elif instrument == "VMCM":
            body = '<path d="M0-3h-22v6H0zm-10 0v6" fill="#6dd7d3" stroke="#d1edee"/><path d="M-13-7l-8 14m3-14 3 14" stroke="#e0f6f2" stroke-width="1.6"/>'
        elif instrument == "ADCP":
            body = (
                '<path d="M-18 0L-48-72H9L-10 0" fill="#86e9d6" fill-opacity=".11"/>'
                '<path d="M-18 0l-30-72M-10 0L9-72" stroke="#70e9dd" stroke-dasharray="4 3" stroke-width="1.6"/>'
                '<path d="M0 0h-23l4 11H-7l2-11M-23 0l6-5h7l5 5" fill="#ff8c36" stroke="#fff1d1" stroke-width="1.4"/>'
            )
        else:
            raise ValueError(instrument)
        symbols.append(
            f'<g transform="translate(200 {y:g})" data-select="z{z}">'
            + body
            + '<rect x="-24" y="-4" width="36" height="8" fill="transparent"/></g>'
        )
    labels = []
    for key, y, ny, label in (
        ("z10", 20, 30, "VMCM"),
        ("z47.5", 95, 97, "600 kHz"),
        ("z85", 170, 169, "MicroCAT"),
        ("z125", 250, 250, "300 kHz"),
        ("z155", 310, 299, "155 m"),
    ):
        labels.append(
            f'<g data-select="{key}" transform="translate(0 {ny})">'
            f'<path d="M215 {y - ny}L250 0h18" stroke="#99c6ce" fill="none"/>'
            '<rect x="251" y="-17" width="145" height="34" fill="transparent"/>'
            f'<text x="277" y="5">{label}</text></g>'
        )
    floats = "".join(
        f'<circle cx="{x}" cy="{y}" r="3.8" fill="#b3dfbd" stroke="#edf0d0"/>'
        for x in (194, 206)
        for y in (370, 379, 388)
    )
    return svg(
        "line",
        "400 474",
        "WHOTS-19 mooring from the surface to the anchor",
        "The upper 160 metres have sixteen conductivity and temperature sensors, two current meters and two upward-looking profilers. A break leads to flotation, two deep sensors, twin acoustic releases and the anchor.",
        f"""<g fill="#e0f3f5" font-family="Public Sans, sans-serif" font-size="16">
<path d="M67 0h84L77 298H0V139Z" fill="#c0f7ff" opacity=".035"/>
<path d="M311 0h19L215 317h-48Z" fill="#c0f7ff" opacity=".046"/>
{"".join(grid)}
<path d="M153 0L200 12 247 0M200 12V336m0 20v104" fill="none" stroke="#c5e0df" stroke-width="1.7"/>
<g data-select="surface"><path d="M168 0h7v10h-7zm56 0h7v10h-7z" fill="#fea857" stroke="#fef3dd"/></g>
{"".join(symbols)}{"".join(labels)}
<g class="depth-pin" pointer-events="none" transform="translate(0 95)">
<path d="M82 0H166" stroke="#fff2cd" stroke-width="2"/>
<path d="M178 0l-12-6v12z" fill="#fff2cd"/>
<circle cx="194" r="21" stroke="#ffcb84" stroke-width="1.5" fill="none"/>
</g>
<path d="M73 347l54-6 48 6 50-6 48 6 55-6 64 6m-319 7 54-6 48 6 50-6 48 6 55-6 64 6" stroke="#99bac6" fill="none"/>
<text x="10" y="356" font-size="13" fill="#b0cbd2">BREAK</text>
<g data-select="deep">{floats}
<path d="M191 393h6v13h-6zm12 0h6v13h-6z" stroke="#d4eef0" fill="#ff9d48"/>
<path d="M213 378h34m-34 22h34" stroke="#a1c6ce"/>
<text x="255" y="383">Flotation</text><text x="255" y="406">Deep pair</text></g>
<g data-select="anchor"><path d="M200 411l-8 5v19l8 6 8-6v-19z" fill="#15374b" stroke="#d3eeed"/>
<path d="M188 416h8v19h-8zm16 0h8v19h-8z" stroke="#d3eeed" fill="#4d99a6"/>
<path d="M186 450h28l7 10h-42z" stroke="#cfdee2" fill="#5c7d8c"/>
<path d="M216 426h31M224 455h23" stroke="#a1c6ce"/><text x="255" y="431">Releases</text>
<text x="255" y="457">Anchor</text></g>
<path d="M0 457l31-3 32 4 31-1 50 5 78-2 32 3 111-2 35-6v20H0Z" fill="#285169"/>
<path d="M0 457l31-3 32 4 31-1 50 5 78-2 32 3 111-2 35-6" fill="none" stroke="#6496a2"/>
<text x="14" y="434" fill="#b2cfdb" font-size="15">Seafloor</text>
<text x="14" y="451" fill="#b2cfdb" font-size="15">4,705 m</text></g>""",
    )


def stations(samples):
    """key, symbol, location, heading, interval, interpretation, vertical SVG position."""
    yield (
        "weather",
        "Weather",
        "Tower",
        "ASIMET",
        "Wind sensors · 2.64 m above deck",
        "Two sets of weather instruments measure wind, radiation, rain and the state of the air. Together with sea surface temperature these help estimate exchanges of heat and momentum.",
        -50,
    )
    yield (
        "surface",
        "Surface",
        "0.8–1.1 m",
        "Hull thermometers",
        "Every 60 s",
        "Five SBE-56 loggers measure the temperature just below the surface. Compare these with the air temperature above the deck to study the air–sea boundary.",
        4,
    )
    for row in samples:
        z, kind, dt = row["depth_m"], row["instrument"], int(row["interval_s"])
        unit = f"Inventory interval · {dt} s"
        if kind == "ADCP":
            freq, bins, stop = {
                "47.5": (600, 2, "Logging stopped on March 25, 2024."),
                "125": (300, 4, "Logging continued until recovery."),
            }[z]
            name = f"{freq} kHz ADCP"
            unit = f"{dt // 60} min per ensemble · {bins} m bins"
            note = f"This profiler looks up. It combines sound pulses to estimate currents in {bins} m layers above the instrument. {stop}"
        elif kind == "VMCM":
            name = "VMCM"
            note = "Two rotors measure perpendicular components of the flow at this level. Together they give the horizontal current vector at a single point."
        elif kind == "MicroCAT":
            name = "SBE-37 MicroCAT"
            note = "Conductivity and temperature help us calculate practical salinity. A pressure measurement or estimate locates the sample in the moving water column."
            if z in {"7", "15", "45"}:
                note = "The deployment inventory and the annual report list different intervals here. Check the recorded times before averaging these conductivity and temperature measurements."
            if z == "105":
                note = "This MicroCAT did not log pressure or conductivity. Temperature alone cannot give us practical salinity. Installation does not guarantee a usable record."
        else:
            raise ValueError(kind)
        yield ("z" + z, kind, z + " m", name, unit, note, float(z) * 2)
    yield (
        "deep",
        "MicroCAT",
        "39 m above anchor",
        "Deep MicroCATs",
        "Two instruments · 300 s",
        "A pair of instruments near the bottom measures conductivity, temperature and pressure. Here the distance is measured up from the anchor, unlike the nominal depths near the surface.",
        399,
    )
    yield (
        "anchor",
        "Anchor",
        "Seafloor",
        "Anchor and releases",
        "Site depth · 4,705 m",
        "The weight holds the line in place. During recovery, acoustic releases separate the mooring from the anchor. Glass floats help bring the deep end back to the surface.",
        433,
    )


def mooring():
    data = rows("whots-depths.csv")
    items = list(stations(data))
    options = []
    initial = "z47.5"
    for key, kind, z, name, interval, note, y in items:
        selected = " selected" if key == initial else ""
        choice = {
            "weather": "Weather tower",
            "surface": "Hull sensors",
            "deep": "Deep sensors",
            "anchor": "Anchor",
        }.get(key, f"{z} · {kind}")
        options.append(
            f'<option value="{key}" data-kind="{kind}" data-y="{y:g}" data-title="{escape(name)}" '
            f'data-unit="{escape(interval)}" data-note="{escape(note)}"{selected}>{choice}</option>'
        )
    _, _, _, title, unit, note, _ = next(r for r in items if r[0] == initial)
    return f"""<div class="field-scene wh-station" data-mooring>
<div class="wh-sky">
<div class="wh-tower" data-select="weather">{drawing("buoy")}</div>
<div class="wh-stamp"><span class="field-tag">Station ALOHA · 2023–24</span><strong>WHOTS-19</strong><span>Air–sea observations</span></div>
</div>
<div class="wh-ocean">
<div class="wh-line">{waterline(data)}</div>
<div class="wh-console">
<div class="wh-controls" hidden>
<label for="wh-depth">Explore the mooring</label>
<div><button type="button" aria-label="Shallower instrument" data-step="-1">↑</button>
<select id="wh-depth">{"".join(options)}</select>
<button type="button" aria-label="Deeper instrument" data-step="1">↓</button></div></div>
{drawing("instruments")}
<div class="wh-readout" role="status" aria-atomic="true">
<strong data-read="title">{title}</strong>
<span data-read="unit">{unit}</span>
<p data-read="note">{note}</p></div>
<a href="#observations">Check the recovered record ↓</a>
</div></div>
</div>"""


def coverage():
    """Logging windows clipped to deployment days, from WHOTS-19 Data Report §3."""
    start, stop, end = date(2023, 6, 17), date(2024, 3, 25), date(2024, 6, 6)
    frac = (stop - start) / (end - start)
    return f"""<div class="record-window" role="img" aria-label="WHOTS-19 logging windows. From June 17, 2023, the 47.5 m ADCP logged until March 25, 2024, and the 125 m ADCP logged to recovery on June 6, 2024.">
<div><b>47.5 m · 600 kHz</b><span>25 Mar 2024</span></div>
<div class="record-axis"><i style="width:{frac:.4%}"></i></div>
<div><b>125 m · 300 kHz</b><span>6 Jun 2024</span></div>
<div class="record-axis"><i></i></div>
<small>Logging since June 17, 2023 · Bars show time span, including any gaps.</small></div>"""


def salinity():
    return f"""<div class="field-scene salt-check" data-salinity>
<div class="salt-view">{drawing("salinity")}</div>
<div class="salt-steps" hidden role="group" aria-label="Trace the bottle and sensor measurements">
<button type="button" data-part="sensor">1 · Sensors</button>
<button type="button" data-part="sample">2 · Bottle</button>
<button type="button" data-part="lab">3 · Lab</button>
<button type="button" data-part="compare">4 · Compare</button>
</div>
<div class="salt-reading" aria-live="polite">
<p data-explain="sensor">A sample starts with a time and a place. The CTD records conductivity, temperature and pressure as it moves through the water. We use those readings to calculate practical salinity.</p>
<p data-explain="sample" hidden>On the way up, a Niskin bottle closes around a parcel of water. We match the bottle to the CTD readings at closure. A reading from the way down could come from different water.</p>
<p data-explain="lab" hidden>Back on deck, we draw water into a rinsed glass bottle and seal it. We standardize the lab salinometer with reference seawater, then measure the sample’s conductivity ratio. That gives us a second estimate of salinity.</p>
<p data-explain="compare" hidden>Subtract the CTD value at closure from the bottle value. Try lowering just the bottle value by 0.001. What happens to the sign?</p>
</div>
<div class="salt-pair" hidden>
<div class="field-tag">Practice values · Practical salinity (PSS-78)</div>
<div class="salt-math">
<label>Bottle<input inputmode="decimal" autocomplete="off" maxlength="7" value="35.000" id="bottle-sp" aria-describedby="sp-help"></label>
<b aria-hidden="true">−</b>
<label>CTD<input inputmode="decimal" autocomplete="off" maxlength="7" value="35.000" id="ctd-sp" aria-describedby="sp-help"></label>
<b aria-hidden="true">=</b>
<output for="bottle-sp ctd-sp" aria-live="polite"><strong>0.000</strong> <span>Equal values</span></output>
</div>
<small id="sp-help">Use up to four decimal places. Practical salinity has no units. These values are for arithmetic practice only.</small></div>
</div>"""


def forecast():
    data = rows("aloha-waves.csv")
    points = wave_points(data)
    index = min(range(len(points)), key=lambda i: points[i][2])
    frames = []

    def stamp(t):
        return f"{t.day} {MONTHS[t.month - 1]} · {t.hour:02d}:00"

    for row, (x, y, value) in zip(data, points, strict=True):
        t = datetime.fromisoformat(row["valid_utc"])
        frames.append(
            (
                row["lead_hours"],
                f"{value:.2f} m",
                stamp(t) + " UTC",
                stamp(t - timedelta(hours=10)) + " HST",
                x,
                y,
            )
        )
    lead, height, utc, hst, _, _ = frames[index]
    return f"""<div class="wave-sky">
<div><span class="field-tag">One wave</span>Measure from trough to crest. A sea state combines many different waves.</div>
{drawing("swell")}</div>
<div class="wave-tools" data-frames="{escape(json.dumps(frames, separators=(",", ":")))}">
<div class="wave-time"><div><span>Significant wave height</span><strong data-height>{height}</strong></div>
<div><span>Forecast valid at</span><b data-utc>{utc}</b><b data-hst>{hst}</b></div></div>
<label for="lead" hidden>Lead time <b data-lead>+{lead} h</b>
<input id="lead" type="range" min="0" max="{frames[-1][0]}" step="3" value="{lead}"></label></div>"""


def shared_years():
    sites = sorted(rows("spots.csv"), key=lambda entry: entry["site"])
    low = min(int(s["start_year"]) for s in sites)
    high = max(int(s["end_year"]) for s in sites)

    def choice(label, default):
        options = []
        for site in sites:
            selected = " selected" if site["site"] == default else ""
            options.append(
                f'<option data-first="{int(site["start_year"])}" data-last="{int(site["end_year"])}" '
                f'data-visits="{int(site["visits"])}"{selected}>{escape(site["site"])}</option>'
            )
        return f"""<div class="site-duration">
<label>{label} <select>{"".join(options)}</select></label>
<span data-history></span><div class="site-axis" aria-hidden="true"><i></i><b></b></div></div>"""

    return f"""<div class="field-scene spot-compare" data-start="{low}" data-end="{high}" hidden>
<div class="time-key"><span>{low}</span><span>Years in the SPOTS pilot</span><span>{high}</span></div>
{choice("First site", "ALOHA")}{choice("Second site", "K2")}
<div class="spot-overlap" role="status" aria-atomic="true"><strong></strong><span></span></div>
<small>The hatched interval is the overlap of the two date ranges. Counts include all visits at each site. An individual year can have gaps.</small></div>"""


def journey():
    """Four adjacent views on wide screens, two per row on a phone."""
    places = (
        ("Brazil", "Changing shorelines"),
        ("Australia", "Tidal transport"),
        ("Bermuda", "Hydrostation S"),
        ("Hawaiʻi", "Station ALOHA"),
    )
    # Each window shows one quarter of the same vector panorama.
    views = "".join(
        f'<li><svg aria-hidden="true" viewBox="{i * 200} 0 200 173" overflow="hidden">'
        '<use href="#places-strip" width="800" height="173"/></svg>'
        f"<b>{place}</b><span>{subject}</span></li>"
        for i, (place, subject) in enumerate(places)
    )
    return f"""<div class="field-scene journey">
<svg aria-hidden="true" class="art-key"><defs><g id="places-strip">{drawing("journey")}</g></defs></svg>
<ol>{views}</ol></div>"""


def build(directory: Path):
    for name, function in {
        "mooring": mooring,
        "coverage": coverage,
        "whots-film": player,
        "salinity": salinity,
        "forecast": forecast,
        "shared-years": shared_years,
        "oxygen": lambda: drawing("oxygen"),
        "sample": lambda: drawing("sample"),
        "journey": journey,
    }.items():
        value = function()
        (directory / ("_" + name + ".md")).write_text(
            "```{=html}\n"
            + value
            + (
                '\n<script defer src="../../assets/field.js"></script>'
                if name in {"mooring", "salinity"}
                else '\n<script defer src="../../assets/plots.js"></script>'
                if name in {"forecast", "shared-years"}
                else ""
            )
            + "\n```\n",
            encoding="utf-8",
        )
