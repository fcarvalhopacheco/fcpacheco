"""Critical paths shared between a local static release and signed-out Pages."""

import os
import re
from pathlib import Path
from urllib.parse import urlsplit
from xml.etree import ElementTree

import pytest
import yaml
from playwright.sync_api import expect

from catalog import ROOT, public_records, read_records, visible
from expeditions import roster
from metadata import BASE, documents, frontmatter
from whots_media import HOME, REVIEWED


def test_homepage_first_and_return_visit(page, origin):
    """Record real response and paint data without requiring a particular network."""
    page.add_init_script("""
      window.vitals = {lcp: null, shifts: 0};
      new PerformanceObserver(list => {
        for (const e of list.getEntries()) vitals.lcp = Math.round(e.startTime);
      }).observe({type: "largest-contentful-paint", buffered: true});
      new PerformanceObserver(list => {
        for (const e of list.getEntries()) if (!e.hadRecentInput) vitals.shifts += e.value;
      }).observe({type: "layout-shift", buffered: true});
    """)
    for visit in ("first", "return"):
        assert page.goto(origin + "/fcpacheco/").ok
        page.evaluate("document.fonts.ready")
        page.wait_for_timeout(800)
        stats = page.evaluate("""() => {
          const [doc] = performance.getEntriesByType("navigation");
          const assets = performance.getEntriesByType("resource");
          const sum = key => assets.reduce((n, entry) => n + entry[key], doc[key]);
          return {...vitals, response: Math.round(doc.responseStart),
                  loaded: Math.round(doc.loadEventEnd), bytes: sum("transferSize"),
                  decoded: sum("decodedBodySize"), requests: assets.length + 1,
                  python: assets.some(e => /\\/labs\\/|\\.(wasm|whl|ipynb)$/.test(e.name))};
        }""")
        print(f"Home {visit} (ms, bytes)", stats)
        assert not stats["python"]


def test_search_destinations(page, origin):
    """The first result should be useful during the tour, even on a phone."""
    root = origin + "/fcpacheco/"
    page.set_viewport_size({"width": 375, "height": 812})
    assert page.goto(root).ok
    page.locator("#quarto-search button").first.click()
    query = page.locator(".aa-Input:visible")
    first = page.locator("a.search-result-link:visible").first
    # These terms used to lead to a duplicate tag list or an unrelated mention.
    for term, path in (
        ("Station ALOHA", "research/index.html"),
        ("UFSC", "academic/index.html"),
        ("Python", "getting-started/pixi.html"),
        ("SQLite", "tutorials/access/index.html"),
        ("ICS 601", "academic/ics601/index.html"),
    ):
        query.fill(term)
        expect(first).to_have_attribute("href", re.compile(re.escape(path) + r"[?#]"))
    first.click()
    expect(page.locator("main h1")).to_contain_text("ICS 601")
    expect(page.locator("#workshops")).to_be_attached()
    # The HTML is readable before deferred Quarto search cleans the URL.
    # Check the fully initialized destination and the actual highlighted match.
    page.wait_for_load_state("domcontentloaded")
    expect(page.locator("main mark").first).to_have_text("ICS 601")
    assert "?" not in page.url
    assert all(
        "?q=" not in href
        for href in page.locator("nav a").evaluate_all("links => links.map(link => link.href)")
    )
    # A visitor entering from Home should see all four shortcuts before scrolling.
    assert page.goto(root + "academic/ics601/").ok
    page.evaluate("document.fonts.ready")
    shortcuts = page.get_by_role("navigation", name="Portfolio shortcuts")
    expect(shortcuts.get_by_role("link")).to_have_count(4)
    for link in shortcuts.get_by_role("link").all():
        expect(link).to_be_in_viewport(ratio=1)
    shortcuts.get_by_role("link", name="David Lim scribe").click()
    expect(page.locator("#my-reflection")).to_be_attached()


