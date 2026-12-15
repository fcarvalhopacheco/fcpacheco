"""Use the rendered HTTP site, native controls and visible text throughout."""

import json
import os
import re
from pathlib import Path
from urllib.parse import urlsplit
from xml.etree import ElementTree

from playwright.sync_api import expect

from quality_data import verified

DEMO = os.getenv("PORTFOLIO_DEMO") == "1"
SHOTS = Path(".review/demo-screens" if DEMO else ".review/screens")
SITE = Path(".review/demo" if DEMO else "_site")
WIDTHS = (320, 375, 768, 1024, 1440)
CAPTURES = {
    "index.html": "home",
    "academic/ics601/index.html": "ics601",
    "cv/index.html": "cv",
    "tutorials/sampling/index.html": "sampling",
    "publications/index.html": "publications",
    "academic/ics601/david-lim/index.html": "scribe",
    "research/index.html": "research",
    "projects/hot-forecast/index.html": "forecast",
    "projects/hot/index.html": "hot",
    "academic/index.html": "education",
    "getting-started/index.html": "getting-started",
    "tags/index.html": "tags",
}


def pages():
    tree = ElementTree.parse(SITE / "sitemap.xml")
    return sorted(
        urlsplit(n.text).path.removeprefix("/fcpacheco/") for n in tree.findall(".//{*}loc")
    )


def visit(page, origin, path):
    response = page.goto(f"{origin}/fcpacheco/{path}", wait_until="load")
    assert response.ok, (path, response.status)
    expect(page.locator("main")).to_be_visible()
    page.evaluate("document.fonts.ready")


def test_responsive(page, origin):
    problems = []
    failed = []
    page.on(
        "response",
        lambda r: (
            failed.append(r.url) if r.status >= 400 and r.url.startswith(origin) else None
        ),
    )
    docs = pages()
    assert "index.html" in docs
    for path in docs:
        visit(page, origin, path)
        for width in WIDTHS:
            page.set_viewport_size({"width": width, "height": 852 if width < 900 else 954})
            fault = page.evaluate("""async () => {
              await new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)));
              const reason = [];
              if (document.documentElement.scrollWidth > innerWidth + 1)
                reason.push('document width ' + document.documentElement.scrollWidth);
              for (const el of document.querySelectorAll('main pre,main .cell-output,main .quarto-figure img')) {
                if (el.getClientRects().length === 0) continue;
                if (el.getBoundingClientRect().right > innerWidth+1)
                  reason.push(el.tagName+' outside viewport');
                const style = getComputedStyle(el);
                if (el.scrollWidth > el.clientWidth+1 && style.overflowX === 'hidden')
                  reason.push('clipped '+el.tagName);
              }
              return reason;
            }""")
            if fault:
                problems.append([path, width, fault])
            if width in (375, 1440) and path in CAPTURES:
                page.screenshot(path=SHOTS / f"{CAPTURES[path]}-{width}.png")
    assert not problems, problems
    assert not failed, failed
    print(f"Verified {len(docs)} pages at {WIDTHS} under the repository prefix.")


def test_table_reflow_and_keyboard(page, origin):
    """A table can fit its container but still break a name or coordinate."""
    checks = 0
    for path in pages():
        if "<table" not in (SITE / path).read_text():
            continue
        visit(page, origin, path)
        for width in WIDTHS:
            page.set_viewport_size({"width": width, "height": 915})
            for table in page.locator("main table").all():
                expect(table.get_by_role("columnheader").first).to_be_attached()
                problem = table.evaluate(r"""t => {
                    if (t.scrollWidth > t.parentElement.clientWidth + 1)
                        return 'unexpected table scroll';
                    const walker = document.createTreeWalker(t, NodeFilter.SHOW_TEXT);
                    for (let n = walker.nextNode(); n; n = walker.nextNode()) {
                        const head = n.parentNode.closest('thead');
                        if (head && head.offsetWidth <= 2) continue;
                        for (const part of n.textContent.matchAll(/[\p{Letter}\d.]+/gu)) {
                            const r = document.createRange();
                            r.setStart(n, part.index);
                            r.setEnd(n, part.index + part[0].length);
                            const lines = [...r.getClientRects()].map(b=>Math.floor(b.y));
                            if (new Set(lines).size > 1) return 'split token ' + part[0];
                        }
                    }
                }""")
                assert not problem, (path, width, problem)
                checks += 1
            if path == "academic/ics601/index.html":
                timeline = page.locator("#listing-seminar-list")
                expect(timeline.get_by_role("columnheader")).to_have_count(3)
                expect(timeline.get_by_role("cell", name="Thomas Decloedt")).to_be_attached()
                if width in (375, 1440):
                    timeline.evaluate("t=>t.scrollIntoView({block:'center'})")
                    page.screenshot(path=SHOTS / f"timeline-{width}.png")
    assert checks
    print(f"Verified {checks} table layouts without split words or coordinates.")
    visit(page, origin, "research/")
    page.set_viewport_size({"width": 375, "height": 915})
    page.add_style_tag(content="html {font-size:34px!important}")
    region = page.locator("#tbl-stations figure > div")
    assert region.evaluate("e=>e.scrollWidth>e.clientWidth")
    region.focus()
    expect(region).to_be_focused()
    page.keyboard.press("ArrowRight")
    page.wait_for_function("()=>document.activeElement.scrollLeft > 0")
    assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")


