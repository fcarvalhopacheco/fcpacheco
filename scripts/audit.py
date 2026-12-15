"""Review the final release tree, PDF text and every source archive member offline."""

import hashlib
import re
from pathlib import Path
from zipfile import ZipFile

from pypdf import PdfReader

import bundles
import lessons
from catalog import ROOT, public_records
from prepare import download_names, source_files

SITE = ROOT / "_site"
APPROVED = {
    # Portfolio originals, drawn as SVG. See the diagrams and methods in sources.qmd.
    "assets/whots-film.svg": "bba9cf13320e3aec167e37fa882d8c2186a2590d16cea4b690a65f4556d27f91",
    "assets/vessel.svg": "2e16b6fce73a0bbbd59dab6452057b170d2d73d5d40dd6a2908ebfff09c21cf1",
    "assets/rosette.svg": "4e8c2fbeb51f9a97b08eb2cbcf9c0260fff524ac32f63653ddcec80c0bfa192d",
    "assets/specimen.svg": "0f80983f6d3449375ebf0ba2b24c40b8a9fddbecc09c0290fd07d56e9c085802",
    "assets/connections.svg": "a9ae58bab4a313f436ab0c9ffa774acf76a358aa89b2bf08cc8597ea43981b16",
    "assets/quantity.svg": "c01d666371c2102b327eb3e0b76976cdd0a294bbc3314a5861b54276e0ac8b7b",
    "assets/avatar.webp": "22856b16aacbab7a5f7f7abfee8722d1e7386abf09dc238fca0bb4e7d4474565",
    "assets/hot.webp": "d218884d89032b381400d7464c039111b7289f553695bf893427e88a51944481",
    "assets/review.svg": "761782abbd376548d4aef98355052181cbf5a0d1c978fdce8e83cb067d4b7aed",
    "data/islands.geojson": "3489815b1d5ce8ae22d9f54f5662abd9e928e9583d72d63a5d0c30398ab892fd",
    "data/stations.csv": "1f8fb4c4c4d99c2c2321905eb2a07628e219b2ba9da65f818b5dc927c8b4d1b0",
}
# See the project pages and sources.qmd for origins and reuse conditions.
OCEAN = {
    "aloha-grid.csv": "51d6830644c8da29a038e1df36db973969954b5b189f9b7e9a621a4ac0f0a9b5",
    "hot-cruises.csv": "2f55d24c6f70c8c3e0f0cc48b9353a0661270231cec808230043373031e8df0d",
    "spots.csv": "e4cefe2f08f64d336264440cec8ec8968cd74669664115fd4a7c0decb2612ae8",
    "whots-depths.csv": "866333589333ba4708a7a1bb30199b1bd976157c6ddcecd604ffdece319f7b89",
    "aloha-waves.csv": "136f52df2fe1ee3a47acf05a661c1ed970ef8fe4dfd7398d2b5e0657e9677363",
}
ARCHIVE_SLUGS = (*lessons.LESSONS, bundles.FORECAST)
LESSON_ZIPS = {f"downloads/{slug}.zip" for slug in ARCHIVE_SLUGS}

