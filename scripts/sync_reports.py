"""Index-led report discovery. Neither the roster nor PDF metadata establishes credit."""

import re
from datetime import datetime
from urllib.parse import urljoin, urlsplit

from bs4 import BeautifulSoup

from catalog import OWNER
from expeditions import records
from sync_fetch import HOT, WHOTS, Unavailable, permitted

PROCESSING = HOT + "proc_reports/proc_reports.html"
ANNUAL = HOT + "reports/reports.html"
LIBRARY = WHOTS + "cruise_reports.html"
MOORINGS = WHOTS + "documents.html"
SOURCES = {
    PROCESSING: "HOT processing",
    ANNUAL: "HOT annual",
    LIBRARY: "WHOTS processing",
    MOORINGS: "WHOTS annual",
}
CATEGORIES = {
    "salt": ("Salinity", r"salinity|salt"),
    "tsg": ("Thermosalinograph", r"thermosalinograph|thermosal|tsg"),
    "adcp": ("ADCP", r"adcp|doppler"),
    "oxygen": ("Dissolved oxygen", r"oxygen|\bo2\b"),
    "met": ("Meteorology", r"meteorolog|\bmet\b"),
    "hardware": ("Hardware", r"hardware"),
    "ctd": ("CTD", r"ctd"),
    "cruise": ("Cruise operations", r"cruise report|cruiserpt"),
    "annual": ("Annual data", r"data report|rep_y"),
    "hydro": ("Hydrography", r"hydrograph"),
}
STOP = re.compile(
    r"^(?:summary|abstract|introduction|contact|affiliations?|acknowledg\w*|references?|participants?|personnel|distribution|contributors?|edited|editors?|data providers?|chief scientist|watch leader|cruise personnel|prepared for|table of contents|[0-9]+\.)\b",
    re.I,
)
AUTHOR = re.compile(r"^(?:by|prepared by|written by|authors?)\b[:\s]*", re.I)


def category(hint):
    return next(
        (k for k, (_, pattern) in CATEGORIES.items() if re.search(pattern, hint, re.I)), None
    )


def report_key(program, number, kind):
    return (
        f"{program.lower()}{number}"
        if kind == "annual"
        else f"{program.lower()}-{kind}-{number}"
    )


def entry_text(anchor):
    """Scope status labels to one entry, even in a shared table cell."""
    container = anchor.find_parent(["td", "li", "p"]) or anchor.parent
    if len(container.select("a[href],option[value]")) == 1:
        return container.get_text(" ", strip=True)
    parts = []
    for node in anchor.next_elements:
        if getattr(node, "name", None) in ("a", "option") or container not in node.parents:
            break
        if isinstance(node, str):
            parts.append(node.strip())
    return " ".join(parts)


def links(index, html):
    """Allow only matching report URLs from the named official collection."""
    program = "HOT" if index.startswith(HOT) else "WHOTS"
    soup = BeautifulSoup(html, "html.parser")
    annual = index in (ANNUAL, MOORINGS)
    results = {}
    for a in soup.select("a[href],option[value]"):
        label = " ".join(a.get_text(" ", strip=True).split())
        href = a.get("href", a.get("value", ""))
        if re.search(r"draft|prelim|cancel|plan", entry_text(a), re.I):
            continue
        url = urljoin(index, href.strip().replace(" ", "%20"))
        if index == ANNUAL:
            # A legacy link may name HTTP or include a PDF page fragment. Only
            # the exact published HOT series is upgraded. Never fetch over HTTP.
            match = re.fullmatch(
                r"https?://hahana\.soest\.hawaii\.edu/hot/reports/(rep_y\d{1,3}\.pdf)(?:#page=[1-9]\d*)?",
                url,
            )
            if match:
                url = HOT + "reports/" + match[1]
        path = urlsplit(url).path
        if not permitted(url) or not (path.lower().endswith(".pdf") or url.endswith("/pdf/")):
            continue
        if program == "HOT" and not url.startswith(
            HOT + ("reports/" if annual else "proc_reports/")
        ):
            continue
        if program == "WHOTS" and urlsplit(url).netloc not in (
            "www.soest.hawaii.edu",
            "whots-annual-report.readthedocs.io",
        ):
            continue
        hint = label + " " + path.rsplit("/", 1)[-1].replace("_", " ")
        kind = "annual" if annual else category(hint)
        pattern = (
            r"(?:Data Report\s*#?\s*|rep[ _]y)(\d{1,3})\b"
            if annual
            else (
                r"\b(?:HOT[- ]*|h)(\d{3,4})\b"
                if program == "HOT"
                else r"\b(?:whots|wh)[- ]*(\d{1,3})\b"
            )
        )
        numbers = {int(n) for n in re.findall(pattern, hint, re.I)}
        if len(numbers) != 1 or not kind:
            continue
        n = numbers.pop()
        if n < (14 if program == "WHOTS" else 30 if annual else 309):
            continue
        results[url] = (program, n, kind)
    return results