def test_wave_figures_and_source_data(page, origin):
    assert page.goto(origin + "/fcpacheco/projects/hot-forecast/").ok
    for stem in ("aloha-waves", "aloha-grid"):
        figure = page.locator(f"#fig-{stem} img").first
        figure.scroll_into_view_if_needed()
        expect(figure).to_be_visible()
        figure.evaluate("img => img.decode()")
        assert figure.evaluate("img => img.naturalWidth > 250 && img.alt.length > 50")
        link = page.locator(f'a[download="{stem}.csv"]')
        expect(link).to_be_visible()
        data = link.evaluate("async el => (await fetch(el.href)).text()")
        assert data == Path(f"data/phase2/{stem}.csv").read_bytes().decode("utf-8")


def test_presentation_links_and_payloads(page, origin):
    root = origin + "/fcpacheco/"
    requests = []
    page.context.on("request", lambda req: requests.append(req.url))
    errors = []
    page.on(
        "console", lambda msg: errors.append(msg.text[:200]) if msg.type == "error" else None
    )
    assert page.goto(root).ok
    feature = page.locator("#featured-course")
    expect(feature.get_by_role("link", name="ICS 601 portfolio")).to_be_visible()
    feature.get_by_role("link", name="ICS 601 portfolio").click()
    expect(page).to_have_url(re.compile(re.escape(root) + r"academic/ics601/(index\.html)?$"))
    expect(page.locator("#listing-workshop-list .listing-title a")).to_have_count(4)
    page.get_by_role("link", name="Read my scribe notes and reflection", exact=True).click()
    expect(page.locator("#my-reflection")).to_be_attached()
    for path in (
        "research/",
        "projects/hot-forecast/",
        "academic/",
        "publications/",
        "cv/",
        "blog/my-first-post/",
        "about.html",
        "tutorials/sampling/",
        "tutorials/access/",
        "tutorials/routing/",
        "tutorials/evaluations/",
    ):
        assert page.goto(root + path).ok
        page.evaluate("document.fonts.ready")
        expect(page.locator("main h1")).to_have_count(1)
        metric = page.evaluate("""() => ({
          resources: performance.getEntriesByType('resource').length,
          encoded: performance.getEntriesByType('resource').reduce((n, r) => n+r.encodedBodySize, 0),
          domReady: Math.round(performance.getEntriesByType('navigation')[0].domContentLoadedEventEnd)
        })""")
        print(path, metric)
    assert not [
        url
        for url in requests
        if urlsplit(url).scheme in ("http", "https")
        and (
            not url.startswith(root)
            or "/labs/" in url
            or urlsplit(url).path.endswith((".ipynb", ".wasm", ".whl"))
        )
    ]
    assert not errors, errors


