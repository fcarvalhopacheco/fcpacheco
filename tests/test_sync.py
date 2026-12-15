"""No network, secrets, real rosters or institutional documents in these fixtures."""

import csv
import shutil
from datetime import date
from io import BytesIO, StringIO
from urllib.error import HTTPError

import pytest

import catalog
import expeditions
import ocean
import sync
import sync_fetch as net
import sync_hot as hot
import sync_reports as reports
import sync_works as works
from publication_review import endpoint

TODAY = date(2099, 5, 10)
OWNER = "Fernando Carvalho Pacheco"
DOI = "10.1234/test-example"
ID = "0000-0002-0376-5338"
SALT = net.HOT + "proc_reports/salt/h9996_salt_report.pdf"


def pdf(lines):
    """A valid one-page text-only PDF made from the test's ASCII strings."""
    stream = (
        "BT /F1 12 Tf 50 710 Td 16 TL\n" + "".join(f"({line}) Tj T*\n" for line in lines) + "ET"
    )
    objects = [
        "<< /Type /Catalog /Pages 2 0 R >>",
        "<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        "<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>",
        "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
        f"<< /Length {len(stream)} >>\nstream\n{stream}\nendstream",
    ]
    body = "%PDF-1.4\n"
    offsets = []
    for n, obj in enumerate(objects, 1):
        offsets.append(len(body))
        body += f"{n} 0 obj\n{obj}\nendobj\n"
    at = len(body)
    body += "xref\n0 6\n0000000000 65535 f \n"
    body += "".join(f"{n:010d} 00000 n \n" for n in offsets)
    return (body + f"trailer\n<< /Root 1 0 R /Size 6 >>\nstartxref\n{at}\n%%EOF\n").encode()


class Fixture:
    def __init__(self):
        self.responses = {}
        self.requests = []

    def get(self, url):
        self.requests.append(url)
        if url not in self.responses:
            raise net.Unavailable("HTTP 404")
        return self.responses[url]

    html = json = get

    def fetch(self, url, kind, previous):
        data = self.get(url)
        if previous.get("sha256") == net.digest(data):
            return None, previous
        return data, {"sha256": net.digest(data)}


@pytest.fixture
def state(tmp_path):
    for f in sync.FILES:
        shutil.copyfile(catalog.RECORDS / f, tmp_path / f)
    return sync.State(tmp_path, tmp_path / "cache", Fixture(), TODAY)


def again(state, history=False):
    return sync.State(state.root, state.cache, state.client, state.today, history)


def roster_page(ns, chief=False):
    job = "P.O." if chief else "Technician UH"
    return f"<pre>F. Pacheco  {job}  {len(ns)}  " + ", ".join(map(str, sorted(ns))) + "</pre>"


def sailing(state, chief=True):
    fixture = state.client.responses
    people = set()
    chiefs = set()
    lines = []
    for entry in expeditions.roster(state.registry):
        n = int(entry["cruise"])
        people.add(n)
        if entry["role"] == expeditions.CHIEF:
            chiefs.add(n)
        d = date.fromisoformat(entry["start_month"] + "-01")
        lines.append(f"{n} TEST 3 {d:%b} - 8 {d:%b} {d.year} R/V {entry['vessel']}")
    lines.append("9998 TEST 27 Dec - 2 Jan 2099 R/V Example")
    people.add(9998)
    if chief:
        chiefs.add(9998)
    fixture[net.HOT + "participants3.html"] = roster_page(people)
    fixture[net.HOT + "participants5.html"] = roster_page(chiefs, True)
    fixture[net.HOT + "cruises1.html"] = "<pre>" + "\n".join(lines) + "</pre>"


@pytest.mark.parametrize("name", sorted(catalog.OWNER))
def test_legacy_roster_and_wrapped_entries(name):
    people = f"<pre>{name}  Technician   UH  5  311, 316–318,<br>318, 320</pre>"
    assert hot.participant(people) == {311, 316, 317, 318, 320}
    chiefs = f"<table><tr><td>{name}</td><td>P.O.</td><td>2</td><td>338,344</td></tr></table>"
    assert hot.participant(chiefs + chiefs, True) == {338, 344}


@pytest.mark.parametrize(
    "row",
    [
        "Fernando Santiago-Mandujano Technician UH 1 311",
        "K. Pacheco Technician UH 1 311",
        "F. Pacheco Volunteer UH 1 311",
        "F. Pacheco Technician Elsewhere 1 311",
        "F. Pacheco Technician UH 1 322-320",
        "F. Pacheco Technician UH 8 322-324",
        "",
        "new page",
    ],
)
def test_false_roster_and_count(row):
    with pytest.raises(ValueError):
        hot.participant("<pre>" + row + "</pre>")


def test_vessel_name_and_next_column_are_separate():
    rows = """<pre>
    9994 TEST 5 Jul - 9 Jul 2098 R/V Kilo-Moana <a>9994</a> Example
    9995 TEST 8 Aug - 12 Aug 2098 R/V Blue Ocean <a>9995</a> Example
    9996 TEST 5 Sep - 11 Sep 2098 R/V Some G. Vessel <a>9996</a> Example
    </pre>"""
    result = hot.ships(rows)
    assert result[9994][2] == "Kilo Moana"
    assert result[9995][2] == "Blue Ocean"
    # Unsupported punctuation must leave a record for review, never truncate a name.
    assert 9996 not in result


