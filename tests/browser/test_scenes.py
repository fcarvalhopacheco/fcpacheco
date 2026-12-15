"""Science interactions are optional. Test the rendered documents under the Pages prefix."""

import pytest
from playwright.sync_api import expect

WIDTHS = (320, 375, 390, 768, 1024, 1440)


def visit(page, origin, slug):
    assert page.goto(origin + "/fcpacheco/projects/" + slug + "/").ok
    page.evaluate("document.fonts.ready")


def fits(page, width):
    page.set_viewport_size({"width": width, "height": 900})
    assert page.evaluate("document.documentElement.scrollWidth<=innerWidth+1"), width


@pytest.mark.parametrize("page", ["touch"], indirect=True)
def test_whots_mooring(page, origin):
    visit(page, origin, "whots")
    control = page.get_by_label("Explore the mooring")
    depth = page.locator(".depth-pin")
    notes = page.locator(".wh-readout")
    expect(control).to_have_value("z47.5")
    expect(notes).to_contain_text("600 kHz")
    for width in WIDTHS:
        fits(page, width)
        control.focus()
        expect(control).to_be_focused()
        assert control.evaluate("el=>parseFloat(getComputedStyle(el).outlineWidth)") >= 2
        control.select_option("z125")
        expect(depth).to_have_attribute("transform", "translate(0 250)")
        expect(notes).to_contain_text("300 kHz")
        expect(page.locator(".instrument-lens [data-instrument=ADCP]")).to_be_visible()
        page.locator('[data-select="z47.5"] text').tap()
        expect(control).to_have_value("z47.5")
        expect(notes).to_contain_text("2 m bins")
    for key in control.locator("option").evaluate_all("els=>els.map(e=>e.value)"):
        control.select_option(key)
        # Chromium reports a bounding box for unpainted SVG groups. Check the
        # computed display and verify the one painted drawing matches the selection.
        shown = page.locator(".instrument-lens [data-instrument]").evaluate_all(
            "gs=>gs.filter(g=>getComputedStyle(g).display!=='none').map(g=>g.dataset.instrument)"
        )
        assert shown == [control.evaluate("el=>el.selectedOptions[0].dataset.kind")]
        assert notes.locator("p").inner_text()
    expect(page.get_by_role("button", name="Deeper instrument")).to_have_attribute(
        "aria-disabled", "true"
    )
    control.select_option("z105")
    expect(notes).to_contain_text("did not log")
    up = page.get_by_role("button", name="Shallower instrument")
    up.press("Enter")
    expect(control).to_have_value("z95")
    expect(up).to_be_focused()
    page.get_by_role("link", name="Check the recovered record").click()
    expect(page.locator("#observations h2")).to_be_in_viewport()
    expect(page.locator("#whots-film figcaption")).to_contain_text("Fernando C. Pacheco")
    assert not page.locator("video[autoplay]").count()


@pytest.mark.parametrize("page", ["no-script"], indirect=True)
def test_whots_without_script(page, origin):
    visit(page, origin, "whots")
    expect(page.locator("#wh-depth")).to_be_hidden()
    expect(page.locator(".wh-readout")).to_contain_text("600 kHz")
    expect(page.locator(".wh-line svg")).to_be_visible()
    page.locator("details summary").filter(has_text="Instrument depths").click()
    expect(page.locator("#fig-whots")).to_be_visible()
    expect(page.locator('a[download="whots-depths.csv"]')).to_be_visible()
    expect(
        page.locator('#whots-film figcaption a[href="https://www.soest.hawaii.edu/whots/"]')
    ).to_be_visible()