def test_sitemap_pages_and_feeds(page, origin):
    """Visit the published routes, including pages outside the guided tour."""
    root = origin + "/fcpacheco/"
    errors = []
    page.on("console", lambda msg: errors.append(msg.type) if msg.type == "error" else None)
    page.on("requestfailed", lambda req: errors.append(urlsplit(req.url).path))
    assert page.goto(root, wait_until="networkidle").ok

    def xml(path):
        data = page.evaluate(
            """async url => {
                const r = await fetch(url);
                if (!r.ok) throw new Error("Missing XML document");
                return r.text();
            }""",
            root + path,
        )
        return ElementTree.fromstring(data)

    pages = {
        p.relative_to(ROOT).with_suffix(".html").as_posix()
        for p in documents()
        if not frontmatter(p).get("draft")
    }
    listed = [loc.text for loc in xml("sitemap.xml").findall(".//{*}loc")]
    assert sorted(listed) == sorted(BASE + path for path in pages)
    canonical = {path.removesuffix("index.html") for path in pages}
    assert "publications/" in canonical and "" in canonical
    destinations = {BASE + path for path in canonical}
    for path in sorted(canonical):
        if path:
            assert page.goto(root + path, wait_until="networkidle").ok, path
        expect(page.locator('link[rel="canonical"]')).to_have_attribute("href", BASE + path)
        expect(page.locator("main h1")).to_have_count(1)
        expect(
            page.locator("#navbarCollapse").get_by_role("link", name="Publications", exact=True)
        ).to_be_visible()
        broken = page.evaluate("""async () => {
            const images = [...document.images];
            images.forEach(img => img.loading = "eager");
            await Promise.allSettled(images.map(img => img.decode()));
            await document.fonts.ready;
            const css = [...document.querySelectorAll('link[rel=stylesheet]')];
            return [...images.filter(img => !img.naturalWidth).map(img => img.getAttribute("src")),
                    ...css.filter(link => !link.disabled && !link.sheet).map(link => link.getAttribute("href"))];
        }""")
        assert not broken and not errors, (path, broken, errors)
        if path == "publications/":
            theme = page.get_by_role("switch", name="Toggle dark mode")
            before = page.evaluate("getComputedStyle(document.body).backgroundColor")
            theme.press("Space")
            expect(theme).to_have_attribute("aria-checked", "true")
            page.wait_for_function(
                "c => getComputedStyle(document.body).backgroundColor !== c", arg=before
            )
            theme.press("Space")
            expect(theme).to_have_attribute("aria-checked", "false")
            page.wait_for_function(
                "c => getComputedStyle(document.body).backgroundColor === c", arg=before
            )
            page.wait_for_load_state("networkidle")
    feeds = yaml.safe_load((ROOT / "records/feeds.yml").read_text(encoding="utf-8"))["feeds"]
    for feed in ["/blog/index.xml", *feeds]:
        items = xml(feed.lstrip("/")).findall("./channel/item")
        assert items and all(item.findtext("link") in destinations for item in items), feed
    assert not errors, errors
    print(f"Checked {len(canonical)} canonical pages, assets and {len(feeds) + 1} RSS feeds.")


def test_project_routes_and_controls(page, origin):
    root = origin + "/fcpacheco/"
    page.goto(root + "projects/")
    expect(page).to_have_url(re.compile(r"/fcpacheco/research/(index.html)?$"))
    project = page.locator('#listing-project-list .listing-title a[href*="projects/hot/"]')
    project.click()
    expect(page.locator("#navbarCollapse .nav-link.active")).to_contain_text(
        "Research & Projects"
    )
    links = page.locator(".sailing")
    cruises = roster()
    expect(links).to_have_count(len(cruises))
    chiefs = [r for r in cruises if r["role"] == "Chief scientist"]
    expect(page.locator('.sailing[data-role="Chief scientist"] b')).to_have_count(len(chiefs))
    details = page.locator(".log-detail:visible")
    expect(details).to_have_count(0)
    tile = page.locator('.sailing[href$="#cruise-HOT-366"]')
    tile.focus()
    page.keyboard.press("Enter")
    expect(details).to_have_count(1)
    expect(details).to_be_focused()
    expect(details).to_contain_text("4,800 dbar")
    expect(details.locator('a[href$="cs366.pdf"]')).to_be_visible()
    page.keyboard.press("Escape")
    expect(details).to_have_count(0)
    expect(tile).to_be_focused()
    for row in cruises:
        link = page.locator(f'.sailing[href$="#cruise-HOT-{row["cruise"]}"]')
        link.click()
        expect(details).to_have_count(1)
        expect(details).to_have_attribute("id", "cruise-HOT-" + row["cruise"])
        expect(details).to_contain_text(row["role"])
        expect(details).to_contain_text(row["vessel"])
    details.locator(".log-close").click()
    expect(details).to_have_count(0)
    # Pages can normalize index.html to the directory URL. Changing just
    # the fragment navigates within the document without an HTTP response.
    tracker = page.url.split("#")[0]
    expect(page).to_have_url(tracker + "#cruises")
    page.goto(tracker + "#cruise-HOT-329")
    expect(details).to_have_attribute("id", "cruise-HOT-329")
    page.go_back()
    expect(page).to_have_url(tracker + "#cruises")
    expect(details).to_have_count(0)
    # Also require a real, successful HTTP load of the shared cruise link.
    assert page.goto(root + "research/").ok
    assert page.goto(root + "projects/hot/#cruise-HOT-329").ok
    expect(details).to_have_attribute("id", "cruise-HOT-329")
    report = next(r for r in read_records()[1] if r["id"] == "hot-salt-329")
    target = "#hot-salt-329" if visible(report) else report.get("evidence", report["url"])
    expect(page.locator(f'#cruise-HOT-329 a[href$="{target}"]')).to_be_visible()
    expect(page.locator("#cruise-HOT-334")).to_have_count(0)
    assert page.goto(root + "publications/").ok
    results = page.locator(".publication:visible")
    form = page.locator("#publication-filter")
    form.get_by_label("Search publications").fill("WHOTS")
    expect(results.first).to_be_visible()
    assert all("WHOTS" in text.upper() for text in results.all_inner_texts())
    form.get_by_label("Search publications").fill("10.5194/essd-16-1901-2024")
    expect(results).to_have_count(1)
    expect(results.locator("section#spots-paper h3")).to_be_visible()
    form.get_by_label("Search publications").fill("no-such-output")
    expect(results).to_have_count(0)
    form.get_by_role("button", name="Clear search").click()
    expect(results).to_have_count(len(public_records()[1]))


