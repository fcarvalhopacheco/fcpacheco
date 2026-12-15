"""Check contributor identity, credit, project records, licenses and the two PDFs."""

import hashlib
import html
import json
import re
import subprocess
import sys
import tomllib
import unicodedata
from pathlib import Path

import pytest
import yaml
from pypdf import PdfReader

import catalog
import metadata
import records
from audit import APPROVED, inspect
from lessons import lite_digest
from metadata import BASE, CONFIG, documents, frontmatter, load_content
from publication_review import compare, endpoint


def test_locked_platform_packages():
    manifest = tomllib.loads(Path("pixi.toml").read_text())
    lock = yaml.safe_load(Path("pixi.lock").read_text())
    platforms = set(manifest["workspace"]["platforms"])
    assert platforms == {"osx-64", "osx-arm64", "linux-64"}
    assert sys.version_info[:2] == (3, 12)
    assert CONFIG["project"]["type"] == "website"
    assert set(lock["environments"]) == {"default", "quality", "lab"}
    hashes = {item["conda"]: item["sha256"] for item in lock["packages"]}
    assert all(
        url.startswith("https://conda.anaconda.org/conda-forge/")
        and re.fullmatch("[0-9a-f]{64}", sha)
        for url, sha in hashes.items()
    )
    for name, environment in lock["environments"].items():
        assert platforms == set(environment["packages"])
        for platform, packages in environment["packages"].items():
            files = [p["conda"] for p in packages]
            assert set(files) <= set(hashes)
            for required in (
                "python-3.12.",
                "quarto-1.11.9-",
                "typst-0.15.",
                "ipykernel-",
                "jupyterlite-core-",
                "jupyterlite-pyodide-kernel-",
            ):
                assert any(("/" + required) in url for url in files), (
                    name,
                    platform,
                    required,
                )


def test_records_and_exports():
    person, pubs = catalog.public_records()
    output = Path("downloads")
    assert json.loads((output / "publications.json").read_text()) == pubs
    cv = json.loads((output / "resume.json").read_text())
    assert "selection" not in cv
    assert all("verification" not in row for row in cv["publications"])
    restored = {**cv, "selection": person["selection"]}
    restored["publications"] = [
        {**row, "verification": source["verification"]}
        for row, source in zip(cv["publications"], pubs, strict=True)
    ]
    assert restored == {**person, "publications": pubs}
    bib = (output / "publications.bib").read_text()
    csl = json.loads((output / "publications.csl.json").read_text())
    assert len(csl) == len(pubs) and len({r["id"] for r in pubs}) == len(pubs)
    for r, entry in zip(pubs, csl, strict=True):
        key = r["id"]
        assert (entry["id"], entry["title"]) == (key, r["name"])
        assert [
            " ".join(a[k] for k in ("given", "family", "suffix") if k in a)
            for a in entry["author"]
        ] == r["authors"]
        single = (output / f"citations/{key}.bib").read_text()
        assert single in bib
        assert single.count(" and ") >= len(r["authors"]) - 1
        if "doi" in r:
            assert entry["DOI"] == r["doi"] and r["doi"] in single
    appointment = next(row for row in person["work"] if row["id"] == "hot")
    assert appointment["startDate"] == "2019-10-01"
    assert (
        "employment" in appointment["dateNote"] and "Associate III" in appointment["dateNote"]
    )
    assert person["basics"]["label"] == "Marine Research Specialist"
    assert not any("603" in row["area"] for row in person["education"])


def plain(text):
    return "".join(c for c in unicodedata.normalize("NFKD", text).casefold() if c.isalnum())


def test_bibtex_round_trip_preserves_credit():
    """A citation manager must recover compound surnames, accents and order."""
    parsed = subprocess.check_output(
        ["pandoc", "-f", "bibtex", "-t", "csljson", "downloads/publications.bib"],
        text=True,
    )
    records = json.loads(parsed)
    by_id = {item["id"]: item for item in records}
    _, publications = catalog.public_records()
    assert len(records) == len(by_id) == len(publications)

    def normalized(value):
        value = html.unescape(re.sub(r"<[^>]*>", "", value))
        return "".join(c for c in unicodedata.normalize("NFC", value).casefold() if c.isalnum())

    parts = ("given", "dropping-particle", "non-dropping-particle", "family", "suffix")
    for publication in publications:
        key = publication["id"]
        item = by_id[key]
        assert normalized(item["title"]) == normalized(publication["name"]), key
        assert item.get("DOI") == publication.get("doi"), key
        authors = [normalized(" ".join(a.get(k, "") for k in parts)) for a in item["author"]]
        assert authors == [normalized(name) for name in publication["authors"]], key