def test_calendar_and_ship_credit():
    html = """<pre>32 318 KM2001 6 Jan - 9 Jan 20 R/V Kilo-Moana
    320/ST-22B KM2007 13 Jul - 19 Jul 20 R/V Kilo-Moana
    37 356 SKQ202504S 10 Feb - 14 Feb 25 R/V Sikuliaq
    9997 TEST 27 Dec - 2 Jan 2099 R/V Example
    9998 TEST 12 Mar - 15 Mar 2099 R/V Example cancelled
    9999 TEST 12 Jun - 15 Jun 2099 R/V Example *
    WHOTS-21 TEST 8 May - 15 May 2025 R/V Example</pre>"""
    result = hot.ships(html)
    assert set(result) == {318, 320, 356, 9997}
    assert result[320][2] == "Kilo Moana" and result[356][2] == "Sikuliaq"
    assert result[9997][:2] == (date(2098, 12, 27), date(2099, 1, 2))
    with pytest.raises(ValueError):
        hot.ships("<h1>Unavailable</h1>")
    assert hot.chief_report(
        338, "HOT-338 Chief Scientist Report\nJuly 29th- August 2nd, 2022"
    ) == (date(2022, 7, 29), date(2022, 8, 2))
    for txt in [
        "HOT 322 Chief Scientist Report",
        "HOT-338 Cruise plan",
        "HOT-338 Chief Scientist Report DRAFT",
    ]:
        with pytest.raises(ValueError):
            hot.chief_report(338, txt)


@pytest.mark.parametrize("chief", [True, False])
def test_verified_sailing_reaches_every_view_and_second_sync_is_empty(state, chief):
    sailing(state, chief)
    before = state.summary()["before"]
    state.run(["hot"])
    assert state.summary()["after"] == [before[0] + 1, before[1] + int(chief)]
    original = state.original["expeditions.yml"]
    assert state.save(False)["changed"] == ["expeditions.yml"]
    assert (state.root / "expeditions.yml").read_bytes() == original
    assert not (state.cache / "ledger.json").exists()
    state.save(True)
    known = again(state)
    trips = expeditions.records(registry=known.registry)[1]
    assert trips["HOT-9998"]["start_month"] == "2098-12"
    assert expeditions.annual(trips)[2098] == 1
    assert f"{before[0] + 1} HOT cruises" in expeditions.summary(trips)
    data = list(csv.DictReader(StringIO(expeditions.cruise_csv(known.registry).decode())))
    assert data[-1]["date_precision"] == "month"
    assert data[-1]["start_date"] == data[-1]["end_date"] == data[-1]["report_url"] == ""
    career, _ = catalog.read_records(known.works, known.registry)
    assert any(expeditions.summary(trips) in c["summary"] for c in career["cruises"])
    output = ocean.cruise_log(expeditions.roster(known.registry), [])
    assert 'id="cruise-HOT-9998"' in output and 'data-year="2098"' in output
    known.run(["hot"])
    assert known.save(True)["changed"] == []
    assert known.registry == state.registry
    # A later published cover can add a link and exact dates without a second sailing.
    later = again(known, True)
    source = hot.report_url(9998)
    later.client.responses[source] = pdf(
        ["HOT 9998: Chief Scientist Report", "December 27, 2098 - January 2, 2099"]
    )
    later.run(["hot"])
    info = later.registry["details"]["HOT-9998"]
    assert (info["start"], info["end"]) == ("2098-12-27", "2099-01-02")
    assert info["report"] == source
    later.save(True)
    replay = again(later, True)
    replay.run(["hot"])
    assert replay.save(True)["changed"] == []


def test_declining_rosters_or_conflicts_preserve_reviewed_facts(state):
    sailing(state)
    state.client.responses[net.HOT + "participants5.html"] = roster_page([338], True)
    state.run(["hot"])
    assert state.changes() == {}
    assert state.findings[0]["status"] == "CONFLICT"
    sailing(state)
    url = net.HOT + "cruises1.html"
    state.client.responses[url] = state.client.responses[url].replace(
        "27 Dec - 2 Jan 2099", "27 Dec - 2 Jan 2100"
    )
    state.run(["hot"])
    assert state.changes() == {}
    row = state.registry["details"]["HOT-338"]
    row["report"] = hot.report_url(337)
    with pytest.raises(ValueError):
        state.validate()


def test_html_and_processing_indexes():
    src = "<p>CTD and Salinity processing reports Y2019 (309-317) Y2026 (363-370)</p>"
    fallback = reports.fallback(src, 368)
    assert len(fallback) == 30
    assert not any("h370_" in url for url in fallback)
    assert reports.fallback("<p>Unknown source</p>", 368) == {}
    library = """<a href="proc_reports/wh21_salt_report.pdf">WHOTS-21 Salinity Measurements</a>
    <a href="proc_reports/WHOTS-20_tsgrpt.pdf">WHOTS-20 Thermosalinograph</a>
    <a href="proc_reports/WHOTS-14_ctd.pdf">WHOTS-14 CTD Report</a>
    <a href="proc_reports/WHOTS-13_ctd.pdf">WHOTS-13 CTD Report</a>
    <a href="https://example.org/wh22_ctd.pdf">WHOTS-22 CTD Report</a>"""
    assert {i[1:] for i in reports.links(reports.LIBRARY, library).values()} == {
        (21, "salt"),
        (20, "tsg"),
        (14, "ctd"),
    }
    annual = '<p><a href="rep_y35.pdf">Data Report 35</a></p><p><a href="rep_y36.pdf">Data Report 36</a> (DRAFT)</p>'
    assert list(reports.links(reports.ANNUAL, annual).values()) == [("HOT", 35, "annual")]
    for name in (
        "oxygen",
        "CTD",
        "Hardware",
        "ADCP",
        "Salinity",
        "Thermosalinograph",
        "Meteorological",
    ):
        assert reports.category(name)
    assert reports.links(
        reports.MOORINGS,
        '<a href="https://whots-annual-report.readthedocs.io/_/downloads/whots19-data-report/en/latest/pdf/">Data Report 19</a>',
    )


