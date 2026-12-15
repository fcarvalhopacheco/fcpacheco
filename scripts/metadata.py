"""Index the public front matter. Quarto still renders all pages and listings."""

import csv
import json
import re
from collections import defaultdict
from datetime import date
from itertools import groupby

import yaml

import expeditions
from catalog import INC, OUT, ROOT, dump, read_records

ARTICLES = {"tutorial", "post", "reflection", "scribe", "guide"}
EXECUTION = {
    "browser",
    "browser-limited",
    "offline-demo",
    "local",
    "external-compute",
    "authenticated-api",
}
CONFIG = yaml.safe_load((ROOT / "_quarto.yml").read_text())
BASE = CONFIG["website"]["site-url"]


def documents():
    files = []
    for entry in CONFIG["project"]["render"]:
        path = ROOT / entry.strip("/")
        if path.is_symlink() or not path.exists():
            raise ValueError(f"Missing render target {entry}")
        for item in sorted(path.rglob("*")) if path.is_dir() else [path]:
            if item.is_symlink():
                raise ValueError(f"Linked files are outside the public review scope: {item}")
            if any(s.startswith((".", "_")) for s in item.relative_to(ROOT).parts):
                continue
            if item.suffix.lower() in {".md", ".rmd", ".ipynb", ".markdown"}:
                raise ValueError(f"Unexpected document in a public render root: {item}")
            if item.suffix == ".qmd":
                files.append(item)
    return files


def frontmatter(path):
    raw = path.read_text(encoding="utf-8")
    match = re.match(r"\A---\n(.+?)\n---(?:\n|$)", raw, re.DOTALL)
    if not match:
        raise ValueError(f"Missing YAML front matter in {path}")
    return yaml.safe_load(match[1])


def load_content():
    tags = yaml.safe_load((ROOT / "records/tags.yml").read_text())
    names = list(tags.values())
    assert len({t.casefold() for t in names}) == len(names)
    assert all(re.fullmatch(r"[a-z0-9]+(-[a-z0-9]+)*", slug) for slug in tags)
    topics = {x.parent.name for x in (ROOT / "topics").glob("*/index.qmd")}
    articles = []
    used = set()
    for path in documents():
        meta = frontmatter(path)
        if meta.get("draft"):
            continue
        if meta.get("status") != "reviewed":
            raise ValueError(f"Exclude unreviewed content from the render targets: {path}")
        if not (meta.get("title") or meta.get("pagetitle")) or not meta.get("description"):
            raise ValueError(f"Title and description required for {path}")
        if not meta.get("kind"):
            continue
        key = meta["content-id"]
        if key in used or not re.fullmatch(r"[a-z0-9-]+", key):
            raise ValueError(f"Duplicate or unstable content ID {key}")
        used.add(key)
        if meta["kind"] == "course":
            continue
        if meta["kind"] not in ARTICLES | {"project"}:
            raise ValueError(f"Unknown kind on {key}")
        for field in (
            "title",
            "description",
            "author",
            "categories",
            "topics",
            "rights",
        ):
            if not meta.get(field):
                raise ValueError(f"{key} is missing {field}")
        labels = meta["categories"]
        if set(labels) - set(names) or len(labels) != len(set(labels)):
            raise ValueError(f"Unknown or repeated tag on {key}")
        if set(meta["topics"]) - topics:
            raise ValueError(f"Missing topic page for {key}")
        if meta["kind"] == "tutorial" and (
            meta.get("execution") not in EXECUTION
            or meta.get("optional-execution", "local") not in EXECUTION
        ):
            raise ValueError(f"Describe how to run {key}")
        if meta["kind"] in ARTICLES:
            rel = path.relative_to(ROOT).as_posix()
            destination = rel.removesuffix("index.qmd")
            if destination.endswith(".qmd"):
                destination = destination[:-4] + ".html"
            when = str(meta.get("session") or meta["date"])[:10]
            articles.append(dict(meta, location=rel, url=BASE + destination, sortDate=when))
    return tags, sorted(articles, key=lambda a: a["sortDate"], reverse=True)