def change_theme(page):
    # A native Quarto switch changes the body class before the browser paints its CSS.
    previous = page.evaluate("getComputedStyle(document.body).backgroundColor")
    page.get_by_role("switch").click()
    page.wait_for_function(
        "old=>getComputedStyle(document.body).backgroundColor!==old", arg=previous
    )
    page.evaluate("()=>new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)))")
    page.evaluate("document.fonts.ready")


def test_enlarged_text_and_spacing(page, origin):
    # Exercise user overrides independently from the standard viewport checks.
    overrides = [
        (
            "* {line-height:1.5!important;letter-spacing:.12em!important;"
            "word-spacing:.16em!important} p {margin-bottom:2em!important}",
            (375, 1440),
        ),
        ("html {font-size:34px!important}", (320, 375, 576, 767, 768, 820, 992, 1024, 1440)),
    ]
    count = 0
    for path in CAPTURES:
        visit(page, origin, path)
        for css, widths in overrides:
            style = page.add_style_tag(content=css)
            for width in widths:
                page.set_viewport_size({"width": width, "height": 915})
                extra = page.evaluate("""async () => {
                  await new Promise(r=>requestAnimationFrame(()=>requestAnimationFrame(r)));
                  return document.documentElement.scrollWidth - innerWidth;
                }""")
                assert extra <= 1, (path, width, css, extra)
                count += 1
                if width == 375 and len(widths) > 2 and path == "tutorials/sampling/index.html":
                    page.screenshot(path=SHOTS / "sampling-enlarged.png")
            style.evaluate("node=>node.remove()")
    print(f"Verified reflow in {count} enlarged type or text spacing states.")


def test_navigation_with_larger_type(page, origin):
    for width in (320, 375, 768, 992, 1024, 1440):
        for enlarged in (False, True):
            page.set_viewport_size({"width": width, "height": 915})
            visit(page, origin, "tutorials/sampling/")
            if enlarged:
                page.add_style_tag(content="html {font-size:34px!important}")
            header = page.locator("#quarto-header")
            clipped = header.evaluate("""el => {
              const controls=el.querySelectorAll('.navbar-brand, .navbar-toggler, #navbarCollapse .nav-link, .quarto-color-scheme-toggle, #quarto-search button');
              return [...controls].filter(item=>{
                const b=item.getBoundingClientRect();
                return b.width && (b.x<0 || b.right>innerWidth+1 ||
                  (item.matches('.navbar-brand') && item.scrollWidth > item.clientWidth + 1));
              }).map(item=>item.className);
            }""")
            assert not clipped, (width, enlarged, clipped)
            menu = header.get_by_role("button", name="Toggle navigation")
            compact = enlarged or width < 992
            if compact:
                menu.focus()
                page.keyboard.press("Enter")
                expect(menu).to_have_attribute("aria-expanded", "true")
                expect(header.locator("#navbarCollapse")).to_have_class(re.compile(r"\bshow\b"))
            else:
                expect(menu).not_to_be_visible()
            cv = header.get_by_role("link", name="CV", exact=True)
            cv.focus()
            expect(cv).to_be_focused()
            expect(cv).to_be_in_viewport()
            if compact:
                menu.click()
                expect(menu).to_have_attribute("aria-expanded", "false")
    print("Checked header controls and keyboard access to CV in 12 type and width states.")


def test_header_with_scrollbar_at_bootstrap_breakpoint(page, origin):
    # The viewport still matches 992px while the available header width
    # can be 15px smaller on a browser with non-overlay scrollbars.
    page.set_viewport_size({"width": 992, "height": 915})
    visit(page, origin, "tutorials/sampling/")
    page.add_style_tag(
        content="""
        html { font-size:34px!important }
        #quarto-header { width:977px!important }
    """
    )
    header = page.locator("#quarto-header")
    expect(header.get_by_role("button", name="Toggle navigation")).to_be_visible()
    for item in (header.get_by_role("switch"), header.locator("#quarto-search button")):
        expect(item).to_be_in_viewport()
        assert item.evaluate("e=>e.getBoundingClientRect().right <= 978")