@pytest.mark.parametrize("move_focus", [False, True])
def test_cruise_keyboard_during_slow_page_load(page, origin, move_focus):
    """A native fragment can receive focus before deferred scripts run on Pages."""
    root = origin + "/fcpacheco/projects/hot/"
    pending = []
    # Hold a real earlier script while the rest of the HTML becomes interactive.
    # Release the original request afterward, including in the offline transport.
    page.route("**/assets/field.js", lambda route: pending.append(route))
    try:
        with page.expect_request("**/assets/field.js"):
            assert page.goto(root, wait_until="commit").ok
        tile = page.locator('.sailing[href$="#cruise-HOT-366"]')
        details = page.locator(".log-detail:visible")
        tile.focus()
        page.keyboard.press("Enter")
        expect(details).to_be_focused()
        expect(details.locator('a[href$="cs366.pdf"]')).to_be_visible()
        assert pending and page.evaluate("document.readyState") != "complete"
        page.keyboard.press("Escape")
        expect(details).to_have_count(0)
        expect(tile).to_be_focused()
        expect(tile).to_have_attribute("aria-expanded", "false")
        expect(page).to_have_url(root + "#cruises")
        if move_focus:
            outside = page.locator('#navbarCollapse a.nav-link[href*="publications/"]').first
            outside.focus()
            expect(outside).to_be_focused()
    finally:
        for route in pending:
            route.fallback()
    page.wait_for_load_state()
    expect(details).to_have_count(0)
    if move_focus:
        expect(tile).not_to_be_focused()
    else:
        expect(tile).to_be_focused()


def test_cruise_escape_works_from_children_and_respects_other_controls(page, origin):
    root = origin + "/fcpacheco/projects/hot/"
    assert page.goto(root + "#cruise-HOT-366").ok
    details = page.locator(".log-detail:visible")
    expect(details).to_have_count(1)
    outside = page.locator("#quarto-search button").first
    outside.focus()
    page.keyboard.press("Escape")
    expect(details).to_have_count(1)
    # A descendant or page shortcut may consume the bubbling event.
    report = details.locator('a[href$="cs366.pdf"]')
    report.evaluate("a=>a.addEventListener('keydown', e=>e.stopPropagation())")
    report.press("Escape")
    expect(details).to_have_count(0)
    expect(page).to_have_url(root + "#cruises")
    tile = page.locator('.sailing[href$="#cruise-HOT-366"]')
    expect(tile).to_be_focused()
    expect(tile).to_have_attribute("aria-expanded", "false")
    tile.press("Enter")
    expect(details).to_be_focused()
    details.evaluate("el=>el.blur()")
    page.keyboard.press("Escape")
    expect(details).to_have_count(0)
    expect(tile).to_be_focused()


