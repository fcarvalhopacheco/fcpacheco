"""Validated, ordered publication metadata for Quarto, BibTeX, JSON and Typst."""

import calendar
import json
import re
from datetime import date
from html import escape
from pathlib import Path

import yaml

import expeditions

ROOT = Path(__file__).resolve().parents[1]
RECORDS = ROOT / "records"
OUT = ROOT / "downloads"
INC = ROOT / "_build" / "includes"
# Switch to True to include cruise-specific processing reports in public lists.
SHOW_PROCESSING_REPORTS = False
KINDS = {
    "Journal article": "article",
    "Technical report": "techreport",
    "Processing report": "techreport",
    "Undergraduate thesis": "misc",
    "Dataset": "misc",
    "Conference presentation": "misc",
    "Conference abstract": "misc",
    "Poster": "misc",
    "Conference proceedings": "inproceedings",
    "Software": "misc",
    "Educational resource": "misc",
    "Other": "misc",
}
OWNER = {
    "Fernando Carvalho Pacheco",
    "Fernando C. Pacheco",
    "Fernando Pacheco",
    "F. Pacheco",
    "F. C. Pacheco",
}
TRANSLATE = {
    "Journal article": "article-journal",
    "Technical report": "report",
    "Processing report": "report",
    "Undergraduate thesis": "thesis",
    "Dataset": "dataset",
    "Conference presentation": "speech",
    "Conference abstract": "paper-conference",
    "Poster": "speech",
    "Conference proceedings": "paper-conference",
    "Software": "software",
    "Educational resource": "document",
    "Other": "document",
}


def human(value):
    """Show the precision supplied by the source, including cruise date ranges."""
    if not value:
        return "Present"
    if not re.fullmatch(r"\d{4}(-\d\d(-\d\d(–\d\d)?)?)?", value):
        return value
    single, _, last = value.partition("–")
    parts = [int(x) for x in single.split("-")]
    if len(parts) == 1:
        return value
    month = calendar.month_name[parts[1]]
    if len(parts) == 2:
        return f"{month} {parts[0]}"
    date(*parts)
    day = str(parts[2])
    if last:
        date(parts[0], parts[1], int(last))
        day += f"–{int(last)}"
    return f"{month} {day}, {parts[0]}"