@pytest.mark.parametrize("name", sorted(catalog.OWNER))
def test_authors_not_mentions(name):
    text = f"July 2, 2022\nHOT-334 Salinity Report Page 1 of 22\nHOT-334 Salinity Measurements\nFirst Author, {name}\nUniversity of Hawaii\nSummary"
    row = reports.cover(text, "HOT", 334, "salt", TODAY)
    assert row["authors"] == ["First Author", name]
    assert row["id"] == "hot-salt-334"
    assert row["releaseDate"] == "2022-07-02"
    assert "HOT-334" not in expeditions.records()[1]
    with pytest.raises(ValueError):
        reports.cover(text.replace("July 2, 2022", ""), "HOT", 334, "salt", TODAY)
    with pytest.raises(ValueError):
        reports.cover(text, "HOT", 333, "salt", TODAY)


@pytest.mark.parametrize(
    "section",
    [
        "Acknowledgements",
        "Participants",
        "References",
        "Distribution",
        "Editor",
        "Data provider",
    ],
)
def test_mentions_are_not_credit(section):
    text = f"April 27, 2026\nWHOTS-21 Salinity Measurements\nFernando Santiago-Mandujano\n{section}\n{OWNER}"
    assert reports.cover(text, "WHOTS", 21, "salt", TODAY) is None
    with pytest.raises(ValueError):
        reports.cover(
            text.replace("Fernando Santiago-Mandujano\n", ""), "WHOTS", 21, "salt", TODAY
        )


def test_contribution_and_annual_titles():
    text = (
        "Hawaii Ocean Time-series Data Report 35: 2023\nBy\n"
        + OWNER
        + "\nJanuary 2026\nUniversity of Hawaii"
    )
    row = reports.cover(text, "HOT", 35, "annual", TODAY)
    assert row["releaseDate"] == "2026-01" and "cruise" not in row
    with pytest.raises(ValueError):
        reports.cover(text.replace("By", "Editors"), "HOT", 35, "annual", TODAY)
    with pytest.raises(ValueError):
        reports.cover(text.replace("2023", "2023 DRAFT"), "HOT", 35, "annual", TODAY)


@pytest.mark.parametrize(
    ("kind", "label", "instrument"),
    [
        ("ctd", "CTD", "CTD"),
        ("adcp", "Shipboard ADCP", "ADCP"),
        ("tsg", "Thermosalinograph", "Thermosalinograph"),
    ],
)
def test_instrument_credit_survives_validation_and_reload(state, kind, label, instrument):
    # The growth rehearsal also runs this test with extra verified records.
    # A new-document test must not replace any of those existing identities.
    known = {w["id"] for w in state.works}
    n = next(i for i in range(88, 1000) if f"whots-{kind}-{i}" not in known)
    title = f"WHOTS-{n} {label} Processing Report"
    path = f"proc_reports/WHOTS-{n}_{kind}.pdf"
    state.client.responses[reports.LIBRARY] = f'<a href="{path}">{title}</a>'
    state.client.responses[net.WHOTS + path] = pdf(["May 1, 2099", title, OWNER, "Summary"])
    state.run(["reports"])
    assert state.summary()["new_reports"] == 1
    assert state.save(True)["changed"] == ["publications.yml"]
    fresh = again(state)
    assert fresh.works[-1]["id"] == f"whots-{kind}-{n}"
    assert {w["id"] for w in fresh.works} == known | {f"whots-{kind}-{n}"}
    assert fresh.works[-1]["instrument"] == instrument
    assert fresh.works[-1]["authors"] == [OWNER]
    fresh.run(["reports"])
    assert not fresh.changes()
    assert fresh.summary()["before"] == state.summary()["before"]


def test_collection_month_is_a_lower_bound_on_the_issue_date(state):
    sailing(state)
    state.run(["hot"])
    state.save(True)
    state = again(state)
    num = state.registry["additions"][-1]["cruise"]
    trip = expeditions.records(registry=state.registry)[1][f"HOT-{num}"]
    assert trip["start_month"] == "2098-12" and "start" not in trip
    title = f"HOT-{num} CTD Processing Report"
    path = f"ctd/h{num}_ctd_report.pdf"
    state.client.responses[reports.PROCESSING] = f'<a href="{path}">{title}</a>'
    state.client.responses[net.HOT + "proc_reports/" + path] = pdf(
        ["November 2098", title, OWNER, "Summary"]
    )
    state.run(["reports"])
    assert any(
        i["id"] == f"hot-ctd-{num}" and i["status"] == "CONFLICT" for i in state.findings
    )
    assert not state.changes()


def test_whots_public_filenames_with_spaces_only():
    path = "proc_reports/UH Contributions to WHOTS17_Cruise_Report.pdf"
    url = net.WHOTS + path.replace(" ", "%20")
    for href in (path, url):
        page = f'<a href="{href}">WHOTS-17 Cruise Report</a>'
        assert reports.links(reports.LIBRARY, page) == {url: ("WHOTS", 17, "cruise")}
    for mark in ("%2f", "%2e", "%2520", "%0a", "%00", "%3f"):
        assert not net.permitted(url.replace("%20", mark))


def test_processing_is_independent_and_detects_revisions(state):
    state.client.responses[reports.PROCESSING] = (
        '<a href="salt/h9996_salt_report.pdf">HOT-9996 Salinity Measurements</a>' * 2
    )
    lines = ["April 27, 2099", "HOT-9996 Salinity Measurements", OWNER, "SUMMARY"]
    state.client.responses[SALT] = pdf(lines)
    state.run(["hot", "reports"])
    assert state.summary()["new_reports"] == 1
    assert state.summary()["before"] == state.summary()["after"]
    assert state.client.requests.count(SALT) == 1
    assert state.save(True)["changed"] == ["publications.yml"]
    again1 = again(state)
    again1.run(["reports"])
    assert again1.changes() == {} and again1.examined == 0
    revised = again(again1, True)
    revised.client.responses[SALT] = pdf([*lines, "Revised"])
    revised.run(["reports"])
    assert not revised.changes()
    assert any(
        x["status"] == "CONFLICT" and x["id"] == "hot-salt-9996" for x in revised.findings
    )
    assert "HOT-9996" not in expeditions.records(registry=revised.registry)[1]
    assert not list(state.cache.rglob("*.pdf"))


