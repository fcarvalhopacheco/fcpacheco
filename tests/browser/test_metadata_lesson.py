"""Change the CF name and units independently with the keyboard."""

import pytest
from playwright.sync_api import expect


def test_metadata_checks_both_dimension_and_lab_record(page, origin):
    page.set_viewport_size({"width": 320, "height": 640})
    assert page.goto(origin + "/fcpacheco/projects/cf/#check-metadata").ok
    lab = page.locator("#metadata-lab")
    status = lab.get_by_role("status")
    name = lab.locator('[data-result="name"]')
    mass = lab.get_by_role("radio", name="Per unit mass")
    volume = lab.get_by_role("radio", name="Per unit volume")
    kg = lab.get_by_role("radio", name="µmol/kg")
    cubic_metre = lab.get_by_role("radio", name="µmol/m³")

    def check(compatible, faithful):
        expect(status.locator("dd")).to_have_text([compatible, faithful])
        expect(status.locator("p")).not_to_be_empty()
        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth + 1")

    expect(volume).to_be_checked()
    expect(kg).to_be_checked()
    expect(name).to_contain_text("mole_concentration_of_")
    check("No", "No")
    volume.focus()
    page.keyboard.press("Tab")
    expect(kg).to_be_focused()
    page.keyboard.press("ArrowRight")
    expect(cubic_metre).to_be_checked()
    check("Yes", "No")
    expect(status).to_contain_text("density")
    page.keyboard.press("Shift+Tab")
    expect(volume).to_be_focused()
    page.keyboard.press("ArrowLeft")
    expect(mass).to_be_checked()
    expect(name).to_contain_text("per_unit_mass")
    check("No", "No")
    page.keyboard.press("Tab")
    page.keyboard.press("ArrowLeft")
    expect(kg).to_be_checked()
    check("Yes", "Yes")
    lab.locator("summary").click()
    expect(lab.locator("pre")).to_contain_text(name.text_content())


@pytest.mark.parametrize("page", ["no-script"], indirect=True)
def test_metadata_static_solution(page, origin):
    assert page.goto(origin + "/fcpacheco/projects/cf/#check-metadata").ok
    lab = page.locator("#metadata-lab")
    expect(lab.get_by_role("radio")).to_have_count(0)
    solution = lab.locator("details[open]")
    expect(solution.locator("pre")).to_be_visible()
    expect(solution.locator("pre")).to_contain_text('dop:units = "umol kg-1"')
    expect(solution.locator('[data-name="volume"]')).to_be_visible()
    expect(page.locator("main")).to_contain_text("205 µmol/m³")