def test_keyboard_theme_and_navigation(page, origin):
    visit(page, origin, "")
    page.keyboard.press("Tab")
    skip = page.get_by_role("link", name="Skip to main content")
    expect(skip).to_be_focused()
    assert skip.evaluate("el=>parseFloat(getComputedStyle(el).outlineWidth) >= 2")
    page.keyboard.press("Enter")
    expect(page.locator("main")).to_be_focused()
    theme = page.get_by_role("switch", name="Toggle dark mode")
    theme.focus()
    page.keyboard.press("Space")
    expect(page.locator("body")).to_have_class(re.compile("quarto-dark"))
    expect(theme).to_have_attribute("aria-checked", "true")
    page.wait_for_function(
        "getComputedStyle(document.body).backgroundColor==='rgb(15, 33, 44)'"
    )
    page.evaluate("document.fonts.ready")
    page.screenshot(path=SHOTS / "home-dark.png")
    page.get_by_role("link", name="Read my scribe notes and reflection", exact=True).click()
    expect(page).to_have_url(re.compile("/fcpacheco/academic/ics601/david-lim/"))
    expect(page.locator("body")).to_have_class(re.compile("quarto-dark"))
    expect(page.locator("#title-block-header nav[aria-label=Breadcrumbs]")).to_contain_text(
        "ICS 601"
    )
    theme.click()
    expect(page.locator("body")).to_have_class(re.compile("quarto-light"))
    page.set_viewport_size({"width": 375, "height": 820})
    mobile = page.get_by_role("button", name="Toggle navigation", exact=True)
    mobile.focus()
    page.keyboard.press("Enter")
    expect(mobile).to_have_attribute("aria-expanded", "true")
    link = page.locator("#navbarCollapse").get_by_role("link", name="Publications")
    expect(link).to_be_visible()
    link.focus()
    page.keyboard.press("Enter")
    expect(page).to_have_url(re.compile("/fcpacheco/publications/"))
    expect(page.get_by_role("heading", level=1)).to_contain_text("Publications")


def test_search_and_shortcuts(page, origin):
    visit(page, origin, "")
    search = page.locator("#quarto-search button").first
    search.focus()
    page.keyboard.press("Enter")
    query = page.locator(".aa-Input:visible")
    expect(query).to_be_focused()
    query.fill("SQLite")
    result = page.locator('a.search-result-link[href*="tutorials/access/"]').first
    expect(result).to_be_visible()
    result.click()
    expect(page).to_have_url(re.compile("/fcpacheco/tutorials/access/"))
    expect(page.locator("main h1")).to_contain_text("Data Access and Role-Based Controls")
    expect(page.locator("details.code-fold").first).to_have_attribute("open", "")
    summary = page.locator("details.code-fold > summary").first
    summary.click()
    expect(page.locator("details.code-fold[open] > summary")).to_have_count(2)
    summary.click()
    expect(page.locator("button.code-copy-button").first).to_be_visible()


def test_publications(page, origin):
    visit(page, origin, "publications/")
    form = page.get_by_role("form", name="Filter publications")
    entries = page.locator(".publication:visible")
    records = json.loads((SITE / "downloads/publications.json").read_text())
    expect(entries).to_have_count(len(records))
    form.get_by_label("Year").select_option("2024")
    subset = [r for r in records if r["releaseDate"].startswith("2024")]
    expect(entries).to_have_count(len(subset))
    form.get_by_label("Output type").select_option("Dataset")
    datasets = [r for r in subset if r["type"] == "Dataset"]
    assert datasets
    expect(entries).to_have_count(len(datasets))
    data = datasets[0]
    expect(entries.first.locator("h2")).to_contain_text(data["name"])
    title_link = entries.first.get_by_role("link", name=data["name"], exact=True)
    expect(title_link).to_have_attribute("href", data["url"])
    for label in ("Source", "BibTeX"):
        link = entries.first.get_by_role("link", name=f"{label} {data['name']} Dataset")
        expect(link).to_be_visible()
    page.context.grant_permissions(["clipboard-read", "clipboard-write"], origin=origin)
    entries.first.get_by_role("button", name=re.compile("^Copy citation")).click()
    expect(form.locator("output")).to_have_text("Citation copied.")
    copied = page.evaluate("navigator.clipboard.readText()")
    assert data["doi"] in copied and ", ".join(data["authors"]) in copied
    form.get_by_role("button", name="Clear filters").click()
    expect(entries).to_have_count(len(records))
    form.get_by_label("Year").select_option("2026")
    page.evaluate("location.hash='spots-paper'")
    expect(entries).to_have_count(len(records))
    expect(page.locator("#spots-paper")).to_be_visible()
    form.locator("summary").click()
    form.get_by_label("Output type").select_option("Processing report")
    form.get_by_role("combobox", name="Program", exact=True).select_option("HOT")
    form.get_by_role("combobox", name="Topic", exact=True).select_option("Salinity")
    form.get_by_role("combobox", name="Byline", exact=True).select_option("Sole author")
    form.get_by_role("combobox", name="Cruise", exact=True).select_option("HOT-334")
    expect(entries).to_have_count(1)
    expect(entries.locator("#hot-salt-334")).to_be_visible()
    form.get_by_role("combobox", name="Instrument", exact=True).select_option(
        "Thermosalinograph"
    )
    expect(entries).to_have_count(0)
    expect(form.locator("output")).to_contain_text("No matches")
    form.get_by_role("button", name="Clear filters").click()
    expect(entries).to_have_count(len(records))


