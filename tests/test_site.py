"""Integration assertions for Quarto's actual website output."""

import hashlib
import json
from collections import Counter
from pathlib import Path
from urllib.parse import urljoin
from xml.etree import ElementTree

import jsonschema
import pytest
from bs4 import BeautifulSoup

from catalog import ROOT, public_records, read_records
from lessons import CDN, KERNEL, LESSONS, index_url, wheel_index
from metadata import BASE, documents, frontmatter, load_content
from render import DEFERRED

SITE = Path("_site")


def html(path):
    return BeautifulSoup((SITE / path).read_text(), "html.parser")


def urls(doc, section, relative):
    return [
        urljoin(BASE + relative, el["href"]) for el in doc.select(section + " .listing-title a")
    ]


def test_quarto_guide_shows_an_editable_document():
    guide = html("getting-started/quarto.html")
    literal = next(
        block.get_text()
        for block in guide.select("main pre")
        if "title: Three practice readings" in block.get_text()
    )
    assert "```{python}" in literal and "#| label: fig-readings" in literal
    assert r"$\bar{T}" in literal
    assert "plt.show()" in literal and ".cell-output" not in literal


def test_site_identity_and_discovery():
    assert (SITE / ".nojekyll").is_file()
    home = html("index.html")
    graph = json.loads(home.select_one('script[type="application/ld+json"]').string)["@graph"]
    assert graph[0]["@id"].startswith("https://orcid.org/")
    assert {g["url"] for g in graph if g["@type"] == "LearningResource"} == {
        BASE + "tutorials/" + slug + "/" for slug in LESSONS
    }
    search = json.loads((SITE / "search.json").read_text())
    assert "SQLite" in " ".join(r["text"] for r in search)
    assert "Sitemap: " + BASE + "sitemap.xml" in (SITE / "robots.txt").read_text()
    for file in documents():
        path = file.relative_to(ROOT).with_suffix(".html").as_posix()
        if frontmatter(file).get("draft"):
            assert not (SITE / path).exists()
            continue
        doc = html(path)
        assert doc.select_one("html")["lang"] == frontmatter(file).get("lang", "en")
        assert doc.select_one('meta[name="generator"]')["content"].startswith("quarto-")
        assert doc.select_one('link[rel="canonical"]')["href"] == BASE + path.removesuffix(
            "index.html"
        )
        assert doc.select_one("#quarto-search") and doc.select_one(
            ".quarto-color-scheme-toggle"
        )
        assert len(doc.select("main h1")) == 1
        assert doc.select_one('meta[name="description"]')
        deferred = [
            node["src"].split("site_libs/")[-1]
            for node in doc.select('head script[defer][src*="site_libs/"]')
        ]
        assert deferred == list(DEFERRED), path
        # The two themes share one science stylesheet, scoped to project articles.
        styles = doc.select('link[rel="stylesheet"][href$="assets/science.css"]')
        assert [urljoin(BASE + path, link["href"]) for link in styles] == (
            [BASE + "assets/science.css"] if path.startswith("projects/") else []
        ), path
        assert doc.select_one('link[rel="stylesheet"][href$="assets/fonts.css"]'), path
        # One early request per primary font. Quarto must preserve the project
        # prefix even in a deeply nested article and when served at local root.
        fonts = doc.select('link[rel="preload"][as="font"]')
        assert len(fonts) == 2 and all(
            "crossorigin" in font.attrs and not font["href"].startswith("/") for font in fonts
        ), path
        assert {urljoin(BASE + path, font["href"]) for font in fonts} == {
            BASE + f"assets/fonts/{family}-latin-wght-normal.woff2"
            for family in ("public-sans", "source-serif-4")
        }, path
        depth = 0
        for heading in doc.select("main :is(h1,h2,h3,h4,h5,h6)"):
            level = int(heading.name[1])
            assert level <= depth + 1, (path, heading.get_text(strip=True))
            depth = level
        for table in doc.select("main table"):
            assert table.select("thead th"), path
            parent = table.find_parent("figure")
            caption = table.find("caption") or (parent and parent.find("figcaption"))
            assert (caption and caption.get_text(strip=True)) or table.get("aria-label"), path
        assert not doc.select("[data-records]")
        assert ".qmd" not in " ".join(a["href"] for a in doc.select("footer a[href]"))
        assert not any(e.get_text(strip=True).startswith("../") for e in doc.select("h1,h2,h3"))


