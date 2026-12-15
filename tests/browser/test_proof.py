"""Acceptance requires a live Python runtime, not a notebook viewer."""

import json
import os
import re
import time
from pathlib import Path

import pytest
from playwright.sync_api import expect

from expeditions import roster
from quality_data import verified

SHOTS = Path(
    ".review/demo-screens" if os.getenv("PORTFOLIO_DEMO") == "1" else ".review/screens"
)


def wait_for_kernel(page):
    expect(page.locator(".jp-Notebook").first).to_be_visible(timeout=90000)
    # JupyterLite paints the editor while the asynchronous WebAssembly kernel starts.
    expect(
        page.locator('.jp-Toolbar-kernelName[aria-label="Python (Pyodide)"]').first
    ).to_be_attached(timeout=90000)
    expect(
        page.locator('.jp-Notebook-ExecutionIndicator[data-status="idle"]').first
    ).to_be_attached(timeout=180000)


def check_lesson_links(page, origin, slug):
    for label, path in (
        ("Return to the tutorial", f"tutorials/{slug}/"),
        ("Notebook help", "getting-started/notebooks.html"),
    ):
        link = page.get_by_role("link", name=label, exact=True).first
        expect(link).to_have_attribute("href", f"{origin}/fcpacheco/{path}")


def run_cell(page, number, edited=None, *, toolbar=False):
    cell = page.locator(".jp-Notebook .jp-CodeCell").nth(number)
    editor = cell.locator(".cm-content").first
    editor.click()
    expect(editor).to_be_focused()
    if edited:
        page.keyboard.press("ControlOrMeta+a")
        page.keyboard.insert_text(edited)
    if toolbar:
        page.locator('.jp-NotebookPanel-toolbar [title^="Run this cell"]').first.click()
    else:
        page.keyboard.press("Control+Enter")
    expect(cell.locator(".jp-InputPrompt").first).to_have_text(
        re.compile(r"\[\d+\]:"), timeout=150000
    )
    expect(cell.locator(".jp-OutputArea-error")).to_have_count(0)
    return cell.locator(".jp-OutputArea")


def save_and_export(page):
    page.locator(
        '.jp-NotebookPanel-toolbar [title^="Save and create checkpoint"]'
    ).first.click()
    expect(page.locator(".jp-mod-dirty")).to_have_count(0)
    page.locator(".lm-MenuBar-item").filter(has_text="File").first.click()
    with page.expect_download() as pending:
        page.locator('.lm-Menu-item[data-command="docmanager:download"]').click()
    download = pending.value
    assert download.suggested_filename == "sampling.ipynb"
    assert download.failure() is None
    notebook = json.loads(download.path().read_bytes())
    return [c for c in notebook["cells"] if c["cell_type"] == "code"]


@pytest.mark.parametrize("page", ["no-script"], indirect=True)
def test_static_lesson_and_unfiltered_records(page, origin):
    root = origin + "/fcpacheco/"
    assert page.goto(root + "tutorials/sampling/").ok
    expect(page.locator("#sampler")).to_be_hidden()
    expect(page.locator("#sampling-static")).to_be_visible()
    expect(page.locator('#sampling-static a[href="#fig-distribution"]')).to_be_visible()
    expect(page.locator("#fig-distribution img").first).to_be_visible()
    expect(page.locator("main")).to_contain_text("A probability: 0.636409")
    assert page.goto(root + "publications/").ok
    expect(page.locator("#publication-filter")).to_be_hidden()
    publications = page.locator(".publication")
    assert publications.count() > 0
    expect(page.locator(".publication:visible")).to_have_count(publications.count())
    assert page.goto(root + "tutorials/evaluations/").ok
    expect(page.locator("#answer-lab fieldset")).to_be_hidden()
    expect(page.locator("#answer-lab details li:visible")).to_have_count(5)
    assert page.goto(root + "projects/hot/").ok
    expect(page.locator(".log-detail:visible")).to_have_count(0)
    page.locator('.sailing[href="#cruise-HOT-366"]').click()
    expect(page.locator(".log-detail:visible")).to_have_count(1)
    expect(page.locator("#cruise-HOT-366")).to_contain_text("Chief scientist")
    page.locator("#cruise-HOT-366 .log-close").click()
    expect(page.locator(".log-detail:visible")).to_have_count(0)
    assert roster()
    expect(page.locator(".sailing:visible")).to_have_count(len(roster()))


