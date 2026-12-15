"""Independent CF table fixtures for the two phosphorus quantities."""

import re
from decimal import Decimal
from pathlib import Path

from bs4 import BeautifulSoup

ARTICLE = Path("projects/cf/index.qmd").read_text(encoding="utf-8")


def test_dop_names_are_distinct_and_use_the_right_basis():
    # CF standard name table v96, canonical mol kg-1 and mol m-3 respectively.
    mass = "moles_of_dissolved_organic_phosphorus_per_unit_mass_in_sea_water"
    volume = "mole_concentration_of_dissolved_organic_phosphorus_in_sea_water"
    lab = BeautifulSoup(ARTICLE, "html.parser").select_one("#metadata-lab")
    assert lab.select_one('[data-name="mass"]').get_text() == mass
    assert lab.select_one('[data-name="volume"]').get_text() == volume
    assert "per kilogram" in lab.select_one('[data-reported="mass"]').get_text()
    variable = lab.select_one("pre code").get_text()
    assert f'"{mass}"' in variable
    assert 'dop:units = "umol kg-1"' in variable


def test_dop_density_conversion():
    def values(unit):
        numbers = re.findall(r"([\d,.]+) " + re.escape(unit), ARTICLE)
        return {Decimal(number.replace(",", "")) for number in numbers}

    # The lesson compares the unchanged number with a conversion by density.
    mass = Decimal("0.20")
    density = Decimal("1025")
    assert values("µmol/kg") == {mass}
    assert values("kg/m³") == {density}
    assert values("µmol/m³") == {mass, mass * density}
    assert values("µmol/L") == {mass * density / 1000}


def test_hot_review_distinguishes_proposals_from_distinct_outcomes():
    issue = "https://github.com/cf-convention/vocabularies/issues/169"
    # Check the item numbers against the corresponding review decision.
    links = {url: label for label, url in re.findall(r"\[([^\]]+)\]\(([^)]+)\)", ARTICLE)}
    assert "19" in links[issue]
    assert f"{issue}#issuecomment-2256116224" in links
    assert re.search(r"\b14\b[^.]*\b96\b", ARTICLE)
    for comment, terms in (
        ("2256116231", ["7", "9"]),
        ("2256116075", ["17", "10"]),
        ("2256116120", ["18", "11"]),
    ):
        label = links[f"{issue}#issuecomment-{comment}"]
        assert re.findall(r"\d+", label) == terms