def test_browser_dependency_index():
    labs = SITE / "labs"
    config = json.loads((labs / "jupyter-lite.json").read_bytes())["jupyter-config-data"]
    assert (
        "@jupyterlite/application-extension:service-worker-manager"
        in config["disabledExtensions"]
    )
    kernel = config["litePluginSettings"][KERNEL]
    assert kernel["disablePyPIFallback"] is True
    assert kernel["pyodideUrl"] == CDN + "pyodide.mjs"
    assert kernel["pyodideUrl"] in (SITE / "assets/sampling-worker.js").read_text()
    index = (labs / "extras/all.json").read_bytes()
    assert index == wheel_index()
    assert index_url(index) in kernel["pipliteUrls"]
    schema_path = (
        labs
        / "extensions/@jupyterlite/pyodide-kernel-extension/static/schema/piplite.v0.schema.json"
    )
    schema = json.loads(schema_path.read_bytes())
    for payload in (index, wheel_index(local=True)):
        jsonschema.validate(json.loads(payload), schema)


def test_lesson_rendering_and_runtimes():
    for lesson in LESSONS:
        doc = html(f"tutorials/{lesson}/index.html")
        link = doc.select_one('a[href*="labs/notebooks/"]')
        assert link["href"].endswith("labs/notebooks/index.html?path=" + lesson + ".ipynb")
        notebook = json.loads((SITE / f"downloads/{lesson}.ipynb").read_text())
        assert len(doc.select(".cell[data-execution_count]")) == sum(
            c["cell_type"] == "code" for c in notebook["cells"]
        )
        assert not doc.select(".cell-output-error")
        assert doc.select_one('a[role="doc-biblioref"]') and doc.select_one("#refs")
        assert "QUARTO_PYTHON" not in doc.select_one("main").get_text()
        assert (SITE / f"labs/files/{lesson}.ipynb").is_file()
        assert doc.select_one('a[download$=".qmd"]')
    doc = html("tutorials/sampling/index.html")
    assert "A probability: 0.636409" in doc.get_text()
    assert "1273" in doc.get_text()
    assert doc.select_one("#eq-softmax math")
    assert doc.select_one('a.quarto-xref[href="#eq-softmax"]')
    assert doc.select_one('a.quarto-xref[href="#fig-distribution"]')
    assert doc.select_one("#fig-distribution img[alt]")["alt"]
    assert doc.select_one("#ref-holtzman2020")
    assert doc.select_one('a[role="doc-biblioref"]')
    assert html("research/index.html").select_one("#tbl-stations table")
    assert (SITE / "labs/notebooks/index.html").is_file()
    assert (SITE / "assets/sampling-worker.js").is_file()


