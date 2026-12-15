"""Guard the public downloads and local edit loop against drift."""

import hashlib
import json
import os
import subprocess
import sys
from functools import partial
from http.client import HTTPResponse
from http.server import ThreadingHTTPServer
from pathlib import Path
from zipfile import ZipFile

import pytest
from browser.http_pair import connection

import bundles
import lessons
import prepare
import preview
import render


def test_keep_numbered_generated_siblings_without_reading_them(tmp_path, monkeypatch):
    monkeypatch.setattr(render, "ROOT", tmp_path)
    site = tmp_path / "_site"
    site.mkdir()
    for name in ("index.html", "index 2.html", "LICENSE", "LICENSE 12", "original 2.bib"):
        (site / name).write_text(name)
    for name in ("assets", "assets 3"):
        (site / name).mkdir()
        (site / name / "art.svg").write_text(name)
    with monkeypatch.context() as patch:
        patch.setattr(Path, "read_bytes", lambda p: pytest.fail("do not hydrate a placeholder"))
        saved = render.retain_numbered_outputs("_site")
    assert (site / "index.html").read_text() == "index.html"
    assert (site / "original 2.bib").exists()
    assert (saved / "_site/index 2.html").read_text() == "index 2.html"
    assert (saved / "_site/LICENSE 12").is_file()
    assert (saved / "_site/assets 3/art.svg").read_text() == "assets 3"
    assert render.retain_numbered_outputs("_site") is None
    with pytest.raises(ValueError):
        render.retain_numbered_outputs("records")
    (site / "index 3.html").symlink_to(tmp_path / "outside")
    with pytest.raises(ValueError):
        render.retain_numbered_outputs("_site")


def test_only_canonical_preparation_stamps_are_copied(tmp_path):
    stamps = tmp_path / "_build"
    stamps.mkdir()
    expected = {"prepared-field-scenes.json", "lite.sha256", "lite-files.sha256"}
    duplicates = {"prepared-field-scenes 2.json", "lite 3.sha256", "lite-old.sha256"}
    for name in expected | duplicates:
        (stamps / name).touch()
    assert {p.name for p in render.cache_files(tmp_path)} == expected
    assert all((stamps / name).exists() for name in duplicates)


def test_loading_hints_only_affect_expected_head_scripts(tmp_path):
    path = tmp_path / "topic/index.html"
    path.parent.mkdir()
    library = b'<script src="../site_libs/quarto-search/fuse.min.js"></script>'
    authored = b'<script src="my-script.js"></script>'
    body = b"</head><body>" + library + b"</body>"
    path.write_bytes(b"<head>" + library + authored + body)
    for _ in range(2):
        render.defer_libraries(tmp_path, ["topic/index.qmd", "draft.qmd", "records/tags.yml"])
        assert path.read_bytes() == (
            b"<head>" + library.replace(b"<script ", b"<script defer ") + authored + body
        )


def test_cache_rebuilds_for_changed_source_and_missing_or_edited_output(tmp_path, monkeypatch):
    monkeypatch.delenv("QUARTO_PROJECT_RENDER_ALL", raising=False)
    monkeypatch.setattr(prepare, "ROOT", tmp_path)
    (tmp_path / "_build").mkdir()
    (tmp_path / "scripts").mkdir()
    for name in ("pixi.lock", "scripts/prepare.py", "test.txt"):
        (tmp_path / name).write_bytes(b"1")
    out = tmp_path / "artifact"
    calls = []

    def action():
        calls.append(1)
        out.write_bytes((tmp_path / "test.txt").read_bytes())

    def stage():
        prepare.stage("test", ["test.txt"], [out], action)

    stage()
    stage()
    assert len(calls) == 1
    out.write_bytes(b"old")
    stage()
    assert out.read_bytes() == b"1"
    out.unlink()
    stage()
    (tmp_path / "test.txt").write_bytes(b"2")
    stage()
    assert len(calls) == 4 and out.read_bytes() == b"2"
    monkeypatch.setenv("QUARTO_PROJECT_RENDER_ALL", "1")
    stage()
    assert len(calls) == 5