def test_follow_salinity_from_collection_to_comparison(page, origin):
    visit(page, origin, "hot")
    sketch = page.locator(".salt-view svg")
    scene = page.locator(".salt-check")
    for width in WIDTHS:
        fits(page, width)
        scene.get_by_role("button", name="1 · Sensors").press("Space")
        expect(scene.locator("[data-explain=sensor]")).to_be_visible()
        scene.get_by_role("button", name="2 · Bottle").press("Enter")
        expect(scene.locator("[data-explain=sample]")).to_be_visible()
        scene.get_by_role("button", name="3 · Lab").click()
        expect(scene.locator("[data-explain=lab]")).to_be_visible()
        small = scene.evaluate("e=>e.clientWidth<510")
        expect(sketch).to_have_attribute("viewBox", "400 0 400 292" if small else "0 0 800 292")
        scene.get_by_role("button", name="4 · Compare").click()
        expect(scene.locator("output")).to_be_visible()
        expect(sketch).to_have_attribute("viewBox", "0 0 800 292")
        fits(page, width)
    bottle = scene.get_by_label("Bottle", exact=True)
    sensor = scene.get_by_label("CTD", exact=True)
    expect(scene.locator("output")).to_contain_text("Equal values")
    for a, b, expected in [
        ("35.0001", "35.000", "+0.0001"),
        ("34,999", "35.000", "−0.001"),
        ("34.1234", "34.1234", "0.000"),
        ("", "35.000", "Enter two decimal values"),
        ("1e-3", "23", "Enter two decimal values"),
        ("-1", "34", "Enter two decimal values"),
        ("0", "0", "Equal values"),
    ]:
        bottle.fill(a)
        sensor.fill(b)
        expect(scene.locator("output")).to_contain_text(expected)
    page.locator("main p a[href$='#cruise-HOT-330']").first.click()
    expect(page.locator("#cruise-HOT-330")).to_be_visible()
    assert page.locator("a.sailing").count() >= 50


def test_inspect_archived_forecast(page, origin):
    visit(page, origin, "hot-forecast")
    slider = page.get_by_role("slider", name="Lead time")
    expect(slider).to_have_value("114")
    for width in WIDTHS:
        fits(page, width)
        slider.press("Home")
        expect(page.locator("[data-height]")).to_have_text("3.97 m")
        expect(page.locator("[data-hst]")).to_have_text("9 Dec · 02:00 HST")
        slider.press("End")
        expect(page.locator("[data-height]")).to_have_text("2.41 m")
        expect(slider).to_have_value("156")
        rect = page.locator(".wave-canvas img").bounding_box()
        page.locator(".wave-canvas img").click(
            position={"x": rect["width"] * 471 / 660, "y": rect["height"] * 0.47}
        )
        expect(slider).to_have_value("114")
        expect(page.locator("[data-utc]")).to_have_text("14 Dec · 06:00 UTC")
        expect(page.locator("[data-hst]")).to_have_text("13 Dec · 20:00 HST")
        expect(page.locator("[data-height]")).to_have_text("2.29 m")
        assert page.evaluate("""()=>{const a=document.querySelector('.wave-canvas img').getBoundingClientRect();
            const p=document.querySelector('.wave-pin').getBoundingClientRect();
            return Math.abs(p.x+p.width/2-a.x-a.width*471/660)<1.5
            && Math.abs(p.y+p.height/2-a.y-a.height*181.5/383)<1.5}""")
    expect(page.get_by_role("link", name="Open HOT Forecast", exact=True)).to_have_attribute(
        "href", "https://hahana.soest.hawaii.edu/hot/Dreamweaver/hot-forecast/"
    )


def test_spots_years_and_visits(page, origin):
    visit(page, origin, "spots")
    a = page.get_by_label("First site")
    b = page.get_by_label("Second site")
    answer = page.locator(".spot-overlap")
    expect(a.locator("option")).to_have_count(12)
    expect(answer).to_contain_text("1999–2019")
    expect(answer).to_contain_text("21 possible")
    expect(page.locator("[data-history]").first).to_contain_text("311 visits")
    for w in WIDTHS:
        fits(page, w)
        a.select_option("RADCOR")
        b.select_option("GIFT")
        expect(answer).to_contain_text("2013–2015")
        expect(answer).to_contain_text("3 possible")
        a.select_option("Irminger Sea")
        b.select_option("Iceland Sea")
        expect(answer).to_contain_text("1985–2019")
        fits(page, w)
    b.select_option("Irminger Sea")
    expect(answer).to_contain_text("Select a different site")


@pytest.mark.parametrize("page", ["no-script"], indirect=True)
def test_sample_and_catalog_examples_work_without_scripts(page, origin):
    visit(page, origin, "mets")
    example = page.locator(".oxygen-key")
    measurement, quality, method = example.locator("summary").all()
    for width in WIDTHS:
        fits(page, width)
        expect(example.locator("details[open]")).to_contain_text(
            "moles_of_oxygen_per_unit_mass_in_sea_water"
        )
        quality.press("Enter")
        expect(example.locator("details[open]")).to_contain_text("QF_Oxygen")
        expect(example.locator("details[open]")).to_contain_text("OXYGEN_FLAG_W")
        method.press("Space")
        expect(example.locator("details[open]")).to_contain_text("OXYGEN_SOPf")
        measurement.click()
        fits(page, width)
    visit(page, origin, "cf")
    sample = page.locator(".sample-context")
    expect(sample.locator("code").first).to_contain_text("time latitude longitude pressure")
    sample.locator("summary").last.press("Space")
    flags = sample.locator("details").last
    expect(flags.locator("code")).to_be_visible()
    expect(flags).to_contain_text("dop_qc:flag_values = 1b, 2b, 3b")
    expect(flags).to_contain_text("accepted questionable rejected")
    for width in WIDTHS:
        fits(page, width)
        if width <= 390:
            assert sample.locator(".sample-spec").evaluate(
                "el=>el.offsetWidth>=el.parentElement.clientWidth-1"
            )