def test_ics601_schedule():
    course = html("academic/ics601/index.html")
    rows = course.select("#listing-seminar-list tbody tr")
    names = [
        "David Lim",
        "Thomas Decloedt",
        "Anthony Maisonet",
        "Meilin Zhan",
        "Charles Dickens",
        "Francisco Gonzalez",
        "Sanjiv Nathwani",
        "Mahdi Belcaid",
        "Shivam Kishore",
    ]
    assert [r.select_one(".listing-speaker").get_text(strip=True) for r in rows] == names
    assert [r.select_one(".listing-date").get_text(strip=True) for r in rows] == [
        "Sep 9",
        "Sep 16",
        "Sep 30",
        "Oct 7",
        "Oct 14",
        "Oct 21",
        "Nov 18",
        "Dec 2",
        "Dec 8",
    ]
    assert "Schedule entry only" not in course.get_text()
    assert rows[-1].select_one('a[href*="shivam-kishore"]')
    reflection = html("academic/ics601/shivam-kishore/index.html")
    section = reflection.select_one("main #my-reflection")
    assert section.find("h2") and section.select_one("p")
    paragraph = section.select_one("p")
    assert "five to eight different agencies" in paragraph.get_text()
    assert "METS-RCN" in paragraph.get_text()
    assert paragraph.select_one('a[role="doc-biblioref"][href="#ref-seminar"]')
    assert "Kishore" in reflection.select_one("#ref-seminar").get_text()
    assert section.select_one('a[href*="projects/mets/"]')
    assert section.select_one('a[href*="projects/cf/"]')
    assert reflection.select_one('.page-navigation a[href*="mahdi-belcaid"]')
    assert reflection.select_one('.page-navigation a[href*="portfolio-development"]')
    assert reflection.select_one('#quarto-sidebar a[href*="shivam-kishore"]')
    archive = html("academic/ics601/david-lim/index.html")
    assert "Scott Nicolas" in archive.get_text()
    assert archive.select_one("#my-reflection") and archive.select_one(
        "#peer-feedback-and-source"
    )
    classes = urls(course, "#listing-workshop-list", "academic/ics601/")
    assert classes == [BASE + f"tutorials/{name}/index.html" for name in LESSONS]
    sessions = course.select("#listing-workshop-list .quarto-post")
    assert len(sessions) == len(LESSONS)
    assert [
        row.select_one(".listing-subtitle").get_text(strip=True).split(" · ", 1)[0]
        + " · "
        + row.select_one(".listing-title").get_text(strip=True)
        for row in sessions
    ] == [
        "September 2 · LLM APIs",
        "September 23 · Data Access and Role-Based Controls",
        "October 28 · Local LLMs and Semantic Routing",
        "November 4 · Observability and Evaluations with Logfire",
    ]
    assert classes == urls(html("tutorials/index.html"), "#listing-learning-path", "tutorials/")
    assert all(
        "Run in browser" in html(f"tutorials/{s}/index.html").get_text() for s in LESSONS
    )


def test_course_sources_and_reflections():
    # The supplied prose, revised scribe and approved excerpt are sensitive to
    # wording changes. Preserve words and punctuation while allowing reflow.
    # The Mahdi fingerprint excludes only the old chat title, thanks and edit tag.
    approved = {
        "shivam-kishore": "2d0162a791524fa35f91450171be07dd4ab0c2f5559ae906153ed8516188b57e",
        "david-lim": "e0ba81d6153d482ad0d783440684386620edd3e7706bb56ecdf9ce85ff4484df",
        "anthony-maisonet": "f3339a31bef9b530eac0fd9837e6f86bf913eff4758f1fa150a0c3bc6e5a4d6e",
        "francisco-gonzalez": "12e963b88ad7eaf625a2aac27a630f95444f2687d83382c3639ee319ebe7f8e8",
        "mahdi-belcaid": "88c1ede19b4aa6956555cd2a7919eb769790723905d45529eb65d315e683bd75",
    }
    for name, digest in approved.items():
        path = ROOT / "academic/ics601" / name / "index.qmd"
        title = "Excerpt from my reflection" if name == "anthony-maisonet" else "My reflection"
        section = path.read_text(encoding="utf-8").split(f"## {title}\n", 1)[1]
        prose = section.split("\n## ", 1)[0].split("\n\n[", 1)[0]
        if name == "shivam-kishore":
            # Ignore only the added citation when comparing the owner's exact prose.
            assert prose.count("[@seminar]") == 1
            assert "five to eight different agencies [@seminar]." in prose
            prose = prose.replace(" [@seminar]", "")
        normalized = " ".join(prose.split()).encode()
        assert hashlib.sha256(normalized).hexdigest() == digest, name

    for path in (ROOT / "academic/ics601").glob("*/index.qmd"):
        meta = frontmatter(path)
        if meta.get("kind") not in {"reflection", "scribe"}:
            continue
        ref = next(r for r in meta["references"] if r["id"] == "seminar")
        assert ref["title"] == meta["title"]
        person = ref["author"][0]
        assert f"{person['given']} {person['family']}" == meta["speaker"]
        assert ref["issued"]["date-parts"] == [list(map(int, meta["session"].split("-")))]
        assert meta["session"] == meta["date"]
        text = path.read_text(encoding="utf-8")
        assert "[@seminar]" in text and "(edited)" not in text and ":joy:" not in text