def dump(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")


def read_records(pubs=None, registry=None):
    from metadata import frontmatter

    if pubs is None:
        pubs = yaml.safe_load((RECORDS / "publications.yml").read_text(encoding="utf-8"))
    career = yaml.safe_load((RECORDS / "career.yml").read_text())
    expeditions.enrich(career, expeditions.records(registry=registry)[1])
    for section in (
        "work",
        "education",
        "cruises",
        "projects",
        "training",
        "activities",
        "presentations",
    ):
        rows = career[section]
        ids = [r["id"] for r in rows]
        if len(set(ids)) != len(rows) or not all(re.fullmatch(r"[a-z0-9-]+", k) for k in ids):
            raise ValueError(f"Invalid or repeated record ID in {section}")
        if any("url" in r and not r["url"].startswith("https://") for r in rows):
            raise ValueError(f"Expected a public HTTPS source in {section}")
    for project in career["projects"]:
        path = ROOT / "projects" / project["id"] / "index.qmd"
        info = frontmatter(path)
        if info.get("draft") or info.get("status") != "reviewed":
            raise ValueError(f"Project is not public in the CV: {project['id']}")
        project.update(
            name=info.get("cv-title", info["title"]),
            shortName=info["title"],
            description=info.get("cv-description", info["description"]),
            url=info["project-url"],
        )
    projects = {
        path.parent.name
        for path in (ROOT / "projects").glob("*/index.qmd")
        if (data := frontmatter(path)).get("status") == "reviewed" and not data.get("draft")
    }
    cruises = {c["id"] for c in career["cruises"]}
    if set(career["selection"]["cruises"]) - cruises:
        raise ValueError("Unknown cruise in the résumé selection")
    keys, dois = set(), set()
    for r in pubs:
        key = r["id"]
        if key in keys or not re.fullmatch(r"[a-z0-9][a-z0-9-]+", key):
            raise ValueError(f"Bad or duplicate publication ID {key}")
        keys.add(key)
        related = r.get("projects", [])
        if (
            not isinstance(related, list)
            or set(related) - projects
            or len(set(related)) != len(related)
        ):
            raise ValueError(f"Check project links for {key}")
        cruise = r.get("cruise")
        if cruise and (
            not re.fullmatch(r"[A-Z]+-[1-9][0-9]*", cruise)
            or cruise.split("-")[0] != r.get("program")
        ):
            raise ValueError(f"Check program and cruise for {key}")
        if r.get("type") == "Processing report" and not cruise:
            raise ValueError(f"Missing cruise for {key}")
        for field in ("program", "subject", "series", "instrument"):
            if field in r and not re.fullmatch(r"[A-Za-z0-9]+(?:[- ][A-Za-z0-9]+)*", r[field]):
                raise ValueError(f"Invalid {field} for {key}")
        if r["type"] not in KINDS or not all(
            r.get(k)
            for k in (
                "name",
                "publisher",
                "releaseDate",
                "url",
                "verification",
                "authors",
            )
        ):
            raise ValueError(f"Missing required fields for {key}")
        if not r["url"].startswith("https://") or not all(
            isinstance(x, str) and x.strip() for x in r["authors"]
        ):
            raise ValueError(f"Missing source or author name in {key}")
        if (
            "authorParts" in r
            and [
                " ".join(a[k] for k in ("given", "family", "suffix") if k in a)
                for a in r["authorParts"]
            ]
            != r["authors"]
        ):
            raise ValueError(f"Byline components disagree for {key}")
        if sum(a in OWNER for a in r["authors"]) != 1:
            raise ValueError(f"Check the contributor byline of {key}")
        if not re.fullmatch(r"\d{4}(-\d{2}(-\d{2})?)?", r["releaseDate"]):
            raise ValueError(f"Invalid date in {key}")
        year, month, day = (r["releaseDate"] + "-01-01").split("-")[:3]
        date(int(year), int(month), int(day))
        if doi := r.get("doi"):
            if not re.fullmatch(r"10\.\d{4,9}/\S+", doi) or doi.lower() in dois:
                raise ValueError(f"Bad or duplicate DOI {doi}")
            dois.add(doi.lower())
    for row in career["work"]:
        if set(row.get("relatedProjects", [])) - projects:
            raise ValueError(f"Unknown project for {row['id']}")
        for ref in row.get("relatedPublications", []):
            if ref not in keys:
                raise ValueError(f"Missing related output {ref}")
    for selection in ("homepage", "resume"):
        if set(career["selection"][selection]) - keys:
            raise ValueError(f"Unknown selected output in {selection}")
    return career, sorted(pubs, key=lambda p: p["releaseDate"], reverse=True)


def visible(record):
    return SHOW_PROCESSING_REPORTS or record["type"] != "Processing report"


def public_records():
    career, works = read_records()
    return career, [r for r in works if visible(r)]


def primary(r):
    return "https://doi.org/" + r["doi"] if r.get("doi") else r["url"]


def landing(r):
    """Dataset providers host download instructions. Keep DOIs in citations."""
    return r["url"] if r["type"] == "Dataset" else primary(r)


def venue(r):
    word = r["publisher"]
    if "volume" in r:
        word += ", " + str(r["volume"])
        if "issue" in r:
            word += "(" + str(r["issue"]) + ")"
    if "number" in r:
        word += " · " + str(r["number"])
    if "pages" in r:
        pages = str(r["pages"])
        if r["type"] == "Technical report":
            word += f", {pages} pp."
        elif r["type"] == "Conference proceedings":
            label = "pp." if re.search(r"[,–—-]", pages) else "p."
            word += f", {label} {pages}"
        else:
            word += f", {pages}"
    if "version" in r:
        word += " · Version " + str(r["version"])
    return word


def byline(r):
    return ", ".join(f"**{a}**" if a in OWNER else a for a in r["authors"]).replace(
        "'", "&#39;"
    )


def author_parts(name, record_id):
    if name == "James Harris III":
        return {"given": "James", "family": "Harris", "suffix": "III"}
    if name == "John A. Breier Jr.":
        return {"family": "Breier", "given": "John A.", "suffix": "Jr."}
    compound = [
        "Ferreira de Pinho",
        "Pedrosa Pamies",
        "Pedrosa Pàmies",
        "Blanco Bercial",
        "Somavilla Cabrillo",
        "Benoit Cattin",
        "dos Santos",
        "de Oliveira",
    ]
    if record_id.startswith(("hot-salt-", "whots-salt-")) or record_id in {
        "ufsc-beaches",
        "whots-cruise-18",
        "whots-cruise-19",
        "mets-primer",
        "whots16",
        "whots17",
        "whots18",
        "whots19",
        "osm-three-decades",
    }:
        compound.append("Carvalho Pacheco")
    for last in compound:
        if name.endswith(" " + last):
            return {"given": name[: -len(last) - 1], "family": last}
    given, surname = name.rsplit(" ", 1)
    return {"given": given, "family": surname}


def csl(r):
    item = {
        "id": r["id"],
        "type": TRANSLATE[r["type"]],
        "title": r["name"],
        "author": r.get("authorParts") or [author_parts(a, r["id"]) for a in r["authors"]],
        "issued": {"date-parts": [list(map(int, r["releaseDate"].split("-")))]},
        "URL": r["url"],
        "genre": r["type"],
    }
    key = {
        "Journal article": "container-title",
        "Conference proceedings": "container-title",
        "Conference abstract": "event-title",
        "Poster": "event-title",
        "Conference presentation": "event-title",
    }.get(r["type"], "publisher")
    item[key] = r["publisher"]
    for field in ("volume", "issue", "number", "version", "doi", "pages"):
        if field in r:
            mapped = {
                "doi": "DOI",
                "pages": "number-of-pages" if r["type"] == "Technical report" else "page",
            }.get(field, field)
            item[mapped] = r[field]
    return item


def bibtex(r):
    kind = KINDS[r["type"]]
    names = []
    for a in csl(r)["author"]:
        names.append(", ".join(a[k] for k in ("family", "suffix", "given") if k in a))
    fields = {
        "title": "{" + r["name"] + "}",
        "author": " and ".join(names),
        "year": r["releaseDate"][:4],
        "date": r["releaseDate"],
    }
    venue_key = {
        "techreport": "institution",
        "article": "journal",
        "inproceedings": "booktitle",
    }.get(kind, "publisher")
    fields[venue_key] = r["publisher"]
    if kind == "misc":
        fields["howpublished"] = r["type"]
    for key in ("volume", "issue", "number", "pages", "version", "doi"):
        if key in r:
            bibkey = {
                "issue": "number",
                "number": "eid" if kind == "article" else "number",
                "pages": "pagetotal" if kind == "techreport" else "pages",
            }.get(key, key)
            fields[bibkey] = str(r[key]).replace("–", "--")
    fields["url"] = r["url"]
    lines = []
    for k, value in fields.items():
        if k != "url":
            value = re.sub(r"([&%#_])", r"\\\1", value)
        lines.append(f"  {k} = {{{value}}}")
    return f"@{kind}{{{r['id']},\n" + ",\n".join(lines) + "\n}\n"


def publication_md(r):
    key, kind, year = r["id"], r["type"], r["releaseDate"][:4]
    tags = {k: r[k] for k in ("program", "cruise", "instrument", "subject", "series") if k in r}
    facets = " ".join(f'data-{k}="{escape(v)}"' for k, v in tags.items())
    date_line = " · ".join(
        filter(None, (r.get("series", kind), r.get("program"), human(r["releaseDate"])))
    )
    license_line = f"[{r['license']}]{{.pub-status}}\n" if r.get("license") else ""
    extra = f"[DOI {r['doi']}]({primary(r)}) · " if "doi" in r else ""
    # Keep the action text first in the accessible name. Title and date
    # distinguish links even in a screen reader's list of every link.
    context = f"title-{key} meta-{key}"
    actions = (
        extra + f'[Source]({r["url"]}){{#src-{key} aria-labelledby="src-{key} {context}"}} · '
        f'[BibTeX](../downloads/citations/{key}.bib){{#bib-{key} download="{key}.bib" '
        f'aria-labelledby="bib-{key} {context}"}}'
    )
    return f""":::: {{.publication data-kind="{kind}" data-year="{year}" {facets}}}
[{date_line}]{{#meta-{key} .pub-meta}}

### [{r["name"]}]({landing(r)}){{#title-{key}}} {{#{key} .pub-title .unlisted}}

[{byline(r)}]{{.pub-authors}}

[{venue(r)}]{{.pub-venue}}

::: {{.pub-actions}}
{actions}
:::

{license_line}::::"""


def schema_id(record):
    # Multiple technical notes share one institutional index.
    from metadata import BASE

    return (
        BASE + "publications/#" + record["id"]
        if record["type"] == "Processing report"
        else primary(record)
    )


def publication_schema(pubs):
    types = {
        "Journal article": "ScholarlyArticle",
        "Dataset": "Dataset",
        "Technical report": "Report",
        "Processing report": "Report",
    }
    graph = []
    for record in pubs:
        if record["type"] not in types:
            continue
        work = {
            "@type": types[record["type"]],
            "@id": schema_id(record),
            "url": landing(record),
            "name": record["name"],
            "datePublished": record["releaseDate"],
            "author": [{"@type": "Person", "name": author} for author in record["authors"]],
        }
        if "doi" in record:
            work["identifier"] = record["doi"]
        graph.append(work)
    payload = json.dumps(
        {"@context": "https://schema.org", "@graph": graph}, ensure_ascii=False
    )
    return (
        '```{=html}\n<script type="application/ld+json">'
        + payload.replace("<", r"\u003c")
        + "</script>\n```\n"
    )


def publication_groups(pubs):
    """Order the reading list without altering the catalog or the CV selections."""
    groups = (
        ("papers", "Scientific articles", ("Journal article",)),
        ("data", "Datasets and data products", ("Dataset",)),
        ("reports", "Annual and mooring data reports", ("Annual",)),
        (
            "meetings",
            "Conference contributions",
            (
                "Conference proceedings",
                "Conference abstract",
                "Conference presentation",
                "Poster",
            ),
        ),
        (
            "other",
            "Other scientific contributions",
            ("Technical report", "Educational resource", "Software", "Other"),
        ),
        ("thesis", "Thesis", ("Undergraduate thesis",)),
        ("processing", "Processing reports", ("Processing report",)),
    )

    def group_kind(r):
        if r["type"] == "Technical report" and r.get("series") in {
            "Annual data report",
            "Mooring data report",
        }:
            return "Annual"
        return r["type"]

    links = []
    sections = []
    included = []
    for slug, label, kinds in groups:
        rows = [r for r in pubs if group_kind(r) in kinds]
        if not rows:
            continue
        key = "outputs-" + slug
        links.append(f"[{label} [({len(rows)})]{{.pub-count}}](#{key})")
        sections.append(f'::::: {{.pub-group role="group" aria-labelledby="{key}"}}')
        sections.append(f'<h2 id="{key}" class="pub-group-title">{label}</h2>')
        sections.extend(publication_md(r) for r in rows)
        sections.append(":::::")
        included.extend(r["id"] for r in rows)
    if sorted(included) != sorted(r["id"] for r in pubs):
        raise ValueError("A publication needs a unique output group")
    jump = (
        '::: {.pub-index role="navigation" aria-label="Jump to output type"}\n'
        + " ".join(links)
        + "\n:::"
    )
    return "\n\n".join([jump, *sections])


def bibliography(folder, pubs):
    folder.mkdir(exist_ok=True, parents=True)
    dump(folder / "publications.json", pubs)
    dump(folder / "publications.csl.json", [csl(r) for r in pubs])
    (folder / "publications.bib").write_text(
        "\n".join(bibtex(r) for r in pubs), encoding="utf-8"
    )


def legacy_links(works):
    """Keep published fragments usable without indexing another list of titles."""
    hidden = [r for r in works if not visible(r)]
    if not hidden:
        return ""
    anchors = [
        f'<a class="report-source" id="{r["id"]}" href="{escape(r.get("evidence") or r["url"])}" '
        f'aria-label="Open the {escape(r["cruise"])} report source"></a>'
        for r in hidden
    ]
    return "\n\n" + "\n".join(
        [
            "```{=html}",
            '<div id="outputs-processing" class="report-links" data-search-exclude="true">',
            *anchors,
            '<a href="../sources.html#fieldwork-and-operational-reports">Processing report sources</a>',
            "</div>",
            "```",
        ]
    )


def export(career, works):
    pubs = [r for r in works if visible(r)]
    INC.mkdir(exist_ok=True, parents=True)
    bibdir = OUT / "citations"
    bibdir.mkdir(exist_ok=True, parents=True)
    bibliography(OUT, pubs)
    for r in pubs:
        (bibdir / (r["id"] + ".bib")).write_text(bibtex(r), encoding="utf-8")
    (INC / "_publications.md").write_text(
        publication_schema(pubs) + "\n" + publication_groups(pubs) + legacy_links(works) + "\n",
        encoding="utf-8",
    )
    selected = []
    lookup = {r["id"]: r for r in pubs}
    for key in career["selection"]["homepage"]:
        if key not in lookup:
            continue
        r = lookup[key]
        selected.append(
            f"### [{r['name']}](publications/index.qmd#{key}) {{.unlisted}}\n\n"
            f"[{r['type']} · {r['releaseDate'][:4]}]{{.small-note}}"
        )
    (INC / "_selected.md").write_text("\n\n".join(selected) + "\n")


if __name__ == "__main__":
    destination = ROOT / ".local" / "bibliography"
    _, works = read_records()
    bibliography(destination, works)
    print(f"Exported {len(works)} records to {destination}")