def test_conflicting_field_and_conference_evidence():
    career, publications = catalog.read_records()
    # Preserve the verified date precision until there is a matching crew record.
    fieldwork = next(c for c in career["cruises"] if c["id"] == "endeavor-2019")
    assert fieldwork["date"] == "2019"
    assert not re.search(r"\bEN\d+\b", str(fieldwork))
    # Cite the author line of the printed abstract, p. 2054, not the program.
    paper = next(p for p in publications if p["id"] == "operacao-oceano")
    assert paper["authors"][:2] == [
        "Maria Eduarda Alves dos Santos",
        "Fernando Carvalho Pacheco",
    ]
    assert len(paper["authors"]) == 7 and paper["pages"] == "2054"
    assert paper["releaseDate"] == "2012-11" and paper["url"].endswith("#page=2154")
    assert catalog.venue(paper).endswith(", p. 2054")
    assert catalog.venue(dict(paper, pages="2–7")).endswith(", pp. 2–7")


@pytest.mark.parametrize("kind", ["cv", "resume"])
def test_pdf_uses_regular_ubuntu(kind):
    """A condensed face also identifies itself as normal Ubuntu in the font package."""
    reader = PdfReader(f"downloads/fernando-pacheco-{kind}.pdf")
    fonts = {
        str(font.get_object()["/BaseFont"]).lstrip("/").split("+")[-1]
        for page in reader.pages
        for font in page["/Resources"]["/Font"].values()
    }
    assert {"Ubuntu", "Ubuntu-Bold"} <= fonts
    assert not any("Condensed" in name for name in fonts)


@pytest.mark.parametrize("kind", ["cv", "resume"])
def test_pdf_text_links_and_tags(kind):
    person, pubs = catalog.public_records()
    reader = PdfReader(f"downloads/fernando-pacheco-{kind}.pdf")
    assert "/StructTreeRoot" in reader.trailer["/Root"]
    assert person["basics"]["name"] in reader.metadata.title
    if kind == "resume":
        assert len(reader.pages) == 2
    pages = [p.extract_text() for p in reader.pages]
    assert all(len(p) > 750 for p in pages)
    text = plain("\n".join(pages))
    links = [
        str(a.get_object().get("/A", {}).get("/URI", ""))
        for p in reader.pages
        for a in p.get("/Annots", [])
    ]
    for field in ("label", "name"):
        assert plain(person["basics"][field]) in text
    assert "email" not in person["basics"]
    assert not any(link.lower().startswith("mailto:") for link in links)
    assert BASE + "about.html#contact" in links
    assert "contactandprofiles" in text
    assert "marineresearchassociateiii" in text and "hotemployment" in text
    for r in pubs:
        if kind == "cv" or r["id"] in person["selection"]["resume"]:
            assert plain(r["name"]) in text and catalog.primary(r) in links
        if kind == "cv":
            assert plain(" ".join(r["authors"])) in text, r["id"]


def test_public_sources():
    tags, articles = load_content()
    assert tags["artificial-intelligence"] == "Artificial intelligence"
    assert len({a["url"] for a in articles}) == len(articles)
    assert (
        json.loads(Path("downloads/articles.json").read_text())[0]["url"] == articles[0]["url"]
    )
    for doc in documents():
        data = frontmatter(doc)
        if data.get("draft"):
            continue
        assert data["status"] == "reviewed"
        assert data.get("title") or data.get("pagetitle")
        assert data["description"]
        assert doc.relative_to(catalog.ROOT).parts[0] not in (
            "templates",
            "docs",
            "_build",
            "tests",
            "labs",
        )
    for item in articles:
        assert item["url"].startswith(BASE)
        assert item.get("date") or item.get("session")
        assert item.get("date-modified")
    for name, sha in APPROVED.items():
        assert hashlib.sha256(Path(name).read_bytes()).hexdigest() == sha