def test_sampling_startup_error_and_retry(page, origin):
    # A blocked worker is a recoverable failure. Simulate it once, then let
    # the same browser perform a real calculation without reloading the page.
    page.add_init_script("""
        const start = window.Worker;
        window.Worker = function (...args) {
          if (!String(args[0]).endsWith("/sampling-worker.js")) return new start(...args);
          window.Worker = start;
          throw new Error("Blocked in this test");
        };
    """)
    page.goto(f"{origin}/fcpacheco/tutorials/sampling/")
    form = page.get_by_role("form", name="Python sampling experiment")
    button = form.get_by_role("button", name="Run Python")
    button.click()
    expect(form).to_contain_text("Python could not start")
    expect(button).to_be_enabled()
    expect(page.locator("#fig-distribution img").first).to_be_visible()
    button.click()
    expect(form).to_contain_text("63.64%", timeout=120000)


def test_sampling(page, origin):
    starts = []
    page.on(
        "worker",
        lambda worker: (
            starts.append(worker.url) if worker.url.endswith("/sampling-worker.js") else None
        ),
    )
    address = f"{origin}/fcpacheco/tutorials/sampling/"
    page.goto(address)
    expect(page.locator("main")).to_contain_text("A probability: 0.636409")
    expect(page.locator("#fig-distribution img").first).to_be_visible()
    expect(page.locator("#eq-softmax")).to_be_attached()
    expect(page.locator("#ref-holtzman2020")).to_be_attached()
    form = page.get_by_role("form", name="Python sampling experiment")
    expect(page.locator("#sampling-static")).to_be_hidden()
    run = form.get_by_role("button", name="Run Python")
    assert not starts
    first = time.monotonic()
    # A second submit in the same event loop must reuse the pending call.
    run.evaluate("button => { button.click(); button.form.requestSubmit(); }")
    expect(run).to_be_disabled()
    expect(form).to_contain_text("63.64%", timeout=120000)
    cold = time.monotonic() - first
    expect(form).to_contain_text("1,273 draws")
    expect(form.get_by_role("meter", name="Probability of A pier")).to_be_visible()
    expect(form.get_by_role("meter", name="Probability of E reef")).to_be_visible()
    slider = form.get_by_role("slider")
    slider.focus()
    page.keyboard.press("Home")
    expect(form).to_contain_text("100.00%")
    expect(form.get_by_label("Temperature")).to_have_value("0")
    form.get_by_label("Temperature").fill("2")
    second = time.monotonic()
    run.click()
    expect(form).to_contain_text("42.87%")
    print(f"Sampling UI first {cold:.3f}s, repeat {time.monotonic() - second:.3f}s")
    form.get_by_label("Top-k").fill("1")
    run.click()
    expect(form).to_contain_text("100.00%")
    expect(form.locator("progress")).to_be_hidden()
    form.get_by_role("button", name="Reset").click()
    expect(form).to_contain_text("Python ready")
    expect(form.get_by_label("Temperature")).to_have_value("1")
    expect(form.locator("meter")).to_have_count(0)
    form.get_by_label("Top-p").fill("0.8")
    run.click()
    expect(form).to_contain_text("2 of 5", timeout=120000)
    expect(form.get_by_role("meter")).to_have_count(5)
    page.add_script_tag(path=verified("axe.min.js"))
    violations = form.evaluate("""async el => (await axe.run(el, {
        runOnly: {type:'tag',values:['wcag2a','wcag2aa','wcag21a','wcag21aa','wcag22aa']}
    })).violations.map(row=>row.id)""")
    assert not violations, violations
    form.get_by_label("Temperature").fill("-1")
    run.click()
    expect(form.get_by_label("Temperature")).to_be_focused()
    assert not form.evaluate("form=>form.checkValidity()")
    form.get_by_label("Temperature").fill("1")
    run.focus()
    page.keyboard.press("Enter")
    expect(form).to_contain_text("2 of 5", timeout=120000)
    form.screenshot(path=SHOTS / "exercise.png")
    page.set_viewport_size({"width": 375, "height": 812})
    form.get_by_label("Top-k").fill("1")
    run.click()
    expect(form).to_contain_text("100.00%")
    form.screenshot(path=SHOTS / "exercise-375.png")
    page.set_viewport_size({"width": 320, "height": 812})
    page.add_style_tag(content="html {font-size:34px!important}")
    assert form.evaluate("el => el.scrollWidth <= el.clientWidth+1")
    expect(form.locator(".token")).to_have_count(5)
    assert len(starts) == 1
    print("Exercise A: 63.64% → 42.87% → 100.00%; reset, p=.8 retained 2, one worker")