def test_cv_navigation_and_links(page, origin):
    visit(page, origin, "cv/")
    page.locator('#TOC a[href$="#cruises"]').click()
    expect(page).to_have_url(re.compile("#cruises$"))
    expect(page.get_by_role("heading", name="Research cruises")).to_be_in_viewport()
    summary = page.locator("#cruises details summary").first
    summary.focus()
    page.keyboard.press("Enter")
    expect(page.locator("#cruises details[open]")).to_have_count(1)
    page.set_viewport_size({"width": 375, "height": 820})
    page.locator(".cv-jump").get_by_role("link", name="Education").click()
    expect(page.get_by_role("heading", name=re.compile("^Education"))).to_be_in_viewport()
    for label in ("Academic CV (PDF)", "Two-page résumé (PDF)"):
        link = page.get_by_role("link", name=label, exact=True)
        expect(link).to_have_attribute(
            "href", re.compile(r"/downloads/fernando-pacheco-(cv|resume)\.pdf$")
        )


def test_tags_and_legacy_navigation(page, origin):
    for old, expected in [
        ("posts/my-first-post/", "blog/my-first-post/"),
        ("tags/hugo/", "tags/"),
        ("categories/tutorials/", "topics/"),
        ("search/", "archive/"),
    ]:
        page.goto(origin + "/fcpacheco/" + old)
        expect(page).to_have_url(re.compile("/fcpacheco/" + expected + "index.html"))
    visit(page, origin, "tags/")
    items = page.locator("#counts a")
    labels = items.all_inner_texts()
    assert "Python (4)" in labels
    page.get_by_role("link", name="Python (4)", exact=True).click()
    expect(page.locator("#python")).to_be_in_viewport()
    expect(page.locator("#python li a")).to_have_count(4)
    visit(page, origin, "tutorials/sampling/")
    link = page.get_by_role("link", name="Download notebook", exact=True)
    with page.expect_download() as pending:
        link.click()
    assert pending.value.suggested_filename == "sampling.ipynb"
    expected = (SITE / "downloads/sampling.ipynb").read_bytes()
    if os.getenv("PORTFOLIO_HTTP") == "pair":
        # Download-manager traffic bypasses Playwright routing in this mode.
        # Keep the link click and verify the payload via browser HTTP fetch.
        assert pending.value.url == link.get_attribute("href")
        payload = link.evaluate(
            "async el=>Array.from(new Uint8Array(await (await fetch(el.href)).arrayBuffer()))"
        )
        assert bytes(payload) == expected
    else:
        assert pending.value.path().read_bytes() == expected


def check_accessibility(page):
    return page.evaluate("""async () => {
        const result = await axe.run(document, {
          runOnly: {type:'tag',values:['wcag2a','wcag2aa','wcag21a','wcag21aa','wcag22aa']},
          resultTypes: ['violations']
        });
        return result.violations.map(v=>({rule:v.id,help:v.helpUrl,
          nodes:v.nodes.map(n=>({target:n.target, why:n.failureSummary}))}));
    }""")


def test_accessibility(page, origin):
    script = verified("axe.min.js")
    violations = {}
    runs = 0
    for path in pages():
        visit(page, origin, path)
        page.add_script_tag(path=script)
        for mode in ["light", "dark"]:
            if mode == "dark":
                change_theme(page)
                expect(page.locator("body")).to_have_class(re.compile("quarto-dark"))
                page.evaluate("document.fonts.ready")
            issues = check_accessibility(page)
            if issues:
                violations[f"{path} ({mode})"] = issues
            runs += 1
        change_theme(page)
    page.set_viewport_size({"width": 375, "height": 820})
    for path in CAPTURES:
        visit(page, origin, path)
        page.add_script_tag(path=script)
        issues = check_accessibility(page)
        if issues:
            violations[f"{path} (mobile)"] = issues
        runs += 1
    report = {"runs": runs, "violations": violations}
    (SHOTS.parent / "axe-report.json").write_text(json.dumps(report, indent=2))
    print(f"Ran {runs} axe checks. {len(violations)} page states with findings.")
    assert not violations, {
        key: [v["rule"] for v in errors] for key, errors in violations.items()
    }