def test_pages_need_review_before_inclusion(tmp_path, monkeypatch):
    source = tmp_path / "index.qmd"
    monkeypatch.setattr(metadata, "documents", lambda: [source])
    source.write_text("---\ntitle: Draft\ndescription: Draft page\n---\n")
    with pytest.raises(ValueError, match="unreviewed"):
        load_content()
    source.write_text("---\ntitle: Draft\ndraft: true\n---\n")
    assert load_content()[1] == []


@pytest.mark.parametrize("suffix", ["md", "ipynb", "Rmd"])
def test_reject_stray_public_documents(tmp_path, monkeypatch, suffix):
    target = tmp_path / "blog"
    target.mkdir()
    monkeypatch.setattr(metadata, "ROOT", tmp_path)
    monkeypatch.setattr(metadata, "CONFIG", {"project": {"render": ["/blog/"]}})
    (target / f"notes.{suffix}").write_text("Unreviewed")
    with pytest.raises(ValueError, match="Unexpected document"):
        documents()


def test_workspace_integrity_includes_file_names_and_content(tmp_path):
    file = tmp_path / "notebook.ipynb"
    file.write_text("{}")
    first = lite_digest(tmp_path)
    file.write_text("changed")
    second = lite_digest(tmp_path)
    file.rename(tmp_path / "sketch.ipynb")
    assert len({first, second, lite_digest(tmp_path)}) == 3


def test_crossref_comparison_preserves_order_and_rejects_wrong_doi():
    item = next(r for r in catalog.read_records()[1] if r["id"] == "spots-paper")
    assert endpoint(item).startswith("https://api.crossref.org/works/")
    remote = {
        "DOI": item["doi"].upper(),
        "title": [item["name"]],
        "author": [{"name": a} for a in item["authors"]],
        "issued": {"date-parts": [list(map(int, item["releaseDate"].split("-")))]},
    }
    assert not compare(item, {"message": remote})["differences"]
    remote["author"].reverse()
    result = compare(item, {"message": remote})
    assert result["status"] == "review"
    assert result["differences"]["authors"]["registry"] == item["authors"][::-1]
    remote["DOI"] = "unrelated-record"
    with pytest.raises(ValueError, match="different DOI"):
        compare(item, {"message": remote})


def test_datacite_comparison_keeps_source_byline_and_flags_title_changes():
    item = next(r for r in catalog.read_records()[1] if r["id"] == "whots19")
    assert endpoint(item).startswith("https://api.datacite.org/dois/")
    remote = {
        "doi": item["doi"],
        "creators": [{"name": a} for a in item["authors"]],
        "titles": [{"title": item["name"].replace("–", " - ")}],
        "dates": [{"dateType": "Issued", "date": item["releaseDate"]}],
    }
    remote["creators"][item["authors"].index("Fernando Carvalho Pacheco")] = {
        "name": "Carvalho Pacheco, Fernando"
    }
    assert set(compare(item, {"data": {"attributes": remote}})["differences"]) == {"name"}


def test_privacy_check_detects_unapproved_inputs():
    former_contact = b"editor" + b"@example.org"
    for sample in (
        former_contact,
        b"x" * 10000 + b" " + former_contact,
        b"guest" + b"@example.org",
        b"/home/" + b"user/record",
        b"sk-" + 30 * b"x",
        b"password=" + 21 * b"a",
        b"10." + b"40.30.20",
    ):
        with pytest.raises(ValueError):
            inspect("fixture", sample)
    inspect("fixture", b"Public professional profiles")


