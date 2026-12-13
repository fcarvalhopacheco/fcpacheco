"""Critical paths shared between a local static release and signed-out Pages."""

import os
import re
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import expect

from catalog import read_records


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


def test_project_routes_and_controls(page, origin):
    root = origin + "/fcpacheco/"
    page.goto(root + "projects/")
    expect(page).to_have_url(re.compile(r"/fcpacheco/research/(index.html)?$"))
    project = page.locator('#listing-project-list .listing-title a[href*="projects/hot/"]')
    project.click()
    expect(page.locator("#navbarCollapse .nav-link.active")).to_contain_text(
        "Research & Projects"
    )
    form = page.locator("#cruise-filter")
    expect(form).to_be_visible()
    form.get_by_label("Role").select_option("Chief scientist")
    expect(page.locator(".sailing:visible")).to_have_count(6)
    form.get_by_label("Year").select_option("2026")
    expect(page.locator(".sailing:visible")).to_have_text("Sep 366 (chief)")
    form.get_by_role("button", name="Clear filters").click()
    expect(page.locator(".sailing:visible")).to_have_count(50)
    assert page.goto(root + "publications/").ok
    results = page.locator(".publication:visible")
    form = page.locator("#publication-filter")
    form.get_by_label("Search outputs").fill("WHOTS")
    expect(results.first).to_be_visible()
    assert all("WHOTS" in text.upper() for text in results.all_inner_texts())
    form.get_by_label("Search outputs").fill("10.5194/essd-16-1901-2024")
    expect(results).to_have_count(1)
    expect(results.locator("section#spots-paper h2")).to_be_visible()
    form.get_by_label("Search outputs").fill("no-such-output")
    expect(results).to_have_count(0)
    form.get_by_role("button", name="Clear filters").click()
    expect(results).to_have_count(len(read_records()[1]))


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