@pytest.mark.parametrize("body", [b"<!doctype html>not found", b"%PDF-unreadable", b""])
def test_unreadable_documents(body):
    with pytest.raises(ValueError):
        net.first_pages(body)


def summary(doi=DOI, title="Ocean checks"):
    return {
        "group": [
            {
                "work-summary": [
                    {
                        "put-code": 42,
                        "title": {"title": {"value": title}},
                        "external-ids": {
                            "external-id": [
                                {
                                    "external-id-type": "doi",
                                    "external-id-value": doi,
                                    "external-id-relationship": "self",
                                }
                            ]
                        },
                    }
                ]
            }
        ]
    }


def crossref(doi=DOI):
    return {
        "message": {
            "DOI": doi,
            "type": "journal-article",
            "issued": {"date-parts": [[2026, 1]]},
            "title": ["Ocean checks"],
            "author": [
                {"given": "René", "family": "López"},
                {
                    "given": "Fernando C.",
                    "family": "Pacheco",
                    "ORCID": "https://orcid.org/" + ID,
                },
            ],
            "container-title": ["Example Journal"],
            "volume": "17",
            "issue": "2",
            "page": "21–36",
        }
    }


def test_orcid_discovery_and_preserving_manual_changes(state):
    source = f"https://pub.orcid.org/v3.0/{ID}/works"
    state.client.responses[source] = summary("https://doi.org/" + DOI.upper())
    state.client.responses[works.filters(ID)["crossref"]] = {
        "message": {"items": [crossref()["message"]] * 2}
    }
    state.client.responses[endpoint({"doi": DOI})] = crossref()
    state.run(["works"])
    assert state.summary()["new_works"] == 1
    item = state.works[-1]
    assert item["doi"] == DOI and item["authors"] == ["René López", "Fernando C. Pacheco"]
    assert catalog.csl(item)["author"][0] == {"given": "René", "family": "López"}
    assert "López, René" in catalog.bibtex(item)
    state.save(True)
    duplicate = again(state)
    duplicate.run(["works"])
    assert duplicate.save(True)["changed"] == []
    item = duplicate.works[-1]
    item["description"] = "Keep this note"
    item["name"] = "Curated title"
    duplicate.client.responses[endpoint({"doi": DOI})]["message"]["volume"] = "99"
    duplicate.run(["works"])
    assert (
        item["name"] == "Curated title"
        and item["description"] == "Keep this note"
        and item["volume"] == "17"
    )
    assert any(x["status"] == "CONFLICT" for x in duplicate.findings)


def test_issue_and_article_number_survive_bibliographic_export():
    payload = crossref()
    payload["message"]["article-number"] = "e45"
    item = works.deposit(payload, DOI, ID, None, TODAY)
    csl = catalog.csl(item)
    assert csl["issue"] == "2" and csl["number"] == "e45"
    bib = catalog.bibtex(item)
    assert "number = {2}" in bib and "eid = {e45}" in bib


def dataset():
    return {
        "data": {
            "attributes": {
                "doi": DOI.upper(),
                "titles": [{"title": "New dataset"}],
                "publisher": "Example repository",
                "published": "2024",
                "types": {"resourceTypeGeneral": "Dataset"},
                "creators": [
                    {
                        "name": "Pacheco, Fernando C.",
                        "familyName": "Pacheco",
                        "givenName": "Fernando C.",
                        "nameIdentifiers": [
                            {"nameIdentifier": ID, "nameIdentifierScheme": "ORCID"}
                        ],
                    }
                ],
            }
        }
    }


def test_datacite_creator_identifier():
    obj = dataset()
    row = works.deposit(obj, DOI, ID, None, TODAY)
    assert row["type"] == "Dataset" and row["releaseDate"] == "2024"
    assert works.normalize_doi("DOI:" + DOI.upper()) == DOI
    assert works.normalize_doi("https://dx.doi.org/" + DOI) == DOI
    obj["data"]["attributes"]["creators"][0]["nameIdentifiers"][0]["nameIdentifier"] = (
        "0000-0000-0000-0000"
    )
    with pytest.raises(ValueError):
        works.deposit(obj, DOI, ID, {"newdataset"}, TODAY)


def test_no_self_doi_name_only_and_invalid_payloads(state):
    group = summary()
    group["group"][0]["work-summary"][0]["external-ids"]["external-id"][0][
        "external-id-relationship"
    ] = "part-of"
    assert not works.orcid_works(group, ID, state.flag)
    assert state.findings[-1]["status"] == "CANDIDATE"
    wrong = crossref()
    wrong["message"]["author"][1].pop("ORCID")
    with pytest.raises(ValueError):
        works.deposit(wrong, DOI, ID, None, TODAY)
    with pytest.raises(ValueError):
        works.deposit(crossref(), DOI, ID, {"different"}, TODAY)
    with pytest.raises(ValueError):
        works.orcid_works({}, ID, state.flag)
    with pytest.raises(ValueError):
        works.normalize_doi("javascript:bad")
    with pytest.raises(KeyError):
        works.deposit({"message": {}}, DOI, ID, None, TODAY)
    for title in (
        "<script>",
        "title\nnext",
        "bad [link]",
        "x {{< input >}}",
        "x\x00y",
        "https://example.org",
    ):
        assert not sync.safe_field(title)