def test_notebook_responses(page, origin):
    root = origin + "/fcpacheco/"
    for slug in ("sampling", "access", "routing", "evaluations"):
        assert page.goto(root + "tutorials/" + slug + "/").ok
        with page.expect_download() as event:
            page.get_by_role("link", name="Lesson ZIP", exact=True).click()
        assert event.value.suggested_filename == slug + ".zip"
        if os.getenv("PORTFOLIO_HTTP") == "pair":
            # Chromium's download process uses TCP outside the routed page.
            # Verify the actual browser fetch over the port-free test transport.
            link = page.get_by_role("link", name="Lesson ZIP", exact=True)
            assert event.value.url == link.evaluate("el => el.href")
            payload = link.evaluate(
                "async el=>Array.from(new Uint8Array(await (await fetch(el.href)).arrayBuffer()))"
            )
            site = Path(".review/demo" if os.getenv("PORTFOLIO_DEMO") == "1" else "_site")
            assert bytes(payload) == (site / f"downloads/{slug}.zip").read_bytes()
        else:
            assert event.value.failure() is None
            assert event.value.path().read_bytes()[:4] == b"PK\x03\x04"


def test_forecast_experiment(page, origin):
    page.set_viewport_size({"width": 375, "height": 820})
    assert page.goto(origin + "/fcpacheco/projects/hot-forecast/#forecast-lab").ok
    lesson = page.locator("#forecast-lab")
    expect(lesson).to_contain_text("0.1140 m/s")
    expect(lesson).to_contain_text("left the wave score out")
    expect(lesson.locator("#tbl-buoys")).to_contain_text("Mōkapu Point")
    chart = lesson.locator('img[src$="current-errors.svg"]')
    chart.scroll_into_view_if_needed()
    expect(chart).to_be_visible()
    page.wait_for_function("()=>document.querySelector('#forecast-lab img').naturalWidth>0")
    link = lesson.get_by_role("link", name="Download the forecast verification exercise (ZIP)")
    expect(link).to_have_attribute("href", re.compile("forecast-verification[.]zip$"))
    page.set_viewport_size({"width": 320, "height": 830})
    enlarge = lesson.get_by_role("link", name="Open the full-size current comparison (SVG)")
    expect(enlarge).to_have_attribute("href", re.compile("current-errors[.]svg$"))
    expect(lesson.locator("#tbl-pairs table")).to_contain_text("-0.02 / +0.02")
    page.add_style_tag(content="html {font-size:200%!important}")
    enlarge.focus()
    expect(enlarge).to_be_focused()
    expect(enlarge).to_be_in_viewport()
    expect(lesson.locator("#tbl-pairs table")).to_be_visible()
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")


def test_december_reflection(page, origin):
    base = origin + "/fcpacheco/academic/ics601/"
    assert page.goto(base).ok
    row = page.locator("#listing-seminar-list tbody tr").filter(has_text="Shivam Kishore")
    expect(row).to_have_count(1)
    row.locator('a[href*="shivam-kishore"]').first.click()
    expect(page).to_have_url(re.compile(re.escape(base) + r"shivam-kishore/(index\.html)?$"))
    expect(page.locator("main")).to_contain_text("five to eight different agencies")
    citation = page.locator('#my-reflection p a[role="doc-biblioref"][href$="#ref-seminar"]')
    expect(citation).to_have_accessible_name(re.compile("Kishore"))
    expect(page.locator("#my-reflection")).to_contain_text("METS-RCN")
    reflection = Path("academic/ics601/shivam-kishore/index.qmd").read_text(encoding="utf-8")
    paragraph = reflection.split("## My reflection", 1)[1].strip().split("\n\n", 1)[0]
    rendered = citation.locator("xpath=ancestor::p").evaluate("""p => {
        const copy = p.cloneNode(true);
        copy.querySelector('.citation').remove();
        return copy.textContent;
    }""")
    assert rendered.strip().replace("’", "'").replace(" .", ".") == paragraph.replace(
        " [@seminar]", ""
    )
    citation.focus()
    expect(citation).to_be_focused()
    citation.press("Enter")
    expect(page.locator("#ref-seminar")).to_be_in_viewport()
    expect(page.locator("#ref-seminar")).to_contain_text("Kishore")
    expect(page.locator('.page-navigation a[href*="mahdi-belcaid"]')).to_be_visible()
    expect(page.locator('.page-navigation a[href*="portfolio-development"]')).to_be_visible()
    page.evaluate("window.scrollTo(0, 0)")
    page.locator("#quarto-search button").first.click()
    page.locator(".aa-Input:visible").fill("Shivam Kishore")
    expect(
        page.locator('a.search-result-link[href*="shivam-kishore"]:visible').first
    ).to_be_visible()


