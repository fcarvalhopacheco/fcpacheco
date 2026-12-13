"""Give native Quarto the public project without a recursive walk of installed packages."""

import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from catalog import ROOT

WORK = ROOT / "_build"
# Only generated products that Quarto and the pre-render hook use again.
PRODUCTS = ("downloads", "labs", "_build/includes", "_build/notebooks", "_site")


def cache_files(project):
    for pattern in ("prepared-*.json", "lite*.sha256"):
        yield from (project / "_build").glob(pattern)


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
        install(project)


if __name__ == "__main__":
    from preview import remember, snapshot

    state = snapshot()
    build(state)
    remember(state)