class Response(BytesIO):
    status = 200
    headers = {"ETag": '"example"', "Content-Type": "application/json"}
    url = endpoint({"doi": DOI})


class Opener:
    def __init__(self, *values):
        self.calls = []
        self.values = iter(values)

    def open(self, request, timeout):
        assert 0 < timeout <= 15
        self.calls.append(request)
        value = next(self.values)
        if isinstance(value, int):
            raise HTTPError(
                request.full_url,
                value,
                "test",
                {"Retry-After": "4"} if value == 429 else {},
                None,
            )
        if isinstance(value, Exception):
            raise value
        return Response(value)


@pytest.mark.parametrize("status", [403, 404, 301, 302, 307])
def test_nonretryable_http(status):
    opener = Opener(status)
    with pytest.raises(net.Unavailable):
        net.Client(opener, lambda _: None).json(Response.url)
    assert len(opener.calls) == 1


def test_http_backoff_conditional_and_timeout():
    sleeps = []
    opener = Opener(429, 500, b'{"ok":true}', 304)
    client = net.Client(opener, sleeps.append)
    assert client.json(Response.url) == {"ok": True}
    assert len(sleeps) == 2 and sleeps[0] > 3.5 and sleeps[1] > 1.5
    assert client.fetch(Response.url, "json", {"ETag": '"abc"'})[0] is None
    assert opener.calls[-1].get_header("If-none-match") == '"abc"'
    with pytest.raises(net.Unavailable):
        net.Client(Opener(TimeoutError(), TimeoutError(), TimeoutError()), sleeps.append).json(
            Response.url
        )
    assert net.delay("invalid") == 0
    for data in (b"", b"{}", b"{", b"[]"):
        with pytest.raises((net.Unavailable, ValueError)):
            net.Client(Opener(data)).json(Response.url)


def test_zero_network_never_deletes_prior_state(state):
    state.run(list(sync.COLLECTORS))
    assert state.save(True)["changed"] == []
    assert all((state.root / f).read_bytes() == state.original[f] for f in sync.FILES)
    assert state.summary()["findings"]["UNAVAILABLE"] > 0
    for url in (
        "http://hahana.soest.hawaii.edu/hot/participants3.html",
        "https://example.org/fake.pdf",
        net.HOT + "private/data.pdf",
        net.HOT + "proc_reports/../old.pdf",
        net.WHOTS + "proc_reports/plan.pdf",
    ):
        assert not net.permitted(url)


def test_concurrent_edit_is_retained(state):
    sailing(state)
    state.run(["hot"])
    edited = state.original["expeditions.yml"] + b"\n# review\n"
    (state.root / "expeditions.yml").write_bytes(edited)
    with pytest.raises(ValueError):
        state.save(True)
    assert (state.root / "expeditions.yml").read_bytes() == edited


def test_delayed_chief_crosscheck_respects_manual_freeze(state):
    sailing(state, chief=False)
    state.run(["hot"])
    state.save(True)
    later = again(state)
    chiefs = [
        int(r["cruise"])
        for r in expeditions.roster(later.registry)
        if r["role"] == expeditions.CHIEF
    ]
    later.client.responses[net.HOT + "participants5.html"] = roster_page([*chiefs, 9998], True)
    frozen = again(later)
    frozen.policy["freeze"].append("HOT-9998")
    frozen.run(["hot"])
    assert not frozen.changes()
    later.run(["hot"])
    before, after = later.summary()["before"], later.summary()["after"]
    assert after == [before[0], before[1] + 1]
    later.save(True)
    readback = again(later)
    assert readback.registry["additions"][-1]["role"] == expeditions.CHIEF
    readback.client.responses[net.HOT + "participants5.html"] = roster_page(chiefs, True)
    readback.run(["hot"])
    assert not readback.changes() and any(f["status"] == "CONFLICT" for f in readback.findings)


def test_month_only_and_differing_cover_keep_cruise(state):
    sailing(state)
    state.policy["month_only"].append("HOT-9998")
    url = hot.report_url(9998)
    state.client.responses[url] = pdf(
        ["HOT 9998 Chief Scientist Report", "December 27, 2098 - January 2, 2099"]
    )
    state.run(["hot"])
    assert set(state.registry["details"]["HOT-9998"]) == {"report", "sha256"}
    assert state.summary()["new_cruise_links"] == 1 and state.summary()["new_cruise_dates"] == 0
    conflict = again(state)
    conflict.client.responses[url] = pdf(
        ["HOT 9998 Chief Scientist Report", "December 28, 2098 - January 2, 2099"]
    )
    conflict.run(["hot"])
    assert "start" not in conflict.registry["details"]["HOT-9998"]
    assert any(f.get("source") == url and f["status"] == "CONFLICT" for f in conflict.findings)
    conflict.save(True)
    repeated = again(conflict)
    repeated.run(["hot"])
    assert not repeated.changes()
    assert any(f.get("source") == url and f["status"] == "CONFLICT" for f in repeated.findings)