def test_places_and_catalog_navigation(page, origin):
    assert page.goto(origin + "/fcpacheco/about.html").ok
    journey = page.locator(".journey li")
    expect(journey.locator("b")).to_have_text(["Brazil", "Australia", "Bermuda", "Hawaiʻi"])
    for width in WIDTHS:
        fits(page, width)
        top = journey.evaluate_all("els=>els.map(el=>el.getBoundingClientRect().top)")
        assert top[0] == top[1] and top[2] == top[3]
        if width <= 390:
            assert top[1] < top[2]
        if width == 1440:
            assert top[0] == top[-1]
    assert page.goto(origin + "/fcpacheco/publications/").ok
    jump = page.get_by_role("navigation", name="Jump to output type")
    expect(jump).to_be_visible()
    expect(jump.get_by_role("link").first).to_contain_text("Scientific articles")
    expect(jump.get_by_role("link", name="Thesis")).to_be_visible()
    for label in jump.get_by_role("link").all():
        label.press("Enter")
        fragment = label.evaluate("link=>link.hash")
        assert fragment.startswith("#outputs-")
        page.wait_for_url("**/" + fragment)
        group = page.locator(fragment)
        expect(group).to_be_visible()
        assert group.evaluate("el=>!!el.closest('.pub-group').querySelector('.publication')")
    page.get_by_label("Search publications").fill("SPOTS Dataset 10.26008")
    expect(jump.get_by_role("link")).to_have_count(1)
    expect(page.locator(".pub-group:visible .pub-group-title")).to_have_text(
        "Datasets and data products"
    )
    page.evaluate("location.hash='whots19'")
    expect(page.locator("section#whots19")).to_be_visible()
    expect(page.get_by_label("Search publications")).to_have_value("")
    for slug in ("hot", "whots"):
        visit(page, origin, slug)
        group = page.locator("#explore-further details.related-outputs")
        expect(group.locator("summary")).to_be_visible()
        group.locator("summary").press("Enter")
        assert group.locator('a[href*="/publications/"]:visible').count() > 5


def test_field_links_and_expanded_code_contrast(page, origin):
    from quality_data import verified

    page.set_viewport_size({"width": 375, "height": 812})
    visit(page, origin, "hot")
    tags = page.locator(".quarto-category a")
    assert tags.count() and tags.evaluate_all(
        "els => els.every(a => a.getBoundingClientRect().height >= 24)"
    )
    visit(page, origin, "mets")
    page.add_script_tag(path=verified("axe.min.js"))
    for button in page.locator(".oxygen-fields summary").all()[1:]:
        button.press("Enter")
        issues = page.evaluate("""async () => (await axe.run(
          document.querySelector(".oxygen-key"),
          {runOnly:["color-contrast","target-size"],resultTypes:["violations"]}
        )).violations.map(v=>v.id)""")
        assert not issues


def test_deferred_controls_reserve_space(page, origin):
    """Loading an optional control should not move the material below it."""
    for path, selector in (
        ("projects/spots/", ".spot-compare"),
        ("projects/whots/", ".wh-controls"),
        ("projects/hot/", ".salt-steps"),
        ("projects/hot-forecast/", ".wave-tools label"),
        ("publications/", "#publication-filter"),
    ):
        assert page.goto(origin + "/fcpacheco/" + path).ok
        page.evaluate("document.fonts.ready")
        element = page.locator(selector)
        expect(element).to_be_visible()
        for width in (390, 1440):
            page.set_viewport_size({"width": width, "height": 920})
            before, reserved, visible = element.evaluate("""el => {
                const height = el.getBoundingClientRect().height;
                el.hidden = true;
                const space = el.getBoundingClientRect().height;
                const visible = getComputedStyle(el).visibility;
                el.hidden = false;
                return [height, space, visible];
            }""")
            assert visible == "hidden" and abs(before - reserved) < 1, (path, width)