def indexes(tags, posts):
    def link(item):
        return f"[{item['title']}](../{item['location']})"

    groups = defaultdict(list)
    years = defaultdict(list)
    for item in posts:
        for label in item["categories"]:
            groups[label].append(item)
        years[item["sortDate"][:4]].append(item)
    slug = {value: key for key, value in tags.items()}
    ordered = sorted(groups, key=lambda name: (-len(groups[name]), name.casefold()))
    summaries = [f"[{name} ({len(groups[name])})](#{slug[name]})" for name in ordered]
    lines = ["::: {.tag-index #counts}", "\n".join(summaries), ":::"]
    for name in ordered:
        lines += [f"\n## {name} {{#{slug[name]}}}\n"]
        lines += [f"- {link(r)}" for r in groups[name]]
        lines += ["\n[Back to counts](#counts){.small-note}"]
    (INC / "_tags.md").write_text("\n".join(lines) + "\n")
    archive = []
    for year, entries in sorted(years.items(), reverse=True):
        archive.append(f"\n## {year} {{#year-{year}}}\n")
        for key, group in groupby(entries, lambda row: row["sortDate"][:7]):
            rows = list(group)
            month = date.fromisoformat(key + "-01")
            archive += [f"<details open><summary>{month:%B} ({len(rows)})</summary>\n"]
            for item in rows:
                d = date.fromisoformat(item["sortDate"])
                archive.append(
                    f"- [{d:%b} {d.day}]{{.cv-date}} · {link(item)} · {item['kind'].capitalize()}"
                )
            archive += ["\n</details>\n"]
    (INC / "_archive.md").write_text("\n".join(archive) + "\n")
    keys = (
        "content-id",
        "kind",
        "title",
        "description",
        "url",
        "date",
        "date-modified",
        "author",
        "categories",
        "course",
        "topics",
        "session",
        "rights",
        "status",
        "execution",
        "optional-execution",
        "project-id",
        "speaker",
        "original-date",
    )
    dump(OUT / "articles.json", [{k: p[k] for k in keys if k in p} for p in posts])


def schema(career, posts):
    profile = career["basics"]
    identifier = next(p["url"] for p in profile["profiles"] if p["network"] == "ORCID")
    author = {
        "@type": "Person",
        "@id": identifier,
        "name": profile["name"],
        "alternateName": profile["displayName"],
        "jobTitle": profile["label"],
        "sameAs": [p["url"] for p in profile["profiles"]],
        "url": BASE,
    }
    graph = [
        author,
        {
            "@type": "WebSite",
            "name": profile["displayName"],
            "url": BASE,
            "author": {"@id": identifier},
            "inLanguage": "en",
        },
    ]
    for post in posts:
        if post["kind"] == "tutorial":
            graph.append(
                {
                    "@type": "LearningResource",
                    "name": post["title"],
                    "description": post["description"],
                    "url": post["url"],
                    "learningResourceType": "tutorial",
                    "inLanguage": "en",
                    "keywords": post["categories"],
                    "author": {"@id": identifier},
                    "dateModified": post["date-modified"],
                }
            )
    linked = {"@context": "https://schema.org", "@graph": graph}
    content = json.dumps(linked, ensure_ascii=False, indent=2).replace("<", r"\u003c")
    (INC / "_schema.md").write_text(
        '```{=html}\n<script type="application/ld+json">\n' + content + "\n</script>\n```\n"
    )


def station_table():
    table = [
        "| Station | Latitude °N | Longitude °W | Depth (m) |",
        "|:--|--:|--:|--:|",
    ]
    with (ROOT / "data/stations.csv").open() as handle:
        for r in csv.DictReader(handle):
            table.append(
                f"| {r['name']} | {float(r['latitude']):.4f} | "
                f"{-float(r['longitude']):.4f} | {int(r['depth_m']):,} |"
            )
    table += [
        "",
        ": Nominal station coordinates and bottom depths from HOT. {#tbl-stations}",
    ]
    (INC / "_stations.md").write_text("\n".join(table) + "\n")


