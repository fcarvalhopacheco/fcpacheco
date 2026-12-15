"""Discover public works, then verify each DOI against its own registry deposit."""

import re
import unicodedata
from urllib.parse import unquote, urlencode

from catalog import OWNER, author_parts
from publication_review import byline, endpoint, fields
from sync_fetch import Unavailable, digest

KINDS = {
    "journal-article": "Journal article",
    "journalarticle": "Journal article",
    "dataset": "Dataset",
    "report": "Technical report",
    "proceedings-article": "Conference proceedings",
    "conferencepaper": "Conference proceedings",
    "conferenceproceeding": "Conference proceedings",
    "software": "Software",
    "conferenceposter": "Poster",
    "presentation": "Conference presentation",
}


def normalize_doi(value):
    doi = re.sub(
        r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", "", unquote(value).strip(), flags=re.I
    ).casefold()
    if not re.fullmatch(r"10\.\d{4,9}/[a-z0-9._/:;-]{1,200}", doi) or ".." in doi:
        raise ValueError("unsupported DOI")
    return doi


def work_id(doi):
    return "doi-" + digest(doi.encode())[:16]


def comparable(text):
    return "".join(c for c in unicodedata.normalize("NFC", text).casefold() if c.isalnum())


def orcid_works(payload, identifier, flag):
    """Use only self identifiers. A chapter can mention the parent book's DOI."""
    groups = payload.get("group")
    if not groups or not isinstance(groups, list) or len(groups) > 2000:
        raise ValueError("empty or malformed ORCID works list")
    if payload.get("path", f"/{identifier}/works") != f"/{identifier}/works":
        raise ValueError("wrong ORCID record")
    works = {}
    for group in groups:
        for entry in group.get("work-summary", []):
            put = str(entry.get("put-code", "unknown"))
            key = "ORCID-" + (put if put.isdecimal() else "work")
            name = ((entry.get("title") or {}).get("title") or {}).get("value", "")
            ids = (entry.get("external-ids") or {}).get("external-id", [])
            dois = set()
            for ext in ids:
                if (
                    ext.get("external-id-type", "").casefold() == "doi"
                    and ext.get("external-id-relationship") == "self"
                ):
                    try:
                        dois.add(normalize_doi(ext["external-id-value"]))
                    except (ValueError, TypeError, KeyError):
                        flag("CANDIDATE", key, "unsupported DOI form")
            if len(dois) != 1 or not isinstance(name, str) or not name.strip():
                flag("CANDIDATE", key, "missing title or no unique self DOI")
                continue
            works.setdefault(dois.pop(), set()).add(comparable(name))
    return works


def author_ids(author):
    values = [author.get("ORCID", "")]
    values.extend(
        o.get("nameIdentifier", "")
        for o in author.get("nameIdentifiers", [])
        if o.get("nameIdentifierScheme", "").lower() == "orcid"
    )
    return {re.sub(r"^https?://orcid\.org/", "", x).rstrip("/") for x in values if x}