def test_cover_boundaries_and_approved_sources(state):
    title = "AC-40 (WHOTS-17) Thermosalinograph Processing Report"
    text = f"File Location: redacted\nJanuary 19, 2023\n{title}\nFernando C. Pacheco\nSummary"
    item = reports.cover(text, "WHOTS", 17, "tsg", TODAY)
    assert item["name"] == title and item["id"] == "whots-tsg-17"
    assert "redacted" not in str(item)
    for name in ("F. C. Pacheco", "F. Pacheco", "A. Pacheco", "Pacheco"):
        with pytest.raises(ValueError):
            reports.cover(text.replace("Fernando C. Pacheco", name), "WHOTS", 17, "tsg", TODAY)
    with pytest.raises(ValueError):
        sync.validate_work(dict(item, url=SALT, sha256="0" * 64))
    for other in (
        "../unrelated",
        "https://example.org/wh17_salt_report.pdf",
        "proc_reports/WHOTS-17_draft.pdf",
    ):
        assert not reports.links(reports.LIBRARY, f'<a href="{other}">WHOTS-17 Salinity</a>')
    state.client.responses[reports.PROCESSING] = (
        '<a href="salt/h9996_salt_report.pdf">HOT-9996 Salinity</a><a href="salt/h9996_salt_v2.pdf">HOT-9996 Salinity</a>'
    )
    state.run(["reports"])
    assert any(r["status"] == "CONFLICT" and r["id"] == "hot-salt-9996" for r in state.findings)
    assert SALT not in state.client.requests and not state.changes()


def test_weekly_rotation_covers_the_archive_without_a_cache(state):
    from datetime import timedelta

    rows = list(range(53))
    state.weekly = True
    state.scope = "hot"
    state.budget = 8
    seen = set()
    for _ in range(10):
        batch = state.prioritize(rows, str)[: state.budget]
        assert batch[:2] == [0, 1] and len(set(batch)) == 8
        seen.update(batch)
        state.today += timedelta(days=7)
    assert seen == set(rows)


def test_deposit_enrichment_rollback_and_manual_exclusion(state):
    url = endpoint({"doi": DOI})
    state.client.responses[f"https://pub.orcid.org/v3.0/{ID}/works"] = summary()
    state.client.responses[url] = crossref()
    state.client.responses[url]["message"].pop("volume")
    skip = again(state)
    skip.policy["exclude"].append(DOI)
    skip.run(["works"])
    assert not skip.changes() and url not in skip.client.requests
    state.run(["works"])
    state.save(True)
    follow = again(state)
    follow.client.responses[url] = crossref()
    follow.run(["works"])
    assert follow.summary()["enriched_outputs"] == 1 and follow.works[-1]["volume"] == "17"
    follow.save(True)
    check = again(follow)
    assert check.works[-1] == follow.works[-1]
    check.run(["works"])
    assert not check.changes()
    check.works[-1]["publisher"] = "Another journal"
    with pytest.raises(ValueError):
        check.changes()
    changed = again(follow)
    changed.registry["details"]["HOT-338"].pop("start")
    with pytest.raises(ValueError):
        changed.changes()
    assert net.permitted(endpoint({"doi": works.normalize_doi("10.1234/a:s;2.3")}))


def test_atomic_pair_restored_after_partial_write(state, monkeypatch):
    sailing(state)
    state.client.responses[f"https://pub.orcid.org/v3.0/{ID}/works"] = summary()
    state.client.responses[endpoint({"doi": DOI})] = crossref()
    state.run(["hot", "works"])
    assert set(state.changes()) == {"expeditions.yml", "publications.yml"}
    save = sync.atomic

    def interrupted(path, data):
        if path.name == "publications.yml":
            raise OSError("fixture failure")
        save(path, data)

    monkeypatch.setattr(sync, "atomic", interrupted)
    with pytest.raises(OSError):
        state.save(True)
    assert all((state.root / f).read_bytes() == state.original[f] for f in sync.FILES)
    assert not (state.cache / "ledger.json").exists()


def test_dropped_reference_does_not_delete_other_work(state):
    state.client.responses[reports.ANNUAL] = '<a href="rep_y35.pdf">Data Report 35</a>'
    state.run(["reports"])
    assert any(f["status"] == "CONFLICT" and f["id"] == "hot34" for f in state.findings)
    assert state.changes() == {}
    assert any(r["id"] == "hot34" for r in state.works)


def test_coverage_reports_only_decoded_indexes(state):
    client = net.Client(Opener(b"{", b'{"ok":true}'), lambda _: None)
    with pytest.raises(ValueError):
        client.json(Response.url)
    assert not client.received
    assert client.json(Response.url) == {"ok": True}
    assert client.received == {Response.url}
    state.client = client
    # An individual DOI response cannot stand in for an ORCID-filtered search.
    assert not any(state.sources().values())
    client.received.update(works.filters(ID).values())
    client.received.add(state.registry["programs"]["HOT"]["chiefs"])
    assert {k for k, v in state.sources().items() if v} == {
        "crossref",
        "datacite",
        "HOT chiefs",
    }


def test_read_only_review_summary_distinguishes_proposals_and_outages(state):
    sailing(state)
    state.run(["hot"])
    state.flag("CANDIDATE", "ambiguous", "do not print <b>source text</b>")
    report = state.save(False)
    assert report["proposals"] == ["HOT-9998"]
    assert not any(report["retrieved"].values())
    output = sync.review_summary(report)
    assert "0 of 10" in output and "inconclusive" in output
    assert "HOT-9998" in output and "ambiguous" in output
    assert "source text" not in output and "http" not in output
    assert not (state.cache / "ledger.json").exists()
    assert all((state.root / f).read_bytes() == state.original[f] for f in sync.FILES)


def test_require_live_fails_closed_on_an_incomplete_run(state, monkeypatch):
    import sys

    monkeypatch.setattr(sync, "State", lambda **kwargs: state)
    dest = state.root / "summary.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(dest))
    monkeypatch.setattr(sys, "argv", ["sync", "history", "--require-live"])
    with pytest.raises(SystemExit) as rejected:
        sync.main()
    assert rejected.value.code == 2 and not dest.exists()
    monkeypatch.setattr(sys, "argv", ["sync", "history", "--require-live", "--check"])
    with pytest.raises(SystemExit, match="Incomplete primary source coverage"):
        sync.main()
    assert "No records saved" in dest.read_text(encoding="utf-8")
    assert not (state.cache / "ledger.json").exists()
    assert not state.changes()