def test_publications_and_tags():
    _, pubs = public_records()
    doc = html("publications/index.html")
    assert len(doc.select(".publication")) == len(pubs)
    for record in pubs:
        section = doc.find(id=record["id"])
        assert section.select_one(".pub-authors").get_text() == ", ".join(record["authors"])
        assert section.select_one("h3 a").get_text() == record["name"]
        assert len(section.select(".pub-authors strong")) == 1
    tags, posts = load_content()
    counts = Counter(k for p in posts for k in p["categories"])
    groups = html("tags/index.html")
    ordered = sorted(counts, key=lambda k: (-counts[k], k.casefold()))
    assert [a.get_text(strip=True) for a in groups.select("#counts a")] == [
        f"{k} ({counts[k]})" for k in ordered
    ]
    for slug, label in tags.items():
        assert len(groups.select(f"#{slug} li a")) == counts[label]
    for topic in {t for p in posts for t in p["topics"]}:
        path = "topics/" + topic + "/"
        listing = urls(html(path + "index.html"), "#listing-topic-list", path)
        expected = {p["url"] + "index.html" for p in posts if topic in p["topics"]}
        assert len(listing) == len(set(listing))
        assert expected <= set(listing), (topic, expected - set(listing))


@pytest.mark.parametrize(
    "path", ["index.xml", "blog/index.xml", "posts/index.xml", "tags/hugo/index.xml"]
)
def test_rss_preserves_dates(path):
    channel = ElementTree.parse(SITE / path).find("channel")
    posts = {item.findtext("link"): item for item in channel.findall("item")}
    item = posts[BASE + "blog/my-first-post/"]
    assert item.findtext("pubDate") == "Tue, 04 Mar 2025 18:55:21 GMT"
    assert item.findtext("title").startswith("🚀")


def test_projects_and_search_index():
    entries = json.loads((SITE / "search.json").read_bytes())
    text = " ".join(row["title"] + " " + row["text"] for row in entries).casefold()
    for term in (
        "CTD",
        "ADCP",
        "salinity",
        "WHOTS",
        "HOT Forecast",
        "Station ALOHA",
        "CF conventions",
        "LLM",
        "semantic routing",
        "Logfire",
        "Python",
        "MATLAB",
        "SQLite",
        "UFSC",
        "UWA",
        "ICS 601",
    ):
        assert term.casefold() in text
    assert not any(row["href"].startswith(("labs/", "downloads/")) for row in entries)
    assert not any(row["href"].startswith("tags/") for row in entries)
    assert html("tutorials/access/index.html").select_one("#describe-the-tables h2")
    for slug in ("hot-forecast", "hot", "whots", "spots", "cf", "mets"):
        doc = html(f"projects/{slug}/index.html")
        assert doc.select_one("#explore-further a")
        expected = {p["id"] for p in public_records()[1] if slug in p.get("projects", [])}
        assert expected
        assert expected == {
            a["href"].split("#")[-1]
            for a in doc.select('#explore-further a[href*="publications/index.html#"]')
        }


