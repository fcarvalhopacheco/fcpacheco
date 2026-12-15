"""Stage the same self-contained release for Pages and the offline backup."""

import argparse
import hashlib
import json
import re
import shutil
import tempfile
from pathlib import Path
from time import sleep
from urllib.request import urlopen

from catalog import ROOT
from lessons import CDN, EXTRAS, KERNEL, index_url, wheel_index

CACHE = ROOT / ".local/demo-files"
DEST = ROOT / ".review/demo"
NOTICES = ("NOTICE", "cpython-v3.14.2", "pyodide-314.0.8", "emscripten-5.0.3")
CORE = {
    "pyodide.mjs": "1bb8cc14f9405aaa7cd4e00c12edd0a8539de9cc026618d6ee5a9663f367dc70",
    "pyodide.asm.mjs": "22514b8be6980e28a02c8b1d6387ce8dfe666fc4edf8d547cff5dce29ff4d972",
    "pyodide.asm.wasm": "e14d49ceca9b4a0e274ea918f3a898de2d3880b6e5573a6cfe1a2267ecc70329",
    "python_stdlib.zip": "2bd3394a145bfbbe5bbc9d9d6ab9136abbb986c6fef6c142b3a2962227aa5c28",
    "pyodide-lock.json": "5dc2fc119108bc148c7457dc86e7675b5c87e1cafd420b9c34c1eaef7b36c010",
}
# A subset of the Pyodide distribution. Each wheel digest is in the pinned lock.
WHEELS = [
    "asttokens",
    "contourpy",
    "cycler",
    "decorator",
    "executing",
    "fonttools",
    "ipython",
    "jedi",
    "kiwisolver",
    "matplotlib",
    "matplotlib-inline",
    "micropip",
    "numpy",
    "packaging",
    "parso",
    "pillow",
    "prompt-toolkit",
    "pure-eval",
    "pydoc-data",
    "pygments",
    "pyodide-http",
    "pyparsing",
    "python-dateutil",
    "pytz",
    "six",
    "stack-data",
    "traitlets",
    "typing-extensions",
    "wcwidth",
]


def copy_asset(url, sha, destination, fetch):
    name = url.rsplit("/", 1)[1]
    if not re.fullmatch(r"[\w+-][\w+.\-]+", name):
        raise ValueError("Unexpected dependency filename")
    path = CACHE / name
    if path.is_symlink():
        raise ValueError("Expected a regular cache entry")
    if path.exists():
        data = path.read_bytes()
    elif fetch:
        print("Fetching", name, flush=True)
        for attempt in range(3):
            try:
                with urlopen(url, timeout=60) as response:
                    if not response.url.startswith("https://"):
                        raise ValueError("Insecure redirect for runtime dependency")
                    data = response.read(20_000_000)
                break
            except OSError:
                if attempt == 2:
                    raise
                sleep(2**attempt)
    else:
        raise FileNotFoundError(f"First use pixi run make-demo --fetch. Missing {name}")
    if hashlib.sha256(data).hexdigest() != sha:
        raise ValueError(f"Digest mismatch for {name}. Inspect the upstream version.")
    if not path.exists():
        path.write_bytes(data)
    (destination / name).write_bytes(data)


def local_settings(data):
    config = json.loads(data)
    kernel = config["jupyter-config-data"]["litePluginSettings"][KERNEL]
    if kernel["pyodideUrl"] != CDN + "pyodide.mjs" or not kernel["disablePyPIFallback"]:
        raise ValueError("Check the Pyodide source and package fallback policy")
    kernel["pyodideUrl"] = "./runtime/pyodide.mjs"
    urls = kernel["pipliteUrls"]
    urls[urls.index(index_url(wheel_index()))] = index_url(wheel_index(local=True))
    return json.dumps(config, indent=2).encode()


def local_worker(source):
    if source.count(CDN.encode()) != 1:
        raise ValueError("Review the sampling runtime URL")
    return source.replace(CDN.encode(), b"../labs/runtime/")