def fallback(html, latest):
    """Only known HOT patterns, only ranges documented on the processing index."""
    text = " ".join(BeautifulSoup(html, "html.parser").stripped_strings)
    if not re.search(r"processing reports|CTD.+Salinity", text, re.I):
        return {}
    results = {}
    for year, a, b in re.findall(r"Y?(20\d\d)\s*\(\s*(\d{3,4})\s*[-–]\s*(\d{3,4})\s*\)", text):
        if int(year) < 2019 or not 0 <= int(b) - int(a) <= 25:
            continue
        for n in range(max(309, int(a)), min(latest, int(b)) + 1):
            for kind in ("ctd", "salt"):
                if re.search(CATEGORIES[kind][1], text, re.I):
                    url = HOT + f"proc_reports/{kind}/h{n}_{kind}_report.pdf"
                    results[url] = ("HOT", n, kind)
    return results


def issue(line):
    value = re.sub(
        r"^(?:issued|publication date|date|published|report date)\s*:?\s*", "", line, flags=re.I
    )
    for fmt, precision in [
        ("%B %d, %Y", 10),
        ("%d %B %Y", 10),
        ("%b %d, %Y", 10),
        ("%Y-%m-%d", 10),
        ("%B, %Y", 7),
        ("%B %Y", 7),
        ("%Y-%m", 7),
    ]:
        try:
            return datetime.strptime(value, fmt).date().isoformat()[:precision]
        except ValueError:
            continue
    return None


def section_heading(line):
    # Numbered headings sometimes appear directly after the author line.
    # Keep unknown continuation lines ambiguous rather than shortening the byline.
    return STOP.match(line) or re.match(
        r"^(?:\d+(?:\.\d+)*|I{1,3})[.)]?\s+(?:summary|introduction|abstract|overview|methods|data processing|acknowledg\w*|references)\b",
        line,
        re.I,
    )


def byline(rows, implicit):
    """Read only the byline directly following the title, never an arbitrary hit."""
    if not rows or section_heading(rows[0]):
        raise ValueError("no author byline")
    if not implicit and not AUTHOR.match(rows[0]):
        raise ValueError("unlabelled author role")
    rows = list(rows)
    rows[0] = AUTHOR.sub("", rows[0])
    body = []
    for line in rows[:8]:
        if not line:
            continue
        if (
            section_heading(line)
            or issue(line)
            or (
                body
                and re.match(
                    r"^(University of |SOEST|Department of |Hawaii Ocean Time)", line, re.I
                )
            )
        ):
            break
        if body and not re.search(r"(?:,|;|\band|&)$", body[-1]) and len(body[-1]) < 55:
            raise ValueError("unexpected line after author names")
        if any(c in line for c in "@:0123456789") or re.search(
            r"university|department|institution|laboratory|prepared|editor|participant|personnel|contribut|provider|acknowledg|references|honolulu",
            line,
            re.I,
        ):
            raise ValueError("uncertain byline boundary")
        body.append(line)
    if not body or re.search(r"(?:,|;|\band|&)$", body[-1]):
        raise ValueError("incomplete byline")
    names = [
        n.strip() for n in re.split(r"\s*(?:,\s*(?:and\s+)?|;|\s+and\s+|&)\s*", " ".join(body))
    ]
    if not names or not all(
        len(n) <= 100
        and 2 <= len(n.split()) <= 7
        and all(
            part[0].isupper() or part in {"de", "la", "dos", "da", "van", "von"}
            for part in n.split()
        )
        and all(c.isalpha() or c in " .’'-" for c in n)
        for n in names
    ):
        raise ValueError("ambiguous personal names")
    if len(set(names)) != len(names):
        raise ValueError("repeated author")
    return names