def projects(posts, publications):
    """Build links from stable IDs. A typo fails the build before publication."""
    items = {}
    for path in sorted((ROOT / "projects").glob("*/index.qmd")):
        meta = frontmatter(path)
        if meta.get("draft"):
            continue
        slug = path.parent.name
        if meta.get("kind") != "project" or meta.get("project-id") != slug:
            raise ValueError(f"Use the project directory name as its ID in {path}")
        if not meta.get("project-role") or not isinstance(meta.get("order"), int):
            raise ValueError(f"Give the project a role and display order in {path}")
        if meta.get("image") and not meta.get("image-alt"):
            raise ValueError(f"Describe the project illustration in {path}")
        items[slug] = meta

    links = {
        "projects": {
            key: (row["title"], f"../../projects/{key}/index.qmd") for key, row in items.items()
        },
        "publications": {
            r["id"]: (r["name"], f"../../publications/index.qmd#{r['id']}")
            for r in publications
        },
        "tutorials": {
            r["content-id"]: (r["title"], "../../" + r["location"])
            for r in posts
            if r["kind"] == "tutorial"
        },
        "articles": {
            r["content-id"]: (r["title"], "../../" + r["location"])
            for r in posts
            if r["kind"] != "tutorial"
        },
    }
    featured = []
    for key, item in sorted(items.items(), key=lambda x: x[1]["order"]):
        sections = ["## Explore further", "", f"**My role** · {item['project-role']}.", ""]
        if item.get("methods"):
            if not isinstance(item["methods"], list):
                raise ValueError(f"Give methods as a list in {key}")
            sections += ["**Methods and tools** · " + ", ".join(item["methods"]), ""]
        for field, index in links.items():
            keys = item.get("related-" + field, [])
            if field == "publications":
                if keys:
                    raise ValueError("Link projects from records/publications.yml")
                keys = [p["id"] for p in publications if key in p.get("projects", [])]
            if (
                not isinstance(keys, list)
                or len(keys) != len(set(keys))
                or set(keys) - index.keys()
            ):
                raise ValueError(f"Check related-{field} for {key}")
            for ref in keys:
                if ref == key and field == "projects":
                    raise ValueError(f"Self-reference in related-projects for {key}")
                name, href = index[ref]
                sections.append(f"- [{name}]({href})")
        url = item.get("project-url")
        if url:
            if not url.startswith("https://"):
                raise ValueError(f"Expected an HTTPS project URL for {key}")
            sections.append(f"- [Visit {item['title']}]({url})")
        (INC / f"_related-{key}.md").write_text("\n".join(sections) + "\n", encoding="utf-8")
        if len(featured) < 2:
            featured.append(
                f"### [{item['title']}](projects/{key}/index.qmd) {{.unlisted}}\n\n"
                f"{item['description']}"
            )
            if key == "hot-forecast":
                featured[-1] += (
                    "\n\n![Significant wave height at Station ALOHA in a historical NOAA forecast.]"
                    "(downloads/aloha-waves.svg){.field-preview loading=lazy "
                    'fig-alt="Wave height falls from 3.97 m to 2.29 m, then rises to 2.41 m."}'
                )
    (INC / "_projects.md").write_text("\n\n".join(featured) + "\n", encoding="utf-8")


def sailings():
    """A contact sheet of annual counts, with text values available without CSS."""
    _, trips = expeditions.records()
    hot = {key: trip for key, trip in trips.items() if trip["program"] == "HOT"}
    totals = expeditions.annual(hot)
    through = max(int(row["cruise"]) for row in hot.values())
    label = f"My cruises through HOT-{through} · {len(hot)} in all"
    bars = [
        f'<li><span>{year}</span><b style="--trips:{totals[year]}">{totals[year]}</b></li>'
        for year in range(min(totals), max(totals) + 1)
    ]
    (INC / "_sailings.md").write_text(
        "::: {.sailings}\n"
        + f"[{label}](projects/hot/index.qmd#cruises)\n\n"
        + "```{=html}\n"
        + f'<ol aria-label="{label}">\n'
        + "\n".join(bars)
        + "\n</ol>\n```\n:::\n",
        encoding="utf-8",
    )


def build():
    tags, posts = load_content()
    career, publications = read_records()
    INC.mkdir(exist_ok=True, parents=True)
    indexes(tags, posts)
    schema(career, posts)
    station_table()
    projects(posts, publications)
    sailings()
    print(f"Indexed {len(posts)} reviewed articles from Quarto front matter.")


if __name__ == "__main__":
    build()
