"""Native Quarto pre-render hook. Generate data views and downloadable artifacts."""

import hashlib
import json
import os
import runpy
import shutil
from importlib.metadata import version
from zipfile import ZipFile

import bundles
import column
import lessons
import metadata
import ocean
import records
import scenes
import stations
from catalog import INC, OUT, ROOT, public_records

# Sources for the public reproduction archive. No VCS state or private inventories.
EXACT = (
    "CITATION.cff",
    "LICENSE",
    "pixi.toml",
    "pixi.lock",
    "_quarto.yml",
    ".nojekyll",
    "references/reading.bib",
    "templates/career.typ",
    "templates/backup/NOTICE.txt",
    "templates/backup/cpython-v3.14.2.txt",
    "templates/backup/pyodide-314.0.8.txt",
    "templates/backup/emscripten-5.0.3.txt",
    "templates/lesson/README.md",
    "templates/lesson/pixi.toml",
    "templates/lesson/pixi.lock",
    *(f"data/phase2/{name}" for name in ocean.INPUTS),
    "data/stations.csv",
    "data/islands.geojson",
    "records/expeditions.yml",
    "records/career.yml",
    "records/publications.yml",
    "records/tags.yml",
    "records/feeds.yml",
    "records/overrides.yml",
)
PUBLIC = (
    "BUILD.md",
    "ruff.toml",
    "assets/fonts.css",
    "assets/science.css",
    "projects/_metadata.yml",
    "assets/notebook.css",
    "assets/_exercise.html",
    "assets/sampling.js",
    "assets/evaluation.js",
    "assets/metadata.js",
    "assets/notebook.js",
    "assets/sampling-worker.js",
    "assets/publications.js",
    "assets/cruises.js",
    "assets/column.js",
    "assets/field.js",
    "assets/plots.js",
    "assets/whots-film.svg",
    *(f"templates/science/{name}.svg" for name in scenes.DRAWINGS),
    "assets/rosette.svg",
    "assets/vessel.svg",
    "assets/specimen.svg",
    "assets/quantity.svg",
    "assets/connections.svg",
    "assets/avatar.webp",
    "assets/hot.webp",
    "assets/review.svg",
    "scripts/activate.sh",
    "scripts/views.lua",
    "styles/site.scss",
    "styles/dark.scss",
    "styles/light.scss",
    "examples/assistant.py",
    "examples/transport.py",
    "examples/report.py",
    "examples/provider.py",
    "examples/ollama.py",
    "examples/tracing.py",
    "examples/ctd.py",
    "examples/experiments.py",
    "examples/routes.py",
    "examples/recorded.py",
    "examples/recorded.json",
    *bundles.LAB_FILES,
)
MODULES = (
    "bundles",
    "catalog",
    "column",
    "scenes",
    "whots_media",
    "expeditions",
    "ocean",
    "preview",
    "render",
    "coast",
    "doctor",
    "feeds",
    "lessons",
    "metadata",
    "prepare",
    "presentation",
    "records",
    "stations",
    "check_links",
    "quality_data",
    "publication_review",
    "sync",
    "sync_fetch",
    "sync_hot",
    "sync_works",
    "sync_reports",
    "public_check",
    "audit",
)
TESTS = (
    "conftest",
    "test_sampling",
    "test_lessons",
    "test_records",
    "test_site",
    "test_scenes",
    "browser/test_scenes",
    "test_practical",
    "test_workshops",
    "test_ocean",
    "test_sync",
    "test_verification",
    "test_metadata_lesson",
    "browser/test_metadata_lesson",
    "test_build",
    "browser/conftest",
    "browser/http_pair",
    "browser/test_proof",
    "browser/test_site",
    "browser/test_delivery",
)


def project_files():
    files = {ROOT / name for name in EXACT + PUBLIC}
    for family in ("public-sans", "source-serif-4"):
        folder = ROOT / "assets/fonts"
        files.add(folder / f"{family}-OFL.txt")
        for glyphs in ("latin", "latin-ext"):
            files.add(folder / f"{family}-{glyphs}-wght-normal.woff2")
    files.update(ROOT / "scripts" / f"{name}.py" for name in MODULES)
    files.update(ROOT / "tests" / f"{name}.py" for name in TESTS)
    return files


def source_files():
    files = project_files()
    files.update(p for p in metadata.documents() if not metadata.frontmatter(p).get("draft"))
    return sorted(files)


def package():
    # The source release date keeps archive bytes stable across local build times.
    with ZipFile(OUT / "portfolio-source.zip", "w") as archive:
        for file in source_files():
            if not file.resolve().is_relative_to(ROOT) or file.is_symlink():
                raise ValueError(f"Refusing linked resource {file}")
            bundles.add(
                archive, "portfolio/" + file.relative_to(ROOT).as_posix(), file.read_bytes()
            )


def hashes(paths):
    result = {}
    for file in sorted(paths):
        if file.resolve() != file:
            raise ValueError(f"Unexpected link in build input or output: {file.name}")
        result[file.relative_to(ROOT).as_posix()] = hashlib.sha256(
            file.read_bytes()
        ).hexdigest()
    return result