def test_selective_render_and_restore():
    state = preview.snapshot()
    assert preview.targets(state, state) == []
    assert set(state) == {
        p.relative_to(prepare.ROOT).as_posix() for p in prepare.source_files()
    } | {p.relative_to(prepare.ROOT).as_posix() for p in prepare.metadata.documents()}
    assert preview.targets({}, state) is None
    for key in ("index.qmd", "blog/my-first-post/index.qmd", "tutorials/sampling/index.qmd"):
        changed = {**state, key: ["changed", state[key][1]]}
        assert preview.targets(state, changed) == [key]
        changed[key] = ["changed", "new title"]
        assert preview.targets(state, changed) is None
    for key in ("pixi.lock", "styles/site.scss", "_quarto.yml"):
        assert preview.targets(state, {**state, key: ["changed", ""]}) is None
    assert preview.targets(state, {**state, "extra.qmd": ["new", ""]}) is None


def test_preview_navigation_is_static(tmp_path, monkeypatch):
    def unexpected_render(*args, **kwargs):
        pytest.fail("An HTTP request started a render")

    monkeypatch.setattr(preview, "render", unexpected_render)
    root = tmp_path / "site"
    root.mkdir()
    for path in ("index.html", "tutorials/sampling/index.html", "cv/index.html"):
        target = root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes((preview.SITE / path).read_bytes())
    (root / ".hidden").write_text("hidden")
    (root / "linked").symlink_to(root / ".hidden")
    (root / "empty").mkdir()
    handler = partial(preview.StaticSite, directory=str(root))
    with ThreadingHTTPServer(("127.0.0.1", 0), handler, bind_and_activate=False) as server:
        server.server_name, server.server_port = "localhost", 0
        for url in (
            "/",
            "/cv/",
            "/",
            "/tutorials/sampling/",
            "/",
            "/cv/",
            "/.hidden",
            "/linked",
            "/empty/",
            "/%2E%2E/.hidden",
        ):
            with connection(server) as client:
                client.sendall(f"GET {url} HTTP/1.0\r\nHost: localhost\r\n\r\n".encode())
                response = HTTPResponse(client)
                response.begin()
                content = response.read()
                if url in ("/", "/cv/", "/tutorials/sampling/"):
                    assert response.status == 200
                    assert content == (root / url.lstrip("/") / "index.html").read_bytes()
                else:
                    assert response.status == 404


def test_preview_rejects_tampering(tmp_path, monkeypatch):
    monkeypatch.setattr(preview, "SITE", tmp_path)
    monkeypatch.setattr(preview, "STATE", tmp_path.parent / "preview.json")
    (tmp_path / "index.html").write_bytes(b"hello")
    preview.remember({"home": "hello"})
    assert preview.previous() == {"home": "hello"}
    (tmp_path / "index.html").write_bytes(b"changed")
    assert preview.previous() == {}


@pytest.mark.parametrize("lesson", lessons.LESSONS)
def test_standalone_download(tmp_path, lesson):
    """Read the same ZIP a visitor would get, without importing the site."""
    folder = tmp_path / lesson
    with ZipFile(Path("_site/downloads") / f"{lesson}.zip") as package:
        expected = {f"{lesson}/{key}": data for key, data in bundles.members(lesson)}
        assert sorted(package.namelist()) == sorted(expected)
        for key, data in expected.items():
            assert package.read(key) == data
        package.extractall(tmp_path)
    assert "@SLUG@" not in (folder / "README.md").read_text(encoding="utf-8")
    assert (folder / "pixi.lock").is_file()
    result = subprocess.run(
        [sys.executable, "-I", f"downloads/{lesson}.py"],
        cwd=folder,
        check=True,
        text=True,
        capture_output=True,
        timeout=90,
        env={**os.environ, "MPLBACKEND": "Agg"},
    )
    assert bundles.RESULT[lesson] in result.stdout
    replay = subprocess.run(
        [sys.executable, "-I", "examples/recorded.py", "--inspect", "--lesson", lesson],
        cwd=folder,
        check=True,
        text=True,
        capture_output=True,
        timeout=15,
    )
    assert "libllama" in replay.stdout
    for name in lessons.EXAMPLES[lesson]:
        if name in {"ctd", "routes", "experiments", "tracing"}:
            subprocess.run(
                [sys.executable, f"examples/{name}.py", "--help"],
                cwd=folder,
                check=True,
                capture_output=True,
                timeout=15,
            )