CREDENTIAL = re.compile(
    rb"-----BEGIN (?:[A-Z]+ )?PRIVATE KEY-----|"
    rb"\b(?:github_pat_|gh[opusr]_|sk-(?:proj-)?|xox[baprs]-)[a-zA-Z0-9_-]{22,}|"
    rb"\bA[KS]IA[0-9A-Z]{16}\b|"
    rb"(?:password|api[_-]?key|auth[_-]?token)\s*[:=]\s*[\"']?[a-zA-Z0-9_+/=-]{15,}(?![a-zA-Z0-9_+/=(\-])|"
    rb"(?i:https?://[^\s/:@]+:[^\s/]+@[a-z0-9.-]+\.[a-z]{2,})"
)
PRIVATE = re.compile(
    rb"(?:/Users/|/private/var/folders/|/home/|[A-Z]:\\Users\\)[\w.-]+[/\\]|"
    rb"\b(?:10\.\d{1,3}|192\.168|172\.(?:1[6-9]|2\d|3[01]))\.\d{1,3}\.\d{1,3}\b|"
    rb"https?://[a-zA-Z0-9.-]+\.(?:internal|lan|local)(?:/|:)|"
    rb"(?:/\.private/|/\.review/|/\.env\b|/\.ssh/|[\w.-]\.pem\b|4\.blog_old/|file:///[\w.-])|"
    rb"(?:drive\.google\.com/(?:drive|file)/|docs\.google\.com/(?:document|spreadsheets)/)"
)
EMAIL = re.compile(
    rb"(?<![a-z0-9._%+-])[a-z0-9._%+-]+@[a-z0-9.-]+\.[a-z]{2,15}\b", re.IGNORECASE
)
PDFS = {"downloads/fernando-pacheco-cv.pdf", "downloads/fernando-pacheco-resume.pdf"}
ARCHIVE = "downloads/portfolio-source.zip"
# JupyterLite 0.8.8 embeds this same two-cell Markdown configuration in each app.
LITE_CONFIG_SHA = "745bd7a99f0e3eaefe78e33841665c200df526487b2f0a2b76ac0a2b2c6aeae5"


def inspect(name, payload, *, vendor=False):
    if CREDENTIAL.search(payload):
        raise ValueError(f"Possible credential in {name}. Inspect privately.")
    if vendor or b"\x00" in payload[:512]:
        return
    if PRIVATE.search(payload):
        raise ValueError(f"Private path or address in {name}. Inspect privately.")
    # No contact-address exception in a public page, PDF or source download.
    addresses = EMAIL.findall(payload.replace(b"\\n", b" ").replace(b"\\t", b" "))
    if addresses:
        raise ValueError(f"Unreviewed email address in {name}")


def verify_downloads(site):
    folder = site / "downloads"
    manifest = (folder / "SHA256SUMS").read_text().splitlines()
    expected = {
        f.relative_to(folder).as_posix(): hashlib.sha256(f.read_bytes()).hexdigest()
        for f in folder.rglob("*")
        if f.is_file() and f.name != "SHA256SUMS"
    }
    names = download_names() - {"citations", "SHA256SUMS", ".DS_Store"}
    names.update(f"citations/{r['id']}.bib" for r in public_records()[1])
    if set(expected) != names:
        raise ValueError(f"Unexpected or missing downloads {names ^ set(expected)}")
    actual = {}
    for line in manifest:
        digest, name = line.split("  ", 1)
        actual[name] = digest
    if actual != expected or len(actual) != len(manifest):
        raise ValueError("Download manifest disagrees with the rendered release")