def deposit(payload, doi, identifier, titles, today):
    item = fields(payload)
    if normalize_doi(item["doi"]) != doi:
        raise ValueError("registry identifier mismatch")
    if titles and titles != {comparable(item["name"])}:
        raise ValueError("ORCID and registry titles disagree")
    cross = "message" in payload
    data = payload["message"] if cross else payload["data"]["attributes"]
    authors = data["author" if cross else "creators"]
    places = [i for i, a in enumerate(authors) if identifier in author_ids(a)]
    ordered = [unicodedata.normalize("NFC", " ".join(a.split())) for a in item["authors"]]
    indexes = [i for i, a in enumerate(ordered) if a in OWNER]
    if len(indexes) != 1:
        raise ValueError("ambiguous registry byline")
    i = indexes[0]
    if author_ids(authors[i]) and author_ids(authors[i]) != {identifier}:
        raise ValueError("author identifier conflict")
    if places != [i] and (
        places
        or not titles
        or ordered[i] not in {"Fernando Carvalho Pacheco", "Fernando C. Pacheco"}
    ):
        raise ValueError("author identity requires corroboration")
    kind = data["type"] if cross else data["types"]["resourceTypeGeneral"]
    if kind.casefold() not in KINDS:
        raise ValueError("unsupported publication type")
    if not cross and data.get("state", "findable") != "findable":
        raise ValueError("unreleased deposit")
    date = item["releaseDate"]
    if (
        not re.fullmatch(r"\d{4}(?:-\d\d(?:-\d\d)?)?", date)
        or date > today.isoformat()[: len(date)]
    ):
        raise ValueError("check date precision or availability")
    publisher = (data.get("container-title") or [None])[0] if cross else None
    publisher = publisher or data.get("publisher")
    if isinstance(publisher, dict):
        publisher = publisher.get("name")
    if not publisher:
        raise ValueError("unknown publisher")
    key = work_id(doi)
    components = []
    for display, raw in zip(ordered, authors, strict=True):
        if raw.get("nameType") == "Organizational" or len(display.split()) < 2:
            raise ValueError("group byline requires review")
        parts = {
            field: raw.get(field) or raw.get(field + "Name")
            for field in ("given", "family", "suffix")
        }
        parts = {k: v for k, v in parts.items() if v}
        if " ".join(parts.values()) != display or "family" not in parts:
            parts = author_parts(display, key)
        components.append(parts)
    item.update(
        id=key,
        doi=doi,
        url="https://doi.org/" + doi,
        authors=ordered,
        authorParts=components,
        type=KINDS[kind.casefold()],
        publisher=publisher,
        registry="crossref" if cross else "datacite",
        verification="Public ORCID and matching DOI deposit"
        if titles
        else "Creator ORCID in public DOI deposit",
    )
    for field, target in [
        ("volume", "volume"),
        ("issue", "issue"),
        ("page", "pages"),
        ("article-number", "number"),
    ]:
        if cross and data.get(field):
            item[target] = str(data[field])
    return item


def filters(identifier):
    return {
        "crossref": "https://api.crossref.org/works?"
        + urlencode({"filter": "orcid:" + identifier, "rows": 50}),
        "datacite": "https://api.datacite.org/dois?"
        + urlencode(
            {
                "query": f'creators.nameIdentifiers.nameIdentifier:"https://orcid.org/{identifier}"',
                "page[size]": 50,
            }
        ),
    }