def test_new_catalog_entry_reaches_derived_views(tmp_path, monkeypatch):
    """Exercise all relationships with an ephemeral record outside the source tree."""
    source = catalog.RECORDS
    (tmp_path / "career.yml").write_bytes((source / "career.yml").read_bytes())
    data = yaml.safe_load((source / "publications.yml").read_text())
    extra = {
        "id": "temporary-test",
        "type": "Processing report",
        "program": "HOT",
        "cruise": "HOT-311",
        "authors": ["Fernando C. Pacheco"],
        "url": "https://example.invalid/",
        "releaseDate": "2020-01",
        "verification": "Test only",
        "projects": ["hot"],
        "publisher": "Fixture",
        "name": "Synthetic test only",
    }
    file = tmp_path / "publications.yml"
    file.write_text(yaml.safe_dump([*data, extra]))
    monkeypatch.setattr(catalog, "RECORDS", tmp_path)
    for module in (catalog, records, metadata):
        monkeypatch.setattr(module, "INC", tmp_path)
    monkeypatch.setattr(catalog, "OUT", tmp_path / "out")
    person, outputs = catalog.read_records()
    assert len(outputs) == len(data) + 1
    # The collector still records this new report, even when listings omit it.
    monkeypatch.setattr(catalog, "SHOW_PROCESSING_REPORTS", False)
    catalog.export(person, outputs)
    records.cv_views(person, outputs)
    records.pdf_input(person, outputs)
    metadata.projects(metadata.load_content()[1], outputs)
    for name in (
        "_publications.md",
        "_cv-outputs.md",
        "_related-hot.md",
        "documents.json",
        "out/publications.json",
        "out/publications.csl.json",
        "out/publications.bib",
    ):
        assert extra["name"] not in (tmp_path / name).read_text()
    assert not (tmp_path / "out/citations/temporary-test.bib").exists()
    monkeypatch.setattr(catalog, "SHOW_PROCESSING_REPORTS", True)
    catalog.export(person, outputs)
    records.cv_views(person, outputs)
    records.pdf_input(person, outputs)
    metadata.projects(metadata.load_content()[1], outputs)
    for name in (
        "_publications.md",
        "_cv-outputs.md",
        "_related-hot.md",
        "documents.json",
        "out/citations/temporary-test.bib",
        "out/publications.json",
        "out/publications.csl.json",
    ):
        assert extra["name"] in (tmp_path / name).read_text(), name
    assert extra["name"] not in (tmp_path / "_related-whots.md").read_text()
    for field, value in (("projects", ["missing"]), ("cruise", "WHOTS-1"), ("cruise", "")):
        file.write_text(yaml.safe_dump([*data, {**extra, field: value}]))
        with pytest.raises(ValueError):
            catalog.read_records()


def test_catalog_grouping_preserves_each_citation_once():
    _, pubs = catalog.read_records()
    index = catalog.publication_groups(pubs)
    assert index.index('id="outputs-papers"') < index.index('id="outputs-processing"')
    for record in pubs:
        assert index.count(f"#title-{record['id']}" + "}") == 1
    with pytest.raises(ValueError, match="unique output group"):
        catalog.publication_groups([{**pubs[0], "type": "Unassigned"}])


def test_bibliography_visibility_preserves_sources(tmp_path, monkeypatch):
    _, all_works = catalog.read_records()
    assert len(all_works) >= 43
    identifiers = {r["id"] for r in all_works}
    required = {f"hot-salt-{i}" for i in (329, 330, 332, 334, 346)}
    required.update(f"whots-tsg-{i}" for i in range(17, 21))
    required.update({"whots-salt-20", "whots-salt-21"})
    assert required <= identifiers
    monkeypatch.setattr(catalog, "SHOW_PROCESSING_REPORTS", False)
    _, public = catalog.public_records()
    assert identifiers - {r["id"] for r in public} == {
        r["id"] for r in all_works if r["type"] == "Processing report"
    }
    assert required.isdisjoint(r["id"] for r in public)
    for kind in ("Dataset", "Journal article", "Technical report"):
        assert catalog.visible(
            {"type": kind, "name": "WHOTS-19 CTD salinity processing", "cruise": "WHOTS-19"}
        )
    catalog.bibliography(tmp_path, all_works)
    assert json.loads((tmp_path / "publications.json").read_bytes()) == all_works
    assert {
        r["id"] for r in json.loads((tmp_path / "publications.csl.json").read_bytes())
    } == identifiers
    assert all(
        catalog.bibtex(r) in (tmp_path / "publications.bib").read_text() for r in all_works
    )
    monkeypatch.setattr(catalog, "SHOW_PROCESSING_REPORTS", True)
    assert catalog.public_records()[1] == all_works