def cover(text, program, number, kind, today):
    """Require program, matching identifier, title, author block and issue date."""
    pages = [
        [
            " ".join(s.split())
            for s in page.splitlines()
            if s.strip() and not re.match(r"^\s*file location\s*:", s, re.I)
        ][:22]
        for page in text.split("\f")[:2]
    ]
    if not pages or re.search(r"\b(?:draft|preliminary)\b", " ".join(pages[0][:10]), re.I):
        raise ValueError("draft report")
    for rows in pages if kind == "annual" else pages[:1]:
        for i, title in enumerate(rows[:8]):
            if re.search(r"page\s+\d+\s+of|^#|^cruise:", title, re.I):
                continue
            if kind == "annual":
                if not re.search(rf"\bdata report\s*#?\s*{number}\b", title, re.I):
                    continue
                evidence = (
                    r"Hawai.i Ocean Time|Hawaii Ocean Time|\bHOT\b"
                    if program == "HOT"
                    else r"\bWHOTS\b|Woods Hole"
                )
                if not re.search(evidence, title, re.I):
                    continue
            elif (
                not re.search(rf"\b{program}[- ]*{number}\b", title, re.I)
                or category(title) != kind
            ):
                continue
            if not re.search(
                r"measurements|processing|report|analysis|calibration", title, re.I
            ):
                continue
            if (
                len(title) > 230
                or re.match(
                    r"^(?:re|see also|appendix|references|personnel|distribution)\b",
                    title,
                    re.I,
                )
                or re.search(r"\b(?:for|during|part of) (?:HOT|WHOTS)", title, re.I)
            ):
                raise ValueError("unclear report title")
            names = byline(rows[i + 1 :], kind not in ("annual", "cruise"))
            owners = [name for name in names if name in OWNER]
            if len(owners) != 1:
                if any("pacheco" in n.casefold() for n in names):
                    raise ValueError("uncertain author identity")
                return None
            if owners[0] in {"F. Pacheco", "F. C. Pacheco"} and not any(
                re.search(r"University of Hawai|Mānoa|SOEST|\bUH\b", s, re.I) for s in rows[:12]
            ):
                raise ValueError("initials need program affiliation")
            dates = set()
            for row in rows[:14]:
                if section_heading(row):
                    break
                if value := issue(row):
                    dates.add(value)
            if len(dates) != 1:
                raise ValueError("issue date missing or inconsistent")
            issued = dates.pop()
            if issued > today.isoformat()[: len(issued)] or issued[:4] < "2017":
                raise ValueError("unsupported issue date")
            if kind != "annual" and program == "HOT" and issued[:4] < "2019":
                raise ValueError("issue before coverage")
            if kind in ("annual", "cruise") and not re.search(
                r"\b(?:SOEST|University of Hawai)", " ".join(rows), re.I
            ):
                raise ValueError("confirm report institution")
            item = {
                "id": report_key(program, number, kind),
                "type": "Technical report"
                if kind in ("annual", "cruise")
                else "Processing report",
                "program": program,
                "projects": [program.lower()],
                "name": title,
                "authors": names,
                "releaseDate": issued,
                "publisher": "University of Hawaiʻi at Mānoa · SOEST"
                if kind in ("annual", "cruise")
                else ("Hawaii Ocean Time-series" if program == "HOT" else "WHOTS"),
                "verification": "Official report cover, explicitly attributed byline",
                "subject": CATEGORIES[kind][0],
            }
            if kind != "annual":
                item["cruise"] = f"{program}-{number}"
            if kind in ("ctd", "tsg", "adcp"):
                item["instrument"] = CATEGORIES[kind][0]
            if kind == "annual":
                item["series"] = (
                    "Annual data report" if program == "HOT" else "Mooring data report"
                )
            elif kind == "cruise":
                item["series"] = "Cruise report"
            return item
    raise ValueError("unrecognized title page")


def known_annual(text, old):
    """Confirm only an existing title page. Never assign new credit from unlabeled names."""
    if old.get("series") not in {"Annual data report", "Mooring data report"}:
        return False

    def words(value):
        return re.findall(r"\w+", value.casefold())

    expected = words(old["name"])
    names = words(" ".join(old["authors"]))
    for page in text.split("\f")[:2]:
        rows = [" ".join(line.split()) for line in page.splitlines() if line.strip()][:32]
        if re.search(r"\b(?:draft|preliminary)\b", " ".join(rows), re.I):
            return False
        for start in range(min(5, len(rows))):
            for stop in range(start + 1, min(start + 7, len(rows))):
                if words(" ".join(rows[start:stop])) != expected:
                    continue
                # In the HOT series the issue month separates the title from the
                # ordered author block. Contributors below that block are separate.
                dates = {issue(row) for row in rows if issue(row)}
                if dates != {old["releaseDate"]}:
                    continue
                body = []
                for row in rows[stop:]:
                    if re.match(
                        r"^(?:with contributions by\b|SOEST\b|University of Hawai)", row, re.I
                    ):
                        break
                    if issue(row) or re.fullmatch(r"by|authors?:?", row, re.I):
                        continue
                    if STOP.match(row):
                        return False
                    body.extend(words(row))
                else:
                    continue
                if [s for s in body if s != "and"] == names and re.search(
                    r"\bSOEST\b|University of Hawai", " ".join(rows[stop:]), re.I
                ):
                    return True
    return False