def check_worker_scope(page):
    # Port-free local tests intercept requests and disable registration.
    # Check a real browser context with workers allowed on CI and on Pages.
    if os.getenv("PORTFOLIO_HTTP") != "pair":
        assert page.evaluate("""async () => {
            const sw = navigator.serviceWorker;
            return sw && !sw.controller && !(await sw.getRegistrations()).length;
        }""")


def test_notebook_edit_and_figure(page, origin):
    page.set_viewport_size({"width": 375, "height": 812})
    page.goto(f"{origin}/fcpacheco/tutorials/sampling/")
    opening = time.monotonic()
    page.get_by_role("link", name="Run in browser", exact=True).click()
    assert "/fcpacheco/labs/notebooks/" in page.url and "sampling.ipynb" in page.url
    wait_for_kernel(page)
    expect(page.locator("#lesson-status")).to_contain_text("Python ready")
    print(f"Notebook click to idle kernel {time.monotonic() - opening:.3f}s")
    notebook = page.locator(".jp-Notebook").first
    assert notebook.bounding_box()["width"] >= 330
    check_lesson_links(page, origin, "sampling")
    expect(notebook.get_by_role("link", name="Return to the tutorial").first).to_be_visible()
    for width in (320, 375, 768, 375):
        page.set_viewport_size({"width": width, "height": 812})
        trust = page.locator(".jp-NotebookTrustedStatus")
        expect(trust).to_be_visible()
        # Wait for Lumino to reposition its panels after a resize. Check the
        # label really receives pointer input, including when a toolbar moves.
        trust.hover()
        bounds = trust.evaluate("""e => {
          const box=e.getBoundingClientRect();
          const parent=document.querySelector('#menu-panel-wrapper').getBoundingClientRect();
          const target=document.elementFromPoint(box.x+box.width/2,box.y+box.height/2);
          return {width:innerWidth, right:box.right, bottom:box.bottom,
                  panel:parent.bottom, reachable:e.contains(target)};
        }""")
        assert bounds["right"] <= bounds["width"], bounds
        assert bounds["bottom"] <= bounds["panel"] + 1, bounds
        assert bounds["reachable"], bounds
    original = run_cell(page, 0)
    expect(original).to_contain_text("Temperature = 1")
    changed = run_cell(
        page,
        0,
        'temperature = 2.0\nlogits = [4, 3, 2, 1, 0]\nprint(f"Temperature = {temperature:g}")',
        toolbar=True,
    )
    expect(changed).to_contain_text("Temperature = 2", timeout=30000)
    changed.evaluate("el => el.scrollIntoView({block:'center'})")
    page.screenshot(path=SHOTS / "notebook-375.png")
    page.set_viewport_size({"width": 768, "height": 1024})
    run_cell(page, 1)
    expect(run_cell(page, 2)).to_contain_text("A probability: 0.428656")
    page.set_viewport_size({"width": 1440, "height": 954})
    figure = run_cell(page, 3).locator("img").first
    expect(figure).to_be_visible(timeout=120000)
    assert figure.evaluate("el => el.naturalWidth > 250 && el.naturalHeight > 100")
    figure.evaluate("el => el.scrollIntoView({block:'center'})")
    page.screenshot(path=SHOTS / "notebook.png")
    expect(run_cell(page, 4)).to_contain_text("Observed share of A:")
    expect(run_cell(page, 5)).to_contain_text("disagrees with record")
    cells = save_and_export(page)
    assert len(cells) == 6 and all(cell["execution_count"] for cell in cells)
    assert "temperature = 2.0" in "".join(cells[0]["source"])
    assert "A probability: 0.428656" in str(cells[2]["outputs"])
    assert any("image/png" in o.get("data", {}) for o in cells[3]["outputs"])
    print("Edited, executed and exported the notebook at T=2. P(A)=0.428656 with the chart.")
    check_worker_scope(page)
    page.reload()
    wait_for_kernel(page)
    expect(
        page.locator(".jp-Notebook .jp-CodeCell").first.locator(".cm-content")
    ).to_contain_text("temperature = 2.0")
    page.locator(
        '.jp-NotebookPanel-toolbar [title^="Restart the kernel and run all cells"]'
    ).first.click()
    page.locator(".jp-Dialog .jp-mod-accept").click()
    outputs = page.locator(".jp-Notebook .jp-CodeCell")
    expect(outputs.nth(2).locator(".jp-OutputArea")).to_contain_text(
        "A probability: 0.428656", timeout=180000
    )
    expect(outputs.nth(5).locator(".jp-OutputArea")).to_contain_text(
        "disagrees with record", timeout=120000
    )
    expect(page.locator(".jp-OutputArea-error")).to_have_count(0)
    check_worker_scope(page)
    print("The saved edit survived reload and a complete kernel restart.")