def test_structured_publications():
    doc = html("publications/index.html")
    work = json.loads(doc.select_one('script[type="application/ld+json"]').string)["@graph"]
    from catalog import schema_id

    records = {schema_id(r): r for r in public_records()[1]}
    assert len({r["@id"] for r in work}) == len(work)
    assert {"ScholarlyArticle", "Dataset", "Report"} == {w["@type"] for w in work}
    for output in work:
        source = records[output["@id"]]
        assert output["name"] == source["name"]
        assert [a["name"] for a in output["author"]] == source["authors"]
        assert output["datePublished"] == source["releaseDate"]


def test_cruise_anchor_and_identity():
    from expeditions import records

    doc = html("projects/hot/index.html")
    assert len(doc.select("#tbl-hot-cruises")) == 1
    handler = doc.select_one("#tbl-hot-cruises + script#hot-cruise-controls")
    assert handler and not doc.select('script[src$="cruises.js"]')
    assert (
        handler.string.strip()
        == (ROOT / "assets/cruises.js").read_text(encoding="utf-8").strip()
    )
    _, trips = records()
    assert not doc.select("#cruise-filter, .sea-years, #tbl-hot-cruises table")
    links = doc.select(".log-year .sailing")
    expected = sorted(
        (t for t in trips.values() if t["program"] == "HOT"),
        key=lambda t: (-int(t["start_month"][:4]), int(t["cruise"])),
    )
    assert len(links) == len(expected)
    for a, trip in zip(links, expected, strict=True):
        key = "cruise-" + trip["id"]
        assert a["href"] == "#" + key and a["aria-controls"] == key
        assert a["data-role"] == trip["role"]
        assert a.find_parent(class_="log-year")["data-year"] == trip["start_month"][:4]
        assert trip["vessel"] in doc.find(id=key).get_text()
        assert trip["id"] in a["aria-label"]


def test_home_features_have_independent_links():
    home = html("index.html")
    projects = sorted(
        (frontmatter(p) for p in (ROOT / "projects").glob("*/index.qmd")),
        key=lambda item: item.get("order", 0),
    )
    visible = [p for p in projects if p.get("status") == "reviewed" and not p.get("draft")]
    expected = [p["project-id"] for p in visible[:2]]
    assert [a["href"].split("/")[-2] for a in home.select(".home-projects h3 a")] == expected
    chosen = read_records()[0]["selection"]["homepage"]
    assert [a["href"].split("#")[-1] for a in home.select(".home-pubs h3 a")] == chosen
    assert home.select_one('.home-projects img[src$="aloha-waves.svg"][loading=lazy]')


def test_bibliography_sections_and_search():
    doc = html("publications/index.html")
    _, pubs = public_records()
    ids = {r["id"] for r in pubs}
    assert {
        "spots-paper",
        "sargasso-calcium",
        "spots-data",
        "whots-cruise-18",
        "whots-cruise-19",
        "ufsc-beaches",
        "mets-report",
        "mets-primer",
    } <= ids
    annual = {f"hot{i}" for i in range(30, 36)} | {f"whots{i}" for i in range(14, 20)}
    assert annual <= {
        r["id"]
        for r in doc.select(
            ".pub-group[aria-labelledby=outputs-reports] .publication section[id]"
        )
    }
    groups = doc.select(".pub-group")
    assert len(groups) == len(doc.select(".pub-index a"))
    for group in groups:
        key = group["aria-labelledby"]
        local = [r["id"] for r in group.select(".publication section[id]")]
        assert local and local == [r["id"] for r in pubs if r["id"] in local]
        assert (
            doc.select_one(f'.pub-index a[href$="#{key}"] .pub-count').get_text()
            == f"({len(local)})"
        )
    assert ids == {p.stem for p in (SITE / "downloads/citations").glob("*.bib")}
    search = (SITE / "search.json").read_text()
    for r in read_records()[1]:
        if r["id"] not in ids:
            assert doc.find(id=r["id"])["href"] == (r.get("evidence") or r["url"])
            assert r["name"] not in search
            assert r["name"] not in html("cv/index.html").get_text()
