"""Signed-out checks of a Pages release, run only after deployment."""

import hashlib
import json
import os
import re
import time
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from xml.etree import ElementTree

from lessons import LESSONS
from metadata import BASE
from presentation import CORE, local_worker

DEPLOYMENT = "https://fcarvalhopacheco.github.io/fcpacheco/"


def fetch(path, *, types=(), attempt=None):
    if BASE != DEPLOYMENT:
        raise ValueError("Review the Pages destination before running public verification")
    url = BASE + path
    if attempt is not None:
        url += f"?check={attempt}"
    start = time.monotonic()
    request = Request(
        url, headers={"User-Agent": "portfolio-availability", "Accept-Encoding": "identity"}
    )
    with urlopen(request, timeout=30) as response:
        if not response.url.startswith(BASE) or response.status != 200:
            raise ValueError(f"Unexpected response for {path}")
        mime = response.headers.get_content_type()
        if types and mime not in types:
            raise ValueError(f"Unexpected MIME type for {path} ({mime})")
        data = response.read(10_000_000)
        if not data or len(data) == 10_000_000:
            raise ValueError(f"Check response size for {path}")
        print(f"{path or '/'} {len(data)} bytes in {time.monotonic() - start:.2f}s ({mime})")
        return data


def revision():
    expected = {
        "": os.environ["EXPECTED_HOME"],
        "downloads/SHA256SUMS": os.environ["EXPECTED_DOWNLOADS"],
    }
    if not all(re.fullmatch("[0-9a-f]{64}", value) for value in expected.values()):
        raise ValueError("Missing or invalid deployment digest")
    for attempt in range(16):
        try:
            result = {key: fetch(key, attempt=attempt) for key in expected}
            if all(hashlib.sha256(result[k]).hexdigest() == v for k, v in expected.items()):
                return result["downloads/SHA256SUMS"].decode("utf-8")
        except OSError:
            pass
        time.sleep(8)
    raise RuntimeError("Could not verify both published files against the reviewed release")


def compare_notebooks(slug, download, browser):
    """Allow only the documented local versus browser kernel difference."""
    expected, actual = json.loads(download), json.loads(browser)
    for content, name, display in (
        (expected, "python3", "Python 3"),
        (actual, "python", "Python (Pyodide)"),
    ):
        metadata = content["metadata"]
        if metadata["portfolio"]["id"] != slug or not content.get("cells"):
            raise ValueError(f"Unexpected or empty notebook {slug}")
        spec = {"display_name": display, "language": "python", "name": name}
        if metadata.pop("kernelspec") != spec:
            raise ValueError(f"Wrong kernel for {slug}")
    if expected != actual:
        raise ValueError(f"Stale browser notebook {slug}")


def check_scripts():
    """Compare with the published revision even if an old script still returns 200."""
    assets = Path(__file__).resolve().parents[1] / "assets"
    for source in sorted(assets.glob("*.js")):
        path = "assets/" + source.name
        expected = source.read_bytes()
        if source.name == "sampling-worker.js":
            expected = local_worker(expected)
        elif source.name == "notebook.js":
            path = "labs/notebooks/notebook.js"
        if fetch(path, types=("application/javascript", "text/javascript")) != expected:
            raise ValueError(f"Stale public script {path}")


def check_boundaries():
    """Require a real 404, not a redirect, directory page or connection failure."""
    for path in ("START-HERE.html", "Preview.command", ".review/", "docs/phase5/"):
        try:
            fetch(path)
        except HTTPError as error:
            with error:
                if error.code != 404 or error.url != DEPLOYMENT + path:
                    raise
        else:
            raise ValueError(f"Unexpected public review route {path}")
    print("Confirmed that review and launcher routes return 404.")


def main():
    manifest = revision()
    check_boundaries()
    checksums = {
        line.split("  ", 1)[1]: line.split("  ", 1)[0] for line in manifest.splitlines()
    }
    urls = [
        loc.text for loc in ElementTree.fromstring(fetch("sitemap.xml")).findall(".//{*}loc")
    ]
    if not urls or not all(url.startswith(BASE) for url in urls):
        raise ValueError("Incorrect Pages prefix in sitemap")
    for page in (
        "",
        "academic/ics601/",
        "academic/ics601/david-lim/",
        "academic/ics601/shivam-kishore/",
        "research/",
        "projects/hot/",
        "projects/whots/",
        "projects/hot-forecast/",
        "publications/",
        "blog/",
        "cv/",
        "labs/notebooks/",
    ):
        body = fetch(page, types=("text/html",))
        if page == "projects/hot/":
            script = Path(__file__).resolve().parents[1] / "assets/cruises.js"
            if body.count(script.read_bytes().strip()) != 1:
                raise ValueError("Unexpected public cruise controls")
    if not json.loads(fetch("search.json", types=("application/json",))):
        raise ValueError("Empty search index")
    check_scripts()
    for name in ("pyodide.mjs", "pyodide.asm.mjs", "pyodide.asm.wasm"):
        types = (
            ("application/wasm",)
            if name.endswith(".wasm")
            else ("application/javascript", "text/javascript")
        )
        if hashlib.sha256(fetch("labs/runtime/" + name, types=types)).hexdigest() != CORE[name]:
            raise ValueError(f"Stale public runtime {name}")
    notebooks = {}
    if "distribution.py" not in checksums:
        raise ValueError("Missing sampling source digest")
    for name in sorted(checksums):
        if name.endswith((".pdf", ".zip", ".ipynb")) or name in {
            "distribution.py",
            "publications.json",
            "publications.csl.json",
            "publications.bib",
        }:
            types = {
                "json": ("application/json",),
                "bib": (),
                "py": (
                    "text/plain",
                    "text/x-python",
                    "text/x-script.python",
                    "application/octet-stream",
                    "application/x-python",
                    "application/x-python-code",
                ),
                "pdf": ("application/pdf",),
                "zip": (
                    "application/zip",
                    "application/x-zip-compressed",
                    "application/octet-stream",
                ),
                "ipynb": (
                    "application/json",
                    "application/x-ipynb+json",
                    "application/octet-stream",
                    "text/plain",
                ),
            }
            payload = fetch("downloads/" + name, types=types[name.split(".")[-1]])
            if hashlib.sha256(payload).hexdigest() != checksums[name]:
                raise ValueError(f"Stale public download {name}")
            if name.endswith(".ipynb"):
                notebooks[name.removesuffix(".ipynb")] = payload
    for slug in LESSONS:
        compare_notebooks(slug, notebooks[slug], fetch(f"labs/files/{slug}.ipynb"))
    print("Confirmed public release digests and downloads.")


if __name__ == "__main__":
    main()