def test_only_reviewed_inputs():
    for file in prepare.source_files():
        assert file.is_file()
        assert file == file.resolve()
        assert not (set(file.relative_to(prepare.ROOT).parts) & {".private", ".review", "docs"})
    assert not any(file.suffix == ".ipynb" for file in prepare.source_files())


def test_staged_notebooks_have_no_executed_output():
    for slug in lessons.LESSONS:
        file = f"{slug}.ipynb"
        for directory in ("downloads", "labs/files"):
            artifact = Path("_site") / directory / file
            local = Path(directory) / file
            assert (
                hashlib.sha256(artifact.read_bytes()).digest()
                == hashlib.sha256(local.read_bytes()).digest()
            )
            cells = json.loads(artifact.read_bytes())["cells"]
            assert not any(c.get("outputs") or c.get("execution_count") for c in cells)


def test_forecast_package_is_self_contained(tmp_path):
    slug = bundles.FORECAST
    with ZipFile(Path("_site/downloads") / (slug + ".zip")) as package:
        names = {f"{slug}/{Path(p).name}" for p in bundles.FORECAST_FILES}
        assert set(package.namelist()) == names
        assert len(package.namelist()) == len(names)
        assert package.testzip() is None
        package.extractall(tmp_path)

    def run(*commands):
        return subprocess.run(
            [sys.executable, "-B", "-E", "-S", *commands],
            cwd=tmp_path / slug,
            check=True,
            capture_output=True,
            text=True,
            timeout=25,
        )

    result = json.loads(run("verify.py", "--json").stdout)
    assert result["waves"]["result"] == "withheld"
    assert result["currents"]["case"] == "synthetic"
    assert result["currents"]["metrics"]["vector_rmse_m_s"] == pytest.approx(0.013**0.5)
    assert "OK" in run("test_verification.py").stderr


def test_public_notebook_must_match_download():
    from public_check import compare_notebooks

    for slug in lessons.LESSONS:
        name = slug + ".ipynb"
        download = (Path("_site/downloads") / name).read_bytes()
        installed = (Path("_site/labs/files") / name).read_bytes()
        compare_notebooks(slug, download, installed)
        changed = json.loads(installed)
        changed["cells"][0]["source"] = ["Different lesson"]
        with pytest.raises(ValueError, match="Stale browser notebook"):
            compare_notebooks(slug, download, json.dumps(changed))
        with pytest.raises(ValueError, match="Wrong kernel"):
            compare_notebooks(slug, download, download)


def test_public_scripts_require_release_bytes(monkeypatch):
    import presentation
    import public_check

    stale = set()

    def read_file(path, *, types):
        if path in stale:
            return b"// older release"
        data = (Path("_site") / path).read_bytes()
        return presentation.local_worker(data) if path.endswith("sampling-worker.js") else data

    monkeypatch.setattr(public_check, "fetch", read_file)
    public_check.check_scripts()
    for name in (
        "labs/notebooks/notebook.js",
        "assets/sampling-worker.js",
        "assets/evaluation.js",
    ):
        stale.add(name)
        with pytest.raises(ValueError, match="Stale public script"):
            public_check.check_scripts()
        stale.clear()


def test_public_review_routes_require_a_real_404(monkeypatch):
    from urllib.error import HTTPError

    import public_check

    def missing(path):
        raise HTTPError(public_check.DEPLOYMENT + path, 404, "Not Found", {}, None)

    monkeypatch.setattr(public_check, "fetch", missing)
    public_check.check_boundaries()
    monkeypatch.setattr(public_check, "fetch", lambda path: b"review")
    with pytest.raises(ValueError, match="Unexpected public review route"):
        public_check.check_boundaries()