def collect(state):
    identifier = state.identifier
    sources = {}
    try:
        url = f"https://pub.orcid.org/v3.0/{identifier}/works"
        payload = state.client.json(url)
        sources = orcid_works(payload, identifier, state.flag)
        state.metrics["ORCID works"]["extracted"] = len(sources)
        if not sources or payload.get("path") != f"/{identifier}/works":
            state.metrics["ORCID works"]["mismatch"] += 1
    except (Unavailable, AttributeError, KeyError, ValueError, TypeError) as error:
        state.problem("ORCID", error, url)
        state.metrics["ORCID works"][
            "unavailable" if isinstance(error, Unavailable) else "rejected"
        ] += 1
    indexed = {}
    search_titles = {}
    for agency, url in filters(identifier).items():
        try:
            response = state.client.json(url)
            if agency == "crossref":
                records = response["message"]["items"]
                total = response["message"].get("total-results", len(records))
            else:
                records = [entry["attributes"] for entry in response["data"]]
                total = response.get("meta", {}).get("total", len(records))
            if not records or len(records) > 50:
                raise ValueError("empty or oversized search page")
            if total > len(records):
                state.flag("CANDIDATE", agency, "review additional result pages")
                state.metrics[agency]["deferred"] += total - len(records)
            state.metrics[agency]["extracted"] = len(records)
            for record in records:
                doi = normalize_doi(record["DOI" if agency == "crossref" else "doi"])
                authors = record.get("author" if agency == "crossref" else "creators", [])
                titles = record.get("title" if agency == "crossref" else "titles", [])
                title = titles[0] if titles else ""
                if isinstance(title, dict):
                    title = title.get("title", "")
                credited = [a for a in authors if identifier in author_ids(a)]
                if (
                    not isinstance(titles, list)
                    or not isinstance(title, str)
                    or not comparable(title)
                    or len(credited) != 1
                    or author_ids(credited[0]) != {identifier}
                    or byline(credited[0]) not in OWNER
                ):
                    state.metrics[agency]["mismatch"] += 1
                    state.flag(
                        "CANDIDATE",
                        work_id(doi),
                        "search lacks a unique creator identifier or title",
                    )
                    continue
                indexed[doi] = agency
                search_titles.setdefault((agency, doi), set()).add(comparable(title))
        except (Unavailable, AttributeError, KeyError, ValueError, TypeError) as error:
            state.problem(agency, error, url)
            state.metrics[agency][
                "unavailable" if isinstance(error, Unavailable) else "rejected"
            ] += 1
    known = {normalize_doi(r["doi"]): r for r in state.works if r.get("doi")}
    all_ids = set(sources) | set(indexed) | set(known)
    # Findings for known works never replace the curated title or byline.
    limit = 100 if state.history else 40
    ordered = sorted(all_ids, key=lambda d: (d in known, d))
    if len(ordered) > limit:
        # Revisit the tail on later runs even if many ambiguous works stay at the top.
        newest = ordered[: limit // 2]
        rest = ordered[len(newest) :]
        offset = (state.today.toordinal() // 7 * (limit - len(newest))) % len(rest)
        ordered = newest + rest[offset:] + rest[:offset]

    def origins(doi):
        if doi in sources:
            yield "ORCID works"
        for agency in ("crossref", "datacite"):
            if (agency, doi) in search_titles:
                yield agency

    for doi in all_ids - set(ordered[:limit]):
        for source in origins(doi):
            state.metrics[source]["deferred"] += 1
    for doi in ordered[:limit]:
        key = known[doi]["id"] if doi in known else work_id(doi)
        if any(key in state.policy[k] or doi in state.policy[k] for k in ("freeze", "exclude")):
            continue
        if key in state.policy["review"] or doi in state.policy["review"]:
            state.flag("CANDIDATE", key, "manual review required")
            continue
        lookup = dict(known.get(doi, {}), doi=doi)
        if doi in indexed:
            lookup["registry"] = indexed[doi]
        url = endpoint(lookup)
        try:
            try:
                payload = state.client.json(url)
            except Unavailable as error:
                if str(error) != "HTTP 404":
                    raise
                url = endpoint(
                    {
                        "doi": doi,
                        "registry": "datacite" if "crossref.org/" in url else "crossref",
                    }
                )
                payload = state.client.json(url)
            candidate = deposit(payload, doi, identifier, sources.get(doi), state.today)
            if ("message" in payload) != ("api.crossref.org/" in url):
                raise ValueError("unexpected deposit registry")
            for source in origins(doi):
                state.metrics[source]["parsed"] += 1
            agency = candidate["registry"]
            if (agency, doi) in search_titles and search_titles[agency, doi] != {
                comparable(candidate["name"])
            }:
                raise ValueError("search and deposit titles disagree")
            outcome = state.offer(candidate, url)
            for source in origins(doi):
                counts = state.metrics[source]
                if source != "ORCID works" and (
                    source != agency
                    or not any(
                        identifier in author_ids(a)
                        for a in (
                            payload["message"]["author"]
                            if agency == "crossref"
                            else payload["data"]["attributes"]["creators"]
                        )
                    )
                ):
                    counts["mismatch"] += 1
                    continue
                counts["matched"] += 1
                counts[outcome or "conflicts"] += 1
                for field in state.registry_conflicts.get(doi, ()):
                    counts["different_" + field] += 1
        except (
            Unavailable,
            AttributeError,
            KeyError,
            ValueError,
            TypeError,
            IndexError,
        ) as error:
            state.problem(key, error, url)
            for source in origins(doi):
                state.metrics[source][
                    "unavailable" if isinstance(error, Unavailable) else "rejected"
                ] += 1
    if len(all_ids) > limit:
        state.flag("CANDIDATE", "registry", "registry lookup limit reached")
