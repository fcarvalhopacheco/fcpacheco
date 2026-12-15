"""Prepare reviewed data views, then typeset both CV documents with Typst."""

import os
import shutil
import subprocess
import sys
from pathlib import Path
from tempfile import TemporaryDirectory

import catalog
from catalog import INC, OUT, ROOT, byline, dump, human, primary, read_records, venue
from metadata import BASE

ACADEMIC = "fernando-pacheco-cv"
RESUME = "fernando-pacheco-resume"


def dates(row):
    if row["id"] == "gcert":
        return row["dateNote"]
    start = row["startDate"]
    end = row.get("endDate")
    if end == start:
        return human(start)
    return human(start) + " – " + human(end)


def profile(career):
    links = []
    for network in career["basics"]["profiles"]:
        prefix = (
            '<i class="bi bi-github" aria-hidden="true"></i> '
            if network["network"] == "GitHub"
            else ""
        )
        links.append(f"[{prefix}{network['network']}]({network['url']})")
    for view in ("_profiles.md", "_home-profiles.md"):
        if view == "_home-profiles.md":
            links.append("[Contact](about.qmd#contact)")
        (INC / view).write_text("::: {.profile-links}\n" + "\n".join(links) + "\n:::\n")


def details(label, body):
    return f"<details>\n<summary>{label}</summary>\n\n{body}\n\n</details>"


def cv_views(career, pubs):
    profile(career)
    pubs = [r for r in pubs if catalog.visible(r)]
    lookup = {r["id"]: r for r in pubs}
    project_names = {p["id"]: p.get("shortName", p["name"]) for p in career["projects"]}
    intro = career["basics"]
    work = []
    for item in career["work"]:
        company = item["name"]
        if item.get("url"):
            company = f"[{company}]({item['url']})"
        date_line = dates(item)
        if item["id"] == "hot":
            date_line = "Employment with HOT · " + date_line
        parts = [
            f"[{date_line}]{{.cv-date}}",
            f"### {item['position']} {{#{item['id']}}}",
            company,
            item["summary"],
        ]
        if item.get("dateNote"):
            parts.insert(3, f"*{item['dateNote']}*")
        if item.get("highlights"):
            parts.append(
                details(
                    "Responsibilities and fieldwork",
                    "\n".join("- " + s for s in item["highlights"]),
                )
            )
        related = []
        for key in item.get("relatedProjects", []):
            name = project_names[key]
            related.append(f"[{name}](../projects/{key}/index.qmd)")
        for key in item.get("relatedPublications", []):
            if key not in lookup:
                continue
            r = lookup[key]
            text = {
                "hot35": "HOT Report 35",
                "whots19": "WHOTS Report 19",
                "spots-paper": "SPOTS article",
                "spots-data": "Dataset",
                "osm-three-decades": "OSM 2022",
                "aslo-adcp": "ASLO poster",
                "sargasso-calcium": "Marine Chemistry",
            }.get(key, r["name"])
            related.append(f"[{text}](../publications/index.qmd#{key})")
        if related:
            parts.append("[" + " · ".join(related) + "]{.cv-related}")
        work.append("::: {.cv-entry}\n" + "\n\n".join(parts) + "\n:::")
    edu = []
    for row in career["education"]:
        body = [
            f"[{dates(row)}]{{.cv-date}}",
            f"### {row['studyType']} · {row['area']}",
            row["institution"],
        ]
        if row.get("summary"):
            body.append(row["summary"])
        if row.get("portfolioPath"):
            body.append(f"[{row['portfolioLabel']}](..{row['portfolioPath']}index.qmd)")
        edu.append("::: {.cv-entry}\n" + "\n\n".join(body) + "\n:::")
    skills = [f"**{s['name']}**  \n" + " · ".join(s["keywords"]) for s in career["skills"]]
    projects = [
        f"### [{r['name']}](../projects/{r['id']}/index.qmd)\n\n{r['description'].rstrip('.')}."
        for r in career["projects"]
    ]
    outputs = []
    for kind in catalog.KINDS:
        matches = [r for r in pubs if r["type"] == kind]
        if not matches:
            continue
        label = {
            "Conference proceedings": kind,
            "Undergraduate thesis": "Undergraduate thesis",
        }.get(kind, kind + "s")
        entries = []
        for r in matches:
            entries.append(
                f"**[{r['name']}](../publications/index.qmd#{r['id']})**  \n"
                f"{byline(r).rstrip('.')}. {venue(r)}, {r['releaseDate'][:4]}."
            )
        if kind in ("Dataset", "Journal article"):
            outputs += ["### " + label, *entries]
        else:
            outputs.append(details(f"{label} ({len(matches)})", "\n\n".join(entries)))
    sections = {
        "summary": [
            intro["summary"],
            "[Contact and profiles](../about.qmd#contact) · Honolulu, Hawaiʻi",
        ],
        "work": work,
        "education": edu,
        "skills": skills,
        "projects": projects,
        "outputs": outputs,
        "languages": [
            " · ".join(
                f"**{r['language']}** ({r['fluency'].lower()})" for r in career["languages"]
            )
        ],
    }
    for key in ["cruises", "training", "activities", "presentations"]:
        rows = []
        for item in career[key]:
            name = item["name"]
            if item.get("url"):
                name = f"[{name}]({item['url']})"
            rows.append(
                f"[{human(item['date'])}]{{.cv-date}}  \n**{name}**  \n{item['summary']}"
            )
        if key in {"training", "cruises", "activities"}:
            n = 3 if key != "training" else 4
            if len(rows) > n:
                rows = rows[:n] + [
                    details(f"Earlier {key} ({len(rows) - n})", "\n\n".join(rows[n:]))
                ]
        sections[key] = rows
    for key, entries in sections.items():
        (INC / f"_cv-{key}.md").write_text("\n\n".join(entries) + "\n")