def test_synthetic_cast(page, origin):
    assert page.goto(origin + "/fcpacheco/").ok
    plot = page.locator(".cast-plot")
    expect(
        plot.get_by_role("img", name="Synthetic temperature and practical salinity profiles")
    ).to_be_visible()
    for width in (320, 375, 390, 768, 1024, 1440):
        page.set_viewport_size({"width": width, "height": 930})
        radios = page.locator(".cast input")
        expect(radios).to_have_count(6)
        radios.first.check()
        expect(page.locator(".cast-numbers [data-temp]")).to_have_text("25.5")
        radios.first.press("ArrowRight")
        expect(radios.nth(1)).to_be_checked()
        expect(page.locator(".cast-numbers [data-depth]")).to_have_text("100")
        assert (
            radios.nth(1).evaluate("e=>getComputedStyle(e.nextElementSibling).outlineStyle")
            == "solid"
        )
        size = plot.locator("svg").bounding_box()
        plot.locator("svg").click(
            position={"x": size["width"] * 0.4, "y": size["height"] * 0.92}
        )
        expect(radios.last).to_be_checked()
        frame = page.locator(".cast-water").bounding_box()
        instrument = page.locator(".cast-cable img").bounding_box()
        assert instrument["y"] + instrument["height"] <= frame["y"] + frame["height"] + 1
        assert instrument["x"] + instrument["width"] <= frame["x"] + frame["width"] + 1
        expect(page.locator(".cast-numbers [data-salt]")).to_have_text("34.68")
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth+1")
        assert page.locator(".cast-console").evaluate("e=>e.scrollWidth<=e.clientWidth+1")
    page.locator(".cast summary").click()
    page.get_by_role("link", name="Equations", exact=True).click()
    expect(page.locator("#cast-model")).to_be_visible()


@pytest.mark.parametrize("page", ["no-script"], indirect=True)
def test_static_cast(page, origin):
    assert page.goto(origin + "/fcpacheco/").ok
    expect(page.locator(".cast-plot svg")).to_be_visible()
    expect(page.locator(".cast fieldset")).to_be_hidden()
    page.locator(".cast summary").click()
    expect(page.locator(".cast li")).to_have_count(6)
    expect(page.locator(".cast li").first).to_contain_text("25.5 °C")
    expect(page.locator(".cast li").last).to_contain_text("4,800 m")