def response_evidence(state):
    """Simulate transport only. Each collector must still parse independent evidence."""
    client = state.client
    client.received = set(state.source_urls().values())
    client.attempted = set(client.responses)
    client.http = dict.fromkeys(client.attempted, 200)
    client.typed = set(client.attempted)
    state.require_live = True
    state.history = True


def test_http_success_without_matching_content_fails_verification(state):
    for source, url in state.source_urls().items():
        state.client.responses[url] = (
            {"unexpected": True}
            if source in {"ORCID works", "crossref", "datacite"}
            else "<html>Try again</html>"
        )
    response_evidence(state)
    state.run(list(sync.COLLECTORS))
    review = state.save(False)
    assert all(review["retrieved"].values())
    assert not any(e["status"] == "verified" for e in review["evidence"].values())
    assert not review["changed"] and not review["applied"]


def test_roster_sources_are_independent_and_reject_partial_matches(state):
    sailing(state)
    links = state.source_urls()
    state.client.responses[links["HOT participants"]] = "<pre>Unrelated table</pre>"
    state.client.responses[links["HOT chiefs"]] = roster_page([338], True)
    response_evidence(state)
    state.run(["hot"])
    result = state.evidence()
    assert result["HOT vessels"]["status"] == "verified"
    assert result["HOT participants"]["status"] == "unverified"
    chiefs = sum(r["role"] == expeditions.CHIEF for r in expeditions.roster(state.registry))
    assert result["HOT chiefs"]["mismatch"] == chiefs - 1
    assert result["HOT chiefs"]["status"] == "partial"
    assert not state.changes()


def test_known_title_page_preserves_complete_order_and_excludes_contributors():
    row = {
        "series": "Annual data report",
        "name": "HOT Data Report 98: 2097",
        "authors": ["First Author", OWNER],
        "releaseDate": "2098-12",
    }
    text = f"{row['name']}\nDecember 2098\nFirst Author\n{OWNER}\nwith contributions by:\nAnother Person\nSOEST"
    assert reports.known_annual(text, row)
    for changed in (
        text.replace("98:", "99:"),
        text.replace("First Author", "Editor"),
        text.replace("2098", "2097"),
        text.replace("First Author", "Contributors"),
        text.replace(OWNER, "Other Person"),
        text.replace("SOEST", ""),
        "Draft\n" + text,
    ):
        assert not reports.known_annual(changed, row)


def test_processing_cover_required_for_index_verification(state):
    state.client.responses[reports.PROCESSING] = (
        '<a href="salt/h9996_salt_report.pdf">HOT-9996 Salinity</a>'
    )
    state.client.responses[SALT] = pdf(["An unrelated document", OWNER])
    response_evidence(state)
    state.run(["reports"])
    stats = state.evidence()["HOT processing"]
    assert stats["extracted"] == stats["downloaded"] == stats["rejected"] == 1
    assert stats["status"] == "unverified"
    assert not state.changes()


def test_creator_search_requires_matching_deposit_and_orcid(state):
    url = works.filters(ID)["crossref"]
    state.client.responses[url] = {"message": {"items": [crossref()["message"]]}}
    state.client.responses[endpoint({"doi": DOI})] = crossref()
    state.client.responses[state.source_urls()["ORCID works"]] = dict(
        summary(), path=f"/{ID}/works"
    )
    response_evidence(state)
    state.run(["works"])
    for source in ["crossref", "ORCID works"]:
        stats = state.evidence()[source]
        assert stats["status"] == "verified" and stats["new"] == 1
    other = again(state)
    other.client.responses[url]["message"]["items"][0]["author"][1]["ORCID"] = (
        "https://orcid.org/0000-0000-0000-0000"
    )
    response_evidence(other)
    other.run(["works"])
    assert other.evidence()["crossref"]["status"] == "unverified"
    assert other.evidence()["ORCID works"]["status"] == "verified"


def test_reject_wrong_mime_before_decoding(monkeypatch):
    monkeypatch.setattr(Response, "headers", {"Content-Type": "text/html"})
    client = net.Client(Opener(b'{"ok":true}'))
    with pytest.raises(ValueError, match="response type"):
        client.json(Response.url)
    assert client.http[Response.url] == 200 and not client.typed and not client.received


def test_all_collectors_require_attributed_evidence_in_a_read_only_run(state):
    """All eleven scientific paths in one simulated run. Nothing is saved."""
    sailing(state)
    # Only the new cruise is in scope for this fixture's PDF check.
    state.policy["freeze"].extend(
        "HOT-" + r["cruise"] for r in expeditions.roster(state.registry)
    )
    rows = state.client.responses
    rows[hot.report_url(9998)] = pdf(
        ["HOT 9998 Chief Scientist Report", "December 27, 2098 - January 2, 2099"]
    )
    rows[net.HOT + "participants.html"] = "<p>HOT 1-9998 Cruise Participants</p>"
    for index, path, title in (
        (reports.PROCESSING, "salt/h9996_salt_report.pdf", "HOT-9996 Salinity Measurements"),
        (reports.ANNUAL, "rep_y98.pdf", "HOT Data Report 98"),
        (reports.LIBRARY, "proc_reports/WHOTS-98_ctd.pdf", "WHOTS-98 CTD Processing Report"),
        (reports.MOORINGS, "WHOTS-98.pdf", "WHOTS Data Report 98"),
    ):
        rows[index] = f'<a href="{path}">{title}</a>'
        (url,) = reports.links(index, rows[index])
        rows[url] = pdf([title, "By", OWNER, "January 2099", "SOEST"])
    sources = state.source_urls()
    rows[sources["ORCID works"]] = dict(summary(), path=f"/{ID}/works")
    rows[sources["crossref"]] = {"message": {"items": [crossref()["message"]]}}
    rows[endpoint({"doi": DOI})] = crossref()
    data = dataset()
    data["data"]["attributes"]["doi"] = DOI + "-data"
    rows[sources["datacite"]] = {"data": [data["data"]]}
    rows[endpoint({"doi": DOI + "-data", "registry": "datacite"})] = data
    response_evidence(state)
    state.run(list(sync.COLLECTORS))
    report = state.save(False)
    for source, row in report["evidence"].items():
        assert row["status"] == "verified", (source, row, state.findings[:4])
    assert report["summary"]["new_reports"] == 4
    assert report["summary"]["new_works"] == 2
    assert report["summary"]["new_cruise_links"] == 1
    assert not report["applied"] and not (state.cache / "ledger.json").exists()
    assert all((state.root / f).read_bytes() == state.original[f] for f in sync.FILES)