def stage(name, inputs, outputs, action, *, extra=None):
    """Reuse only matching inputs AND outputs, only in incremental renders."""
    stamp = ROOT / "_build" / f"prepared-{name}.json"
    expected = hashes(
        [ROOT / path for path in inputs] + [ROOT / "scripts/prepare.py", ROOT / "pixi.lock"]
    )
    expected["options"] = extra
    files = list(outputs)
    if stamp.is_file() and os.getenv("QUARTO_PROJECT_RENDER_ALL") != "1":
        try:
            saved = json.loads(stamp.read_text(encoding="utf-8"))
            if saved["inputs"] == expected and saved["outputs"] == hashes(files):
                return
        except (FileNotFoundError, KeyError, json.JSONDecodeError):
            pass
    action()
    stamp.write_text(
        json.dumps({"inputs": expected, "outputs": hashes(files)}), encoding="utf-8"
    )


def write_manifest():
    files = [f for f in OUT.rglob("*") if f.is_file() and f.name != "SHA256SUMS"]
    lines = [
        f"{digest}  {name.removeprefix('downloads/')}" for name, digest in hashes(files).items()
    ]
    data = ("\n".join(lines) + "\n").encode()
    manifest = OUT / "SHA256SUMS"
    if not manifest.exists() or manifest.read_bytes() != data:
        manifest.write_bytes(data)


def download_names():
    known = {
        f"{slug}.{suffix}"
        for slug in lessons.LESSONS
        for suffix in ("ipynb", "qmd", "py", "zip")
    }
    known.update(f"{name}.py" for names in lessons.MODULES.values() for name in names)
    known.update(
        {
            "articles.json",
            "citations",
            "resume.json",
            "SHA256SUMS",
            "stations.svg",
            "portfolio-source.zip",
            bundles.FORECAST + ".zip",
            "publications.json",
            "publications.bib",
            "publications.csl.json",
            records.ACADEMIC + ".pdf",
            records.RESUME + ".pdf",
            ".DS_Store",
            *ocean.EXPORTS,
        }
    )
    return known


def guard_downloads():
    if OUT.is_symlink() or OUT != ROOT / "downloads":
        raise ValueError("Unexpected downloads directory")
    if not OUT.exists():
        return
    known = download_names()
    # Running the local workflow can leave Python bytecode beside generated modules.
    cache = OUT / "__pycache__"
    if cache.is_dir() and not cache.is_symlink():
        for compiled in cache.iterdir():
            if (
                compiled.is_symlink()
                or not compiled.is_file()
                or compiled.suffix != ".pyc"
                or compiled.name.split(".")[0] + ".py" not in known
            ):
                raise ValueError("Unexpected file in downloads/__pycache__")
            compiled.unlink()
        cache.rmdir()
    if any(
        p.name not in known or p.is_symlink() or (p.name != "citations" and not p.is_file())
        for p in OUT.iterdir()
    ):
        raise ValueError("Move unexpected files outside downloads before building")
    citations = OUT / "citations"
    if citations.exists() and (
        not citations.is_dir()
        or any(
            p.suffix != ".bib" or not p.is_file() or p.is_symlink() for p in citations.iterdir()
        )
    ):
        raise ValueError("Unexpected file in downloads/citations")
    (OUT / ".DS_Store").unlink(missing_ok=True)