def stage(site, fetch):
    runtime = site / "labs/runtime"
    extras = site / "labs/extras"
    runtime.mkdir()
    for name in NOTICES:
        shutil.copyfile(ROOT / "templates/backup" / f"{name}.txt", runtime / f"{name}.txt")
    for name, digest in CORE.items():
        copy_asset(CDN + name, digest, runtime, fetch)
    lock = json.loads((runtime / "pyodide-lock.json").read_bytes())["packages"]
    for name in WHEELS:
        wheel = lock[name]
        copy_asset(CDN + wheel["file_name"], wheel["sha256"], runtime, fetch)
    for url, digest in EXTRAS.items():
        copy_asset(url, digest, extras, fetch)
    (extras / "all.json").write_bytes(wheel_index(local=True))
    settings = site / "labs/jupyter-lite.json"
    settings.write_bytes(local_settings(settings.read_bytes()))
    worker = site / "assets/sampling-worker.js"
    worker.write_bytes(local_worker(worker.read_bytes()))


def digest(data):
    return hashlib.sha256(data).hexdigest()


def inventory(folder):
    files = {}
    size = 0
    for path in folder.rglob("*"):
        if path.is_symlink():
            raise ValueError("Unexpected link in the release")
        if path.is_file():
            size += path.stat().st_size
            if size > 900_000_000 or path.stat().st_size > 90_000_000:
                raise ValueError("Review release size for Pages")
            files[path.relative_to(folder).as_posix()] = digest(path.read_bytes())
    if len({key.casefold() for key in files}) != len(files):
        raise ValueError("Case collision in the release")
    return files, size


def verify(site, expected):
    """Allow exactly three URL adjustments and the pinned runtime files."""
    original = ROOT / "_site"
    expected = dict(expected)
    for name, transform in (
        ("labs/jupyter-lite.json", local_settings),
        ("assets/sampling-worker.js", local_worker),
    ):
        expected[name] = digest(transform((original / name).read_bytes()))
    expected["labs/extras/all.json"] = digest(wheel_index(local=True))
    for name in NOTICES:
        expected[f"labs/runtime/{name}.txt"] = digest(
            (ROOT / f"templates/backup/{name}.txt").read_bytes()
        )
    for name, sha in CORE.items():
        expected["labs/runtime/" + name] = sha
    data = (site / "labs/runtime/pyodide-lock.json").read_bytes()
    if digest(data) != CORE["pyodide-lock.json"]:
        raise ValueError("Runtime lock mismatch")
    lock = json.loads(data)["packages"]
    for name in WHEELS:
        wheel = lock[name]
        expected["labs/runtime/" + wheel["file_name"]] = wheel["sha256"]
    for url, sha in EXTRAS.items():
        expected["labs/extras/" + url.rsplit("/", 1)[1]] = sha
    actual, size = inventory(site)
    if actual != expected:
        raise ValueError("Unexpected, missing or changed file in staged release")
    print(f"Verified {len(actual)} files ({size:,} bytes) for Pages and offline use.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--fetch", action="store_true", help="Download missing runtime files (~30 MiB)"
    )
    args = parser.parse_args()
    DEST.parent.mkdir(exist_ok=True)
    CACHE.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=DEST.parent) as work:
        site = Path(work) / "demo"
        expected, _ = inventory(ROOT / "_site")
        shutil.copytree(ROOT / "_site", site)
        stage(site, args.fetch)
        verify(site, expected)
        if DEST.is_symlink() or (DEST.exists() and not (DEST / "labs/runtime").is_dir()):
            raise ValueError("Move unrelated material outside the demo destination")
        if DEST.exists():
            from render import retain_numbered_outputs

            retain_numbered_outputs(".review/demo")
            shutil.rmtree(DEST)
        site.rename(DEST)
    print("Pages and offline copy ready in .review/demo.")
    print("pixi run python -m http.server 8000 --bind 127.0.0.1 --directory .review/demo")


if __name__ == "__main__":
    main()