@pytest.mark.parametrize(
    "slug, expected",
    [
        (
            "access",
            [
                "('events', 1)",
                "Ticket 12: None",
                "8 policy checks passed",
                "Assistant: Ticket unavailable.",
                "analyst ['station', 'salinity']",
            ],
        ),
        (
            "routing",
            [
                "Word overlap: 0.0",
                "Similarity to edit: 0.979",
                None,
                "Find public references",
                "minimum gap 0.12 | observed 0.049 | clarify",
                "held-out tie",
            ],
        ),
        (
            "evaluations",
            [
                "No evidence",
                "Failed: ['library-note']",
                "Regression detected: ['library-note']",
                "Tool check caught: calendar",
            ],
        ),
    ],
)
def test_workshop_notebooks(page, origin, slug, expected):
    page.goto(f"{origin}/fcpacheco/tutorials/{slug}/")
    page.get_by_role("link", name="Run in browser", exact=True).click()
    # GitHub Pages redirects index.html to its directory URL.
    base = f"{origin}/fcpacheco/labs/notebooks/"
    assert page.url.split("#", 1)[0] in (
        f"{base}?path={slug}.ipynb",
        f"{base}index.html?path={slug}.ipynb",
    )
    wait_for_kernel(page)
    check_lesson_links(page, origin, slug)
    expect(page.locator(".jp-Notebook .jp-CodeCell")).to_have_count(len(expected))
    for number, text in enumerate(expected):
        output = run_cell(page, number)
        if text:
            expect(output).to_contain_text(text, timeout=15000)
        if slug == "access" and number == 2:
            expect(output).to_contain_text("Returned: 2")
        elif slug == "routing" and number == 4:
            expect(output).to_contain_text("minimum gap 0.02 | observed 0.049 | gateway")
        elif slug == "evaluations" and number == 2:
            expect(output).to_contain_text("Failed after adding the note: []")
    output.first.evaluate("el => el.scrollIntoView({block:'center'})")
    page.screenshot(path=SHOTS / f"notebook-{slug}.png")
    print(f"Executed all {len(expected)} {slug} cells in Pyodide.")