def collect(state):
    discovered = {}
    origins = {}
    for index, source in SOURCES.items():
        key = source.replace(" ", "-")
        metrics = state.metrics[source]
        try:
            html = state.client.html(index)
            found = links(index, html)
            if index == PROCESSING:
                try:
                    page = state.client.html(HOT + "participants.html")
                    latest = re.search(
                        r"HOT\s*1\s*[-–]\s*(\d{3,4})\s*Cruise Participants",
                        BeautifulSoup(page, "html.parser").get_text(" ", strip=True),
                        re.I,
                    )
                    if latest:
                        fallback_links = fallback(html, int(latest[1]))
                        known = set(found.values())
                        found.update(
                            {
                                url: info
                                for url, info in fallback_links.items()
                                if info not in known
                            }
                        )
                except (Unavailable, ValueError) as error:
                    state.problem("HOT-range", error)
            grouped = {}
            for link, info in found.items():
                grouped.setdefault(info, []).append(link)
            for info, urls in grouped.items():
                if len(urls) > 1:
                    metrics["conflicts"] += 1
                    state.flag("CONFLICT", report_key(*info), "multiple sources for one report")
                    for link in urls:
                        del found[link]
            if index == ANNUAL:
                # Report how far detection progressed without logging source HTML.
                doc = BeautifulSoup(html, "html.parser")
                metrics["series_labels"] = sum(
                    bool(re.search(r"data\s+report\s*#?\s*\d+", a.get_text(" "), re.I))
                    for a in doc.select("a[href]")
                )
            if not found or len(found) > 600:
                raise ValueError("missing or unexpected report index")
            # A removal is a review event, never a reason to remove a citation.
            ids = {report_key(*info) for info in found.values()}
            family = {
                ANNUAL: r"hot[0-9]+",
                MOORINGS: r"whots[0-9]+",
                LIBRARY: r"whots-[a-z]+-[0-9]+",
                PROCESSING: r"hot-(?:ctd|salt)-[0-9]+",
            }[index]
            for old in state.works:
                if (
                    re.fullmatch(family, old["id"])
                    and old["id"] not in ids
                    and old["id"] not in state.policy["exclude"]
                ):
                    metrics["conflicts"] += 1
                    state.flag(
                        "CONFLICT", old["id"], "verified report missing from index", index
                    )
            metrics["extracted"] = len(found)
            origins.update(dict.fromkeys(found, source))
            discovered.update(found)
        except (Unavailable, ValueError) as error:
            state.problem(key, error, index)
            metrics["unavailable" if isinstance(error, Unavailable) else "rejected"] += 1

    def priority(url):
        program, number, kind = discovered[url]
        return (kind not in ("annual", "cruise"), -number, program, kind, url)

    # Interleave collections so small weekly runs always include both programs.
    ordered = sorted(discovered, key=priority)
    by_source = {}
    for url in ordered:
        p, n, k = discovered[url]
        by_source.setdefault((p, k), []).append(url)
    docs = [
        urls[i]
        for i in range(max(map(len, by_source.values()), default=0))
        for urls in by_source.values()
        if i < len(urls)
    ]
    known = {r["id"]: r for r in state.works}
    _, sailed = records(registry=state.registry)
    for url in state.prioritize(docs, lambda x: x):
        program, n, kind = discovered[url]
        source = origins[url]
        metrics = state.metrics[source]
        key = report_key(program, n, kind)
        if key in state.policy["exclude"]:
            continue
        if key in state.policy["review"]:
            state.flag("CANDIDATE", key, "manual review required", url)
            continue
        old = known.get(key, {})
        result = state.document(
            url,
            key,
            lambda text, p=program, i=n, k=kind, previous=old: (
                True
                if k == "annual" and known_annual(text, previous)
                else cover(text, p, i, k, state.today)
            ),
            old.get("sha256"),
            source=source,
        )
        if not result:
            continue
        record, sha = result
        if record is True:
            metrics["matched"] += 1
            metrics["confirmed"] += 1
            continue
        if not record:
            metrics["other_byline"] += 1
            if old:
                metrics["conflicts"] += 1
                state.flag("CONFLICT", key, "owner missing from revised byline", url)
            continue
        metrics["matched"] += 1
        # An issue preceding a known collection interval needs a human correction.
        event = sailed.get(record.get("cruise"), {})
        issued = record["releaseDate"]
        earliest = event.get("end") or event.get("start_month", "")
        if earliest[: len(issued)] > issued:
            metrics["conflicts"] += 1
            state.flag("CONFLICT", key, "report issued before samples collected", url)
            continue
        outcome = state.offer(dict(record, url=url, sha256=sha), url)
        if not outcome:
            metrics[
                "conflicts"
                if state.findings and state.findings[-1]["status"] == "CONFLICT"
                else "rejected"
            ] += 1
        elif kind == "cruise":
            # Verifying a major cruise report does not verify instrument processing.
            metrics["cruise_" + outcome] += 1
        else:
            metrics[outcome] += 1
