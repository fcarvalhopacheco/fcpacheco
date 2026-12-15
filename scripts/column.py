"""A schematic cast. All curves come from explicit teaching functions of geometric depth."""

from inspect import getsource
from math import exp
from pathlib import Path

LEVELS = (
    (
        0,
        "At the surface, sunlight warms the water. Wind can mix that heat through the upper layer.",
    ),
    (
        100,
        "Here the temperature begins to fall quickly. A cast shows where that change occurs.",
    ),
    (500, "The water is cooler here. The dashed salinity curve is approaching its minimum."),
    (1000, "In this example salinity has begun to rise again, even as the water gets colder."),
    (
        2500,
        "The temperature changes slowly here. A bottle sample gives a separate check on salinity.",
    ),
    (4800, "The example cast ends here. The seafloor could be much deeper."),
)


def sample(z):
    if not 0 <= z <= 4800:
        raise ValueError("Choose a depth from 0 to 4800 m")
    temperature = 1.5 + 24 / (1 + (z / 335) ** 1.65)
    surface = 0.55 * exp(-z / 270)
    minimum = 0.54 * exp(-(((z - 690) / 455) ** 2))
    salinity = 34.68 + surface - minimum
    return temperature, salinity


def coord(z):
    t, s = sample(z)
    return (76 + t / 30 * 154, 284 + (s - 34) / 1.5 * 154, 55 + 208 * z / 4800)


def profile():
    parts = [
        '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 456 284" role="img" aria-labelledby="cast-title cast-description">',
        '<title id="cast-title">Synthetic temperature and practical salinity profiles</title>',
        '<desc id="cast-description">Depth increases downward to 4,800 metres. Temperature drops most in the upper ocean. Practical salinity first drops, then rises toward 34.68.</desc>',
        '<g font-family="Public Sans, sans-serif" fill="#ecf9fa" font-size="14">',
        '<text x="76" y="18" font-weight="650">Temperature (°C)</text>',
        '<text x="284" y="18" font-weight="650">Practical salinity</text>',
        '<g fill="#cae8ed" font-size="13">',
        '<text x="0" y="18">Depth<tspan x="0" dy="19">(m)</tspan></text>',
    ]
    for x, s in [
        (76, "0"),
        (153, "15"),
        (230, "30"),
        (284, "34"),
        (361, "34.75"),
        (438, "35.5"),
    ]:
        parts.append(
            f'<text text-anchor="middle" x="{x}" y="43">{s}</text><path stroke="#e8fafa" stroke-opacity=".15" d="M{x} 55v208"/>'
        )
    for d in (0, 1000, 2000, 3000, 4000, 4800):
        y = coord(d)[2]
        parts.append(
            f'<text x="0" y="{y + 5:.2f}">{d:,}</text><path stroke="#e5ffff" stroke-opacity=".23" d="M70 {y:.2f}H444"/>'
        )
    parts.append("</g></g>")
    for i, style in enumerate(('stroke="#ffbc78"', 'stroke="#83ece0" stroke-dasharray="7 4"')):
        points = " ".join(f"{coord(z)[i]:.1f},{coord(z)[2]:.1f}" for z in range(0, 4801, 50))
        parts.append(
            f'<polyline fill="none" {style} points="{points}" stroke-linecap="round" stroke-width="3"/>'
        )
    parts.append("</svg>")
    return "".join(parts)


def cast():
    initial_depth = 1000
    initial_t, initial_s = sample(initial_depth)
    initial_note = dict(LEVELS)[initial_depth]
    rows = []
    controls = []
    for z, note in LEVELS:
        t, s = sample(z)
        x1, x2, y = coord(z)
        checked = " checked" if z == initial_depth else ""
        rows.append(f"<li>{z:,} m · {t:.1f} °C · salinity {s:.2f}</li>")
        controls.append(
            f'<label><input type="radio" name="cast-level" value="{z:,}" data-temp="{t:.1f}" data-salt="{s:.2f}" data-note="{note}" data-y="{100 * y / 284:.4f}%" data-x1="{100 * x1 / 456:.4f}%" data-x2="{100 * x2 / 456:.4f}%"{checked}><span>{z:,}</span></label>'
        )
    return f"""<div class="cast" role="group" aria-label="Explore a synthetic CTD cast">
<div class="cast-water">
<div class="cast-plot">{profile()}
<div class="cast-indicator" hidden><i></i><i></i></div>
<div class="cast-cable" hidden><img src="assets/rosette.svg" alt="Sampling bottles in a rosette with sensors mounted below." width="200" height="216"></div>
</div>
<div class="cast-console">
<div class="cast-label">Water column · Synthetic example</div>
<fieldset hidden><legend>Choose a depth (m)</legend><div>{"".join(controls)}</div></fieldset>
<div class="cast-output" aria-live="polite" aria-atomic="true">
<div class="cast-numbers"><span><b data-depth>{initial_depth:,}</b>Depth (m)</span><span><b data-temp>{initial_t:.1f}</b>Temp. (°C)</span><span><b data-salt>{initial_s:.2f}</b>Practical salinity</span></div>
<p data-note>{initial_note}</p></div>
<details><summary>How to read this cast</summary>
<p>Read from the surface down. The solid line shows temperature. The dashed line shows practical salinity, a dimensionless quantity. These curves come from two teaching equations. The cable and instruments are drawn larger for visibility.</p>
<p>A real CTD measures conductivity, temperature and pressure. Depth in metres is estimated from pressure and latitude. This illustration uses depth directly.</p>
<ul>{"".join(rows)}</ul>
<a href="projects/hot/index.html#salinity">How I check a sample</a> · <a href="sources.html#cast-model">Equations</a></details>
</div></div></div>
<script defer src="assets/column.js"></script>"""


def build(directory: Path):
    (directory / "_column.md").write_text("```{=html}\n" + cast() + "\n```\n", encoding="utf-8")
    source = "```python\nfrom math import exp\n\n" + getsource(sample) + "```\n"
    (directory / "_equations.md").write_text(source, encoding="utf-8")