def test_evidence_lab(page, origin):
    page.goto(f"{origin}/fcpacheco/tutorials/evaluations/#check-an-answer")
    lab = page.locator("#answer-lab")
    picker = lab.get_by_role("group", name="Choose a simulated reply")
    expect(picker).to_be_visible()
    expect(lab.locator('[data-result="answer"]')).to_have_text("A catalog is never like a map.")
    checks = lab.locator("dd")
    for case, outcomes, reading in (
        ("Correct answer", ["Pass", "Pass", "Pass"], "agree"),
        ("Correct paraphrase", ["Fail", "Fail", "Pass"], "analogy"),
        ("Wrong claim with a matching keyword", ["Pass", "Fail", "Pass"], "floor plan"),
        ("Missing evidence", ["Pass", "Pass", "Fail"], "trace"),
        ("Reversed meaning", ["Pass", "Fail", "Pass"], "reverses"),
    ):
        picker.get_by_role("radio", name=case).check()
        expect(checks).to_have_text(outcomes)
        expect(lab.locator('[data-result="reading"]')).to_contain_text(reading)
    picker.get_by_role("radio", name="Reversed meaning").focus()
    page.keyboard.press("ArrowRight")
    expect(picker.get_by_role("radio", name="Correct answer")).to_be_checked()
    expect(checks).to_have_text(["Pass"] * 3)
    lab.get_by_text("Compare all five replies").click()
    expect(lab.locator("details li:visible")).to_have_count(5)
    lab.get_by_text("Compare all five replies").click()
    lab.screenshot(path=SHOTS / "evaluation.png")


def test_status_recovery(page, origin):
    """Drive the release status component through slow startup, a fault and a restart."""
    # Use native DOM signals on a small fixture without starting the real interpreter.
    page.set_content("""
    <main class="jp-Notebook">
      <div class="jp-Toolbar-kernelName" aria-label="Python (Pyodide)"></div>
      <div class="jp-Notebook-ExecutionIndicator" data-status="starting"></div>
    </main>
    """)
    page.clock.install()
    page.add_script_tag(url=origin + "/fcpacheco/labs/notebooks/notebook.js")
    status = page.get_by_role("status")
    expect(status).to_contain_text("Preparing the Python kernel")
    indicator = page.locator(".jp-Notebook-ExecutionIndicator")

    def signal(state):
        indicator.evaluate("(node, state) => node.dataset.status = state", state)

    page.clock.fast_forward(91_000)
    expect(status).to_contain_text("Still waiting for Python")
    page.evaluate("document.body.append(document.createElement('footer'))")
    expect(status).to_contain_text("Still waiting for Python")
    signal("idle")
    expect(status).to_contain_text("Python ready")
    signal("busy")
    expect(status).to_contain_text("Executing Python")
    page.locator("main").evaluate(
        "node => node.insertAdjacentHTML('beforeend','<pre class=jp-OutputArea-error></pre>')"
    )
    signal("idle")
    expect(status).to_contain_text("Check the cell error")
    page.locator("pre").evaluate("node => node.remove()")
    signal("busy")
    signal("idle")
    expect(status).to_contain_text("Execution finished")
    signal("disconnected")
    page.clock.fast_forward(91_000)
    expect(status).to_contain_text("disconnected")
    signal("restarting")
    expect(status).to_contain_text("Preparing")
    signal("idle")
    expect(status).to_contain_text("Python ready")
    page.clock.fast_forward(91_000)
    expect(page.locator("#lesson-status")).to_be_hidden()