def main():
    if os.getenv("QUARTO_PROJECT_RENDER_ALL") == "1" and not os.getenv("PORTFOLIO_PREVIEW"):
        from preview import STATE, snapshot

        STATE.parent.mkdir(parents=True, exist_ok=True)
        STATE.unlink(missing_ok=True)
        STATE.with_suffix(".pending").write_text(json.dumps(snapshot()), encoding="utf-8")
    guard_downloads()
    if OUT.exists() and os.getenv("QUARTO_PROJECT_RENDER_ALL") == "1":
        # Full renders always construct a clean release. Preview never uses this
        # directory as the source of a cache key for its own generation.
        shutil.rmtree(OUT)
    OUT.mkdir(exist_ok=True)
    INC.mkdir(exist_ok=True, parents=True)
    # One reviewed offline record builds both the lesson tables and CLI comparisons.
    render_run = runpy.run_path(str(ROOT / "examples/recorded.py"))["markdown"]
    for slug in lessons.LESSONS:
        (INC / f"_recorded-{slug}.md").write_text(render_run(slug), encoding="utf-8")
    docs = metadata.documents()
    headers = {
        f.relative_to(ROOT).as_posix(): f.read_bytes()
        .replace(b"\r\n", b"\n")
        .split(b"---\n", 2)[1]
        .decode("utf-8")
        for f in docs
    }
    related = [
        INC / f"_related-{p.parent.name}.md"
        for p in docs
        if p.parent.parent == ROOT / "projects" and not metadata.frontmatter(p).get("draft")
    ]
    stage(
        "index",
        [
            "scripts/metadata.py",
            "scripts/expeditions.py",
            "records/expeditions.yml",
            "scripts/catalog.py",
            "records/career.yml",
            "records/publications.yml",
            "records/tags.yml",
            "data/stations.csv",
            "data/phase2/hot-cruises.csv",
            "_quarto.yml",
        ],
        [
            OUT / "articles.json",
            *(
                INC / f"_{key}.md"
                for key in ("tags", "archive", "stations", "schema", "projects", "sailings")
            ),
            *related,
        ],
        metadata.build,
        extra=headers,
    )
    career, pubs = public_records()
    by_id = {p["id"] for p in pubs}
    if any(p.stem not in by_id for p in (OUT / "citations").glob("*.bib")):
        # Remove only recognized, generated citations after a catalog change.
        for stale in (OUT / "citations").glob("*.bib"):
            if stale.stem not in by_id:
                stale.unlink()
    stage(
        "cv",
        [
            "scripts/catalog.py",
            "scripts/records.py",
            "scripts/expeditions.py",
            "records/expeditions.yml",
            "data/phase2/hot-cruises.csv",
            "data/stations.csv",
            "records/career.yml",
            "records/publications.yml",
            "templates/career.typ",
        ],
        [
            OUT / name
            for name in (
                "resume.json",
                "publications.csl.json",
                "publications.json",
                "publications.bib",
                records.ACADEMIC + ".pdf",
                records.RESUME + ".pdf",
            )
        ]
        + [OUT / "citations" / f"{key}.bib" for key in by_id]
        + [
            INC / "documents.json",
            *(
                INC / f"_{key}.md"
                for key in ("home-profiles", "profiles", "publications", "selected")
            ),
        ]
        + [
            INC / f"_cv-{key}.md"
            for key in (
                "summary",
                "activities",
                "cruises",
                "education",
                "languages",
                "outputs",
                "presentations",
                "projects",
                "skills",
                "training",
                "work",
            )
        ],
        records.build,
        extra={"epoch": os.getenv("SOURCE_DATE_EPOCH"), "projects": career["projects"]},
    )
    stage(
        "stations",
        ["scripts/stations.py", "data/islands.geojson", "data/stations.csv"],
        [OUT / "stations.svg"],
        stations.draw,
    )
    stage(
        "field-scenes",
        [
            "scripts/scenes.py",
            "scripts/whots_media.py",
            "scripts/ocean.py",
            *(f"templates/science/{name}.svg" for name in scenes.DRAWINGS),
            *(f"data/phase2/{name}" for name in scenes.TABLES),
        ],
        [INC / f"_{name}.md" for name in scenes.VIEWS],
        lambda: scenes.build(INC),
    )
    stage(
        "column",
        ["scripts/column.py"],
        [INC / "_column.md", INC / "_equations.md"],
        lambda: column.build(INC),
    )
    stage(
        "ocean",
        [
            "scripts/ocean.py",
            "assets/cruises.js",
            *bundles.LAB_FILES,
            "scripts/catalog.py",
            "scripts/expeditions.py",
            "data/stations.csv",
            "records/expeditions.yml",
            "records/publications.yml",
            "data/islands.geojson",
            *(f"data/phase2/{name}" for name in ocean.INPUTS),
        ],
        [
            INC / "_cruises.md",
            INC / "_pairs.md",
            INC / "_buoys.md",
            *(OUT / name for name in ocean.EXPORTS),
        ],
        ocean.build,
    )
    lessons.LAB.mkdir(exist_ok=True)
    if lessons.LAB.is_symlink() or any(
        f.name not in {s + ".ipynb" for s in lessons.LESSONS} or f.is_symlink()
        for f in lessons.LAB.iterdir()
    ):
        raise ValueError("Unexpected files in generated notebook directory")
    for slug in lessons.LESSONS:
        downloads = [OUT / f"{slug}.{ext}" for ext in ("qmd", "ipynb", "py")] + [
            OUT / f"{key}.py" for key in lessons.MODULES.get(slug, {})
        ]
        stage(
            slug,
            [
                "scripts/lessons.py",
                "scripts/metadata.py",
                "_quarto.yml",
                "references/reading.bib",
                f"tutorials/{slug}/index.qmd",
            ],
            [*downloads, lessons.LAB / f"{slug}.ipynb"],
            lambda slug=slug: lessons.convert(slug),
            extra=version("nbformat"),
        )
        stage(
            slug + "-zip",
            [
                "scripts/lessons.py",
                "scripts/bundles.py",
                "LICENSE",
                "_quarto.yml",
                "templates/lesson/pixi.toml",
                "templates/lesson/pixi.lock",
                "templates/lesson/README.md",
                "examples/recorded.json",
                *(f"examples/{name}.py" for name in lessons.EXAMPLES[slug]),
                *downloads,
            ],
            [OUT / f"{slug}.zip"],
            lambda slug=slug: bundles.build(slug),
        )
    stage(
        bundles.FORECAST,
        ["scripts/bundles.py", *bundles.FORECAST_FILES],
        [OUT / (bundles.FORECAST + ".zip")],
        lambda: bundles.build(bundles.FORECAST),
    )
    lessons.build_lite()
    stage("source", source_files(), [OUT / "portfolio-source.zip"], package)
    write_manifest()


if __name__ == "__main__":
    main()