def test_annual_series_bounds_draft_status_and_normalizes_only_the_official_pdf():
    page = """<table><tr><td>
        <a href="rep_y30.pdf">Data Report 30</a>: 2018<br>
        <a href="http://hahana.soest.hawaii.edu/hot/reports/rep_y35.pdf#page=1">Data&nbsp;Report 35</a>: 2023<br>
        <a href="rep_y36.pdf">Data Report 36</a>: 2024<br><strong>(DRAFT)</strong>
    </td><td>Preliminary <a href="rep_y37.pdf">Data Report 37</a></td>
    <td><a href="http://example.org/rep_y38.pdf">Data Report 38</a></td>
    <td><a href="rep_y39.pdf">Data Report 40</a></td></tr></table>"""
    assert reports.links(reports.ANNUAL, page) == {
        net.HOT + "reports/rep_y30.pdf": ("HOT", 30, "annual"),
        net.HOT + "reports/rep_y35.pdf": ("HOT", 35, "annual"),
    }


def test_numbered_report_heading_terminates_credit_but_unknown_names_do_not():
    for line in ("1. SUMMARY", "1 Introduction", "1.2 Methods", "I. Data processing"):
        text = (
            f"April 27, 2099\nHOT-9996 Salinity Measurements\n{OWNER}\n{line}\nAnother Person"
        )
        assert reports.cover(text, "HOT", 9996, "salt", TODAY)["authors"] == [OWNER]
        with pytest.raises(ValueError, match="unexpected line after author names"):
            reports.cover(text.replace(line, "Second Person"), "HOT", 9996, "salt", TODAY)


def test_deposit_conflicts_report_only_the_field_and_preserve_local_metadata(state):
    url = works.filters(ID)["crossref"]
    state.client.responses[url] = {"message": {"items": [crossref()["message"]]}}
    address = endpoint({"doi": DOI})
    state.client.responses[address] = crossref()
    state.run(["works"])
    state.save(True)
    changed = again(state)
    changed.client.responses[address]["message"]["volume"] = "19"
    response_evidence(changed)
    changed.run(["works"])
    info = changed.evidence()["crossref"]
    assert info["different_volume"] == info["conflicts"] == 1
    assert info["status"] == "unverified"
    assert not changed.changes() and changed.works[-1]["volume"] == "17"


def test_declared_oversize_stops_before_reading(monkeypatch):
    class DeclaredLarge(Response):
        headers = {"Content-Length": str(net.MAX_PDF + 1), "Content-Type": "application/pdf"}

        def read(self, *args):
            pytest.fail("Oversized body must not be read")

    client = net.Client(Opener())
    monkeypatch.setattr(client.opener, "open", lambda *args, **kwargs: DeclaredLarge())
    with pytest.raises(net.Unavailable, match="oversized response"):
        client._read(Response.url, {}, net.MAX_PDF)
    assert client.http[Response.url] == 200


@pytest.mark.parametrize(
    ("length", "data", "message"),
    [
        ("0", b"", "empty response"),
        (None, b"123456", "oversized response"),
        ("invalid", b"12345", "invalid response length"),
        ("2", b"12345", "inconsistent response length"),
        ("5", b"1", "inconsistent response length"),
    ],
)
def test_short_missing_or_inconsistent_body_lengths(monkeypatch, length, data, message):
    monkeypatch.setattr(
        Response, "headers", {} if length is None else {"Content-Length": length}
    )
    with pytest.raises(net.Unavailable, match=message):
        net.Client(Opener(data))._read(Response.url, {}, 5)


def test_explicit_movie_prefix_is_still_bounded(monkeypatch):
    monkeypatch.setattr(Response, "headers", {"Content-Length": "200"})
    assert (
        net.Client(Opener(b"frame" * 40))._read(Response.url, {}, 5, prefix=True)[0] == b"frame"
    )


def test_unavailable_cover_causes_are_attributed_to_the_correct_collection(state, monkeypatch):
    failures = {
        net.HOT + "reports/rep_y30.pdf": (
            "HOT annual",
            "hot30",
            "oversized response",
            "oversized",
        ),
        SALT: ("HOT processing", "hot-salt-9996", "empty response", "empty"),
        net.WHOTS + "WHOTS-14_datareport.pdf": (
            "WHOTS annual",
            "whots14",
            "HTTP 404",
            "not_found",
        ),
    }

    def reject(url, kind, previous):
        assert kind == "pdf"
        raise net.Unavailable(failures[url][2])

    monkeypatch.setattr(state.client, "fetch", reject)
    state.budget = len(failures)
    for url, (source, key, _, cause) in failures.items():
        assert (
            state.document(url, key, lambda _: pytest.fail("unexpected parse"), source=source)
            is None
        )
        metrics = state.metrics[source]
        assert metrics[cause] == metrics["checked"] == metrics["unavailable"] == 1
        assert metrics["downloaded"] == 0
    assert not state.changes()