def audit(site=SITE):
    if site.is_symlink() or not site.is_dir():
        raise ValueError("Invalid site directory")
    expected = (lessons.BUILD / "lite-files.sha256").read_text()
    if lessons.lite_digest(site / "labs") != expected:
        raise ValueError("Rendered JupyterLite tree differs from the generated workspace")
    lessons.check_lite(site / "labs")
    verify_downloads(site)
    import expeditions
    import ocean

    if set(OCEAN) != set(ocean.INPUTS):
        raise ValueError("Review the origins of all figure data")
    for name, digest in OCEAN.items():
        original = (ocean.DATA / name).read_bytes()
        if hashlib.sha256(original).hexdigest() != digest:
            raise ValueError(f"Recheck dataset origin and license for {name}")
        expected_csv = expeditions.cruise_csv() if name == "hot-cruises.csv" else original
        if (site / "downloads" / name).read_bytes() != expected_csv:
            raise ValueError(f"Stale or unverified dataset export for {name}")
    for name, digest in APPROVED.items():
        if hashlib.sha256((site / name).read_bytes()).hexdigest() != digest:
            raise ValueError(f"Recheck provenance and rights for {name}")
    sources = {f"portfolio/{f.relative_to(ROOT)}": f for f in source_files()}
    with ZipFile(site / ARCHIVE) as archive:
        if sorted(archive.namelist()) != sorted(sources):
            raise ValueError("Unexpected files in source distribution")
        for name, source in sources.items():
            payload = archive.read(name)
            if payload != source.read_bytes():
                raise ValueError(f"Source artifact is stale: {name}")
            inspect(name, payload, vendor="/fonts/" in name)
    for slug in ARCHIVE_SLUGS:
        with ZipFile(site / f"downloads/{slug}.zip") as archive:
            entries = {f"{slug}/{key}": data for key, data in bundles.members(slug)}
            if sorted(archive.namelist()) != sorted(entries):
                raise ValueError(f"Unexpected archive contents for {slug}")
            for key, data in entries.items():
                if archive.read(key) != data:
                    raise ValueError(f"Stale lesson file {key}")
                inspect(key, data)
    allowed = {n.removeprefix("portfolio/") for n in sources}
    notebooks = {
        f"{folder}/{slug}.ipynb"
        for folder in ("downloads", "labs/files")
        for slug in lessons.LESSONS
    }
    total = 0
    size = 0
    folded = set()
    for file in site.rglob("*"):
        name = file.relative_to(site).as_posix()
        if file.is_symlink():
            raise ValueError(f"Unexpected link {name}")
        if not file.is_file():
            continue
        total += 1
        if name.casefold() in folded:
            raise ValueError(f"Case conflict {name}")
        folded.add(name.casefold())
        size += file.stat().st_size
        if file.stat().st_size > 90_000_000 or size > 900_000_000:
            raise ValueError("Review GitHub Pages artifact size before publishing")
        parts = Path(name).parts
        if name != ".nojekyll" and any(
            p.startswith(".")
            or p in {"docs", "tests", "records", "scripts", "_build", "templates"}
            for p in parts
        ):
            raise ValueError(f"Unexpected internal file {name}")
        vendor = parts[0] in ("labs", "site_libs") and name not in notebooks
        if file.suffix == ".ipynb" and name not in notebooks:
            config = (
                parts[0] == "labs"
                and parts[-1] == "jupyter-lite.ipynb"
                and hashlib.sha256(file.read_bytes()).hexdigest() == LITE_CONFIG_SHA
            )
            if not config:
                raise ValueError(f"Unreviewed notebook {name}")
        if file.suffix == ".pdf":
            if name not in PDFS:
                raise ValueError(f"Unapproved document {name}")
            pdf = PdfReader(file)
            inspect(name, str(pdf.metadata).encode())
            if pdf.attachments:
                raise ValueError(f"Embedded attachments in {name}")
            text = "\n".join(page.extract_text() for page in pdf.pages)
            uris = [
                str(a.get_object().get("/A", {}).get("/URI", ""))
                for page in pdf.pages
                for a in page.get("/Annots", [])
            ]
            inspect(name, (text + "\n" + "\n".join(uris)).encode())
        elif not vendor:
            if parts[0] in ("assets", "data") and name not in allowed:
                raise ValueError(f"Unapproved resource {name}")
            infrastructure = {
                ARCHIVE,
                ".nojekyll",
                "LICENSE",
                "CITATION.cff",
                "robots.txt",
                "listings.json",
                "search.json",
                "downloads/SHA256SUMS",
            }
            derived = (
                file.suffix in {".html", ".xml"}
                or (file.parent == site / "downloads" and file.name in OCEAN)
                or (
                    parts[0] == "downloads"
                    and file.suffix in {".bib", ".json", ".qmd", ".py", ".svg"}
                )
                or ("figure-html" in parts and file.suffix == ".png")
            )
            if name not in infrastructure | allowed | notebooks | LESSON_ZIPS and not derived:
                raise ValueError(f"Unexpected artifact {name}")
        inspect(name, file.read_bytes(), vendor=vendor or "/fonts/" in name)
    print(
        f"Audited {total} public files ({size:,} bytes), {len(sources)} source files, "
        f"{len(LESSON_ZIPS)} lesson ZIPs and {len(PDFS)} PDFs."
    )


if __name__ == "__main__":
    audit()
