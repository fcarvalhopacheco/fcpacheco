"""One reviewed source list for producing and auditing lesson downloads."""

from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

from catalog import OUT, ROOT
from lessons import EXAMPLES, MODULES
from metadata import BASE, frontmatter

FORECAST = "forecast-verification"
LAB_FILES = (
    "examples/verification/verify.py",
    "examples/verification/README.md",
    "examples/verification/currents.json",
    "examples/verification/region.csv",
)
FORECAST_FILES = (
    *LAB_FILES,
    "tests/test_verification.py",
    "data/phase2/aloha-grid.csv",
    "LICENSE",
)

RESULT = {
    "sampling": "A probability: 0.636409",
    "access": "8 policy checks passed",
    "routing": "Similarity to edit: 0.979",
    "evaluations": "Failed after adding the note: []",
}


def add(archive, name, data):
    # Preserve a fixed timestamp and permissions across machines.
    entry = ZipInfo(name, (2026, 12, 12, 0, 0, 0))
    entry.external_attr = 0o100644 << 16
    archive.writestr(entry, data, compress_type=ZIP_DEFLATED, compresslevel=8)


def members(slug):
    if slug == FORECAST:
        for relative in FORECAST_FILES:
            source = ROOT / relative
            if source.is_symlink() or source.resolve() != source:
                raise ValueError(f"Unexpected link in {slug}")
            yield source.name, source.read_bytes()
        return
    folder = ROOT / "templates/lesson"
    lesson = ROOT / f"tutorials/{slug}/index.qmd"
    instructions = (folder / "README.md").read_text(encoding="utf-8")
    for key, value in {
        "TITLE": frontmatter(lesson)["title"],
        "SLUG": slug,
        "URL": BASE + f"tutorials/{slug}/",
        "RESULT": RESULT[slug],
    }.items():
        instructions = instructions.replace(f"@{key}@", value)
    yield "README.md", instructions.encode()
    for name in ("pixi.toml", "pixi.lock"):
        yield name, (folder / name).read_bytes()
    files = [ROOT / "LICENSE", ROOT / "examples/recorded.json"]
    files.extend(ROOT / f"examples/{name}.py" for name in EXAMPLES[slug])
    files.extend(OUT / f"{slug}.{ext}" for ext in ("qmd", "ipynb", "py"))
    files.extend(OUT / f"{name}.py" for name in MODULES.get(slug, {}))
    for file in files:
        if file.is_symlink() or file.resolve() != file:
            raise ValueError(f"Unexpected link in lesson {slug}")
        yield file.relative_to(ROOT).as_posix(), file.read_bytes()


def build(slug):
    with ZipFile(OUT / f"{slug}.zip", "w") as archive:
        for name, data in members(slug):
            add(archive, f"{slug}/{name}", data)