@pytest.mark.parametrize("page", ["touch"], indirect=True)
def test_touch_cast_and_cruise_history(page, origin):
    root = origin + "/fcpacheco/"
    page.set_viewport_size({"width": 375, "height": 812})
    assert page.goto(root).ok
    plot = page.locator(".cast-plot svg")
    size = plot.bounding_box()
    plot.tap(position={"x": size["width"] * 0.4, "y": size["height"] * 0.92})
    expect(page.locator(".cast-numbers [data-depth]")).to_have_text("4,800")
    assert page.goto(root + "projects/hot/#cruise-HOT-366").ok
    active = page.locator(".log-detail:visible")
    expect(active).to_have_count(1)
    expect(active).to_have_attribute("id", "cruise-HOT-366")
    expect(active).to_contain_text("September 16–21, 2026")
    for width in (375, 390, 768, 1024, 1440):
        page.set_viewport_size({"width": width, "height": 980})
        tiles = page.locator(".sailing")
        expect(tiles).to_have_count(len(roster()))
        assert tiles.evaluate_all("""els=>{
          const rects=els.map(e=>e.getBoundingClientRect());
          return rects.every((r,i)=>r.x>=0 && r.right<=innerWidth && r.width>=24 && r.height>=24 &&
            rects.slice(i+1).every(s=>r.right<=s.x || r.x>=s.right || r.bottom<=s.y || r.y>=s.bottom));
        }""")
        assert page.evaluate("document.documentElement.scrollWidth<=innerWidth+1")
    page.set_viewport_size({"width": 390, "height": 844})
    page.get_by_role("link", name="HOT-318, January 6–9, 2020, Participant", exact=True).tap()
    expect(page).to_have_url(root + "projects/hot/#cruise-HOT-318")
    expect(active).to_have_count(1)
    expect(active).to_contain_text("January 6–9, 2020")
    expect(active.locator('a[href$="cs318.pdf"]')).to_be_visible()
    page.go_back()
    expect(active).to_have_attribute("id", "cruise-HOT-366")
    page.go_forward()
    expect(active).to_have_attribute("id", "cruise-HOT-318")
    active.locator(".log-close").tap()
    expect(active).to_have_count(0)


@pytest.mark.parametrize("width", [390, 1440])
def test_public_bibliography_route(page, origin, width):
    root = origin + "/fcpacheco/"
    page.set_viewport_size({"width": width, "height": 900})
    assert page.goto(root).ok
    if width < 992:
        page.get_by_role("button", name="Toggle navigation", exact=True).press("Enter")
    link = page.locator("#navbarCollapse").get_by_role("link", name="Publications", exact=True)
    expect(link).to_be_visible()
    link.press("Enter")
    expect(page).to_have_url(re.compile(re.escape(root) + r"publications/(index\.html)?$"))
    expect(page.locator("#navbarCollapse .nav-link.active")).to_have_text("Publications")
    _, pubs = public_records()
    ids = {r["id"] for r in pubs}
    expect(page.locator(".publication:visible")).to_have_count(len(ids))
    assert (
        set(page.locator(".publication section[id]").evaluate_all("els=>els.map(e=>e.id)"))
        == ids
    )
    for key in (
        "spots-paper",
        "spots-data",
        "hot35",
        "whots19",
        "whots-cruise-19",
        "ufsc-beaches",
    ):
        expect(page.locator(f".publication #{key}")).to_be_visible()
    for filename in ("publications.json", "publications.csl.json"):
        data = page.evaluate(
            "async path => (await fetch(path)).json()", root + "downloads/" + filename
        )
        assert {r["id"] for r in data} == ids
    assert page.evaluate("document.documentElement.scrollWidth<=innerWidth+1")
    page.go_back()
    expect(page).to_have_url(root)
    assert page.goto(root + "projects/whots/").ok
    video = page.locator("#whots-film video")
    video.scroll_into_view_if_needed()
    expect(video).to_be_visible()
    expect(video.locator("source")).to_have_attribute("src", REVIEWED[0])
    assert video.evaluate("""v => v.controls && v.playsInline && v.paused && !v.autoplay
        && v.preload === 'none' && v.readyState === 0 && v.poster.endsWith('/assets/whots-film.svg')
        && v.clientWidth <= window.innerWidth && getComputedStyle(v).objectFit === 'contain'""")
    fallback = page.locator("#whots-film figcaption a")
    expect(fallback).to_be_visible()
    expect(fallback).to_have_attribute("href", HOME)
    page.get_by_label("Explore the mooring").select_option("z125")
    expect(page.locator(".wh-readout")).to_contain_text("300 kHz")
    expect(page.locator(".depth-pin")).to_have_attribute("transform", "translate(0 250)")
    assert page.goto(root + "projects/hot/").ok
    for n in (338, 344, 348, 351, 358, 366):
        page.locator(f'.sailing[href$="#cruise-HOT-{n}"]').click()
        expect(page.locator(f'#cruise-HOT-{n} a[href$="/csreports/cs{n}.pdf"]')).to_be_visible()
