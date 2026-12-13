"""Signed-out checks of a Pages release, run only after deployment."""

import hashlib
import json
import os
import re
import time
from urllib.request import Request, urlopen
from xml.etree import ElementTree

from lessons import LESSONS
from metadata import BASE
from presentation import CORE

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


def main():
    manifest = revision()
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
        "research/",
        "projects/hot-forecast/",
        "publications/",
        "blog/",
        "cv/",
        "labs/notebooks/",
    ):
        fetch(page, types=("text/html",))
    if not json.loads(fetch("search.json", types=("application/json",))):
        raise ValueError("Empty search index")
    fetch("assets/sampling-worker.js", types=("application/javascript", "text/javascript"))
    for name in ("pyodide.mjs", "pyodide.asm.mjs", "pyodide.asm.wasm"):
        types = (
            ("application/wasm",)
            if name.endswith(".wasm")
            else ("application/javascript", "text/javascript")
        )
        if hashlib.sha256(fetch("labs/runtime/" + name, types=types)).hexdigest() != CORE[name]:
            raise ValueError(f"Stale public runtime {name}")
    for name in sorted(checksums):
        if name.endswith((".pdf", ".zip", ".ipynb")):
            types = {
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
    for slug in LESSONS:
        if not json.loads(fetch(f"labs/files/{slug}.ipynb"))["cells"]:
            raise ValueError(f"Empty browser notebook {slug}")
    print("Confirmed public release digests and downloads.")


if __name__ == "__main__":
    main()
