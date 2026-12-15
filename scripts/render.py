"""Give native Quarto the public project without a recursive walk of installed packages."""

import os
import re
import shutil
import subprocess
import tempfile
from pathlib import Path

from catalog import ROOT

WORK = ROOT / "_build"
# Only generated products that Quarto and the pre-render hook use again.
PRODUCTS = ("downloads", "labs", "_build/includes", "_build/notebooks", "_site")

# Quarto's document-ready handlers need these libraries in order, before
# DOMContentLoaded. They do not need to stop the HTML parser. Keep listings,
# the early theme switch, navigation, modules and authored scripts untouched.
DEFERRED = (
    "clipboard/clipboard.min.js",
    "quarto-search/autocomplete.umd.js",
    "quarto-search/fuse.min.js",
    "quarto-search/quarto-search.js",
    "quarto-html/popper.min.js",
    "quarto-html/tippy.umd.min.js",
    "quarto-html/anchor.min.js",
    "bootstrap/bootstrap.min.js",
)


def defer_libraries(site, inputs):
    """Add a loading hint to exact pinned Quarto tags in document heads only."""
    for name in inputs:
        if not name.endswith(".qmd"):
            continue
        path = Path(name).with_suffix(".html")
        page = site / path
        if not page.is_file():  # Drafts have no output.
            continue
        if page.resolve() != page:
            raise ValueError(f"Unexpected link in rendered pages: {path}")
        head, end, body = page.read_bytes().partition(b"</head>")
        original = head
        prefix = "../" * (len(path.parts) - 1) + "site_libs/"
        for library in DEFERRED:
            tag = f'<script src="{prefix}{library}"></script>'.encode()
            head = head.replace(tag, tag.replace(b"<script ", b"<script defer "))
        if end and original != head:
            page.write_bytes(head + end + body)


def cache_files(project):
    # File providers can leave numbered, remote-only copies beside a valid stamp.
    # Never hydrate a duplicate or swap it into an incremental build.
    for path in sorted((project / "_build").iterdir()):
        if re.fullmatch(r"prepared-[a-z0-9-]+\.json|lite(?:-files)?\.sha256", path.name):
            yield path


def retain_numbered_outputs(*folders):
    """Preserve file-provider siblings before touching replaceable build products.

    A generated 'index 2.html' beside 'index.html' may be a remote-only placeholder.
    Rename it without reading it. Never infer that a lone numbered file is a copy.
    This operation is restricted to known output roots and cannot touch source.
    """
    allowed = {*PRODUCTS, "_build/quarto-cache", ".review/demo"}
    storage = ROOT / ".local"
    saved = None
    count = 0
    for name in folders:
        tree = ROOT / name
        if name not in allowed or tree.resolve() != tree:
            raise ValueError("Expected a generated output directory")
        if not tree.is_dir():
            continue
        for directory, subdirs, files in os.walk(tree):
            folder = Path(directory)
            names = set(subdirs + files)
            for leaf in sorted(names):
                original = re.sub(r" (?:[2-9]|[1-9][0-9]+)(?=\.[^.]+$|$)", "", leaf)
                if original == leaf or original not in names:
                    continue
                copy, peer = folder / leaf, folder / original
                if copy.is_symlink() or peer.is_symlink() or copy.is_dir() != peer.is_dir():
                    raise ValueError(
                        "Review a linked or inconsistent duplicate in generated files"
                    )
                if saved is None:
                    if storage.resolve() != storage:
                        raise ValueError("Expected local storage inside the repository")
                    storage.mkdir(exist_ok=True)
                    saved = Path(tempfile.mkdtemp(dir=storage, prefix="retained-outputs-"))
                target = saved / copy.relative_to(ROOT)
                target.parent.mkdir(exist_ok=True, parents=True)
                copy.rename(target)
                count += 1
                if leaf in subdirs:
                    subdirs.remove(leaf)
    if saved:
        print(
            f"Retained {count} numbered build copies in {saved.relative_to(ROOT)}", flush=True
        )
    return saved


def copy_project(project, state, incremental):
    # The input manifest comes from the same source list as the download.
    for name in state:
        source = ROOT / name
        target = project / name
        if (
            source.resolve() != source
            or not source.is_relative_to(ROOT)
            or Path(name).is_absolute()
        ):
            raise ValueError(f"Unexpected source path {name}")
        target.parent.mkdir(exist_ok=True, parents=True)
        shutil.copy2(source, target)
    if incremental:
        for name in PRODUCTS:
            # Never dereference links left in a generated directory.
            shutil.copytree(ROOT / name, project / name, symlinks=True)
        for path in cache_files(ROOT):
            shutil.copy2(path, project / "_build", follow_symlinks=False)
        if (WORK / "quarto-cache").is_dir():
            shutil.copytree(WORK / "quarto-cache", project / ".quarto", symlinks=True)
        if any(p.is_symlink() for p in project.rglob("*")):
            raise ValueError("Unexpected link in a cached render")


def install(project):
    # Swap complete directories only after Quarto, its hooks and input checks
    # succeed. A failed edit leaves the last good website available.
    swaps = [(project / path, ROOT / path) for path in PRODUCTS]
    swaps.append((project / ".quarto", WORK / "quarto-cache"))
    swaps.extend((file, WORK / file.name) for file in cache_files(project))
    if any(not new.exists() or old.is_symlink() for new, old in swaps):
        raise ValueError("Missing render output or unexpected destination link")
    installed = []
    try:
        for index, (new, old) in enumerate(swaps):
            backup = project / f"retired-{index}"
            if old.exists():
                old.rename(backup)
            installed.append((new, old, backup))
            new.replace(old)
    except OSError:
        for new, old, backup in reversed(installed):
            if old.exists():
                old.rename(new)
            if backup.exists():
                backup.rename(old)
        raise


def build(state, pages=None):
    from lessons import LITE, lite_digest
    from prepare import guard_downloads
    from preview import snapshot

    retain_numbered_outputs(*PRODUCTS, "_build/quarto-cache")
    guard_downloads()
    WORK.mkdir(exist_ok=True)
    if (
        WORK.is_symlink()
        or any((ROOT / name).is_symlink() for name in PRODUCTS)
        or (WORK / "quarto-cache").is_symlink()
    ):
        raise ValueError("Unexpected linked output directory")
    if LITE.exists():
        digest = WORK / "lite-files.sha256"
        if LITE.is_symlink() or not digest.exists() or lite_digest(LITE) != digest.read_text():
            raise ValueError("Move modified generated labs aside before rendering")
    if pages and not all((ROOT / name).is_dir() for name in PRODUCTS):
        pages = None
    with tempfile.TemporaryDirectory(prefix="quarto-", dir=WORK) as folder:
        project = Path(folder)
        copy_project(project, state, bool(pages))
        command = ["quarto", "render"]
        if pages:
            command.extend([*pages, "--no-clean"])
        subprocess.run(
            command, cwd=project, env={**os.environ, "PORTFOLIO_PREVIEW": "1"}, check=True
        )
        if state != snapshot():
            raise ValueError("Inputs changed during the render. Retrying the latest edit.")
        defer_libraries(project / "_site", state)
        install(project)


if __name__ == "__main__":
    from preview import remember, snapshot

    state = snapshot()
    build(state)
    remember(state)