def pdf_input(career, pubs):
    data = dict(career, site=BASE)
    for key in ("education", "work"):
        data[key] = [dict(r, dates=dates(r)) for r in career[key]]
    for key in ("cruises", "activities", "training", "presentations"):
        data[key] = [dict(r, dates=human(r["date"])) for r in career[key]]
    data["outputs"] = [
        dict(
            r,
            venue=venue(r),
            href=primary(r),
            landing=catalog.landing(r),
            year=r["releaseDate"][:4],
            personal=next(i for i, a in enumerate(r["authors"]) if a in catalog.OWNER),
        )
        for r in pubs
        if catalog.visible(r) or r["id"] in career["selection"]["resume"]
    ]
    dump(INC / "documents.json", data)


def build():
    career, pubs = read_records()
    catalog.export(career, pubs)
    cv_views(career, pubs)
    public = {key: value for key, value in career.items() if key != "selection"}
    public["publications"] = [
        {key: value for key, value in row.items() if key != "verification"}
        for row in pubs
        if catalog.visible(row)
    ]
    dump(OUT / "resume.json", public)
    pdf_input(career, pubs)
    # Ubuntu-C and Ubuntu-R both register as regular Ubuntu. Expose only the
    # reviewed faces to Typst so directory order cannot change the page layout.
    with TemporaryDirectory(dir=INC.parent) as fonts:
        for name in ("Ubuntu-R.ttf", "Ubuntu-B.ttf"):
            shutil.copyfile(Path(sys.prefix) / "fonts" / name, Path(fonts) / name)
        typeset(fonts)
    print(f"Typeset both documents with {len(pubs)} verified outputs in the catalog.")


def typeset(fonts):
    # The release epoch is fixed so that identical inputs give stable PDF metadata.
    epoch = os.getenv("SOURCE_DATE_EPOCH", "1797033600")
    for kind, name in (("cv", ACADEMIC), ("resume", RESUME)):
        subprocess.run(
            [
                "typst",
                "compile",
                "--root",
                ROOT,
                "--ignore-system-fonts",
                "--input",
                f"kind={kind}",
                "--pdf-standard",
                "ua-1",
                "--creation-timestamp",
                epoch,
                ROOT / "templates" / "career.typ",
                OUT / (name + ".pdf"),
            ],
            env={**os.environ, "TYPST_FONT_PATHS": fonts},
            check=True,
        )


if __name__ == "__main__":
    build()
