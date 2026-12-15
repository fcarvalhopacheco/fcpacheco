"""Derive reader notebooks and JupyterLite inputs from reviewed Quarto tutorials."""

import argparse
import ast
import hashlib
import json
import re
import shutil
import subprocess
import sys
from functools import cache
from importlib.metadata import version
from pathlib import Path
from tempfile import TemporaryDirectory

import yaml

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / "_build"
FILES = ROOT / "downloads"
LAB = BUILD / "notebooks"
LITE = ROOT / "labs"
LESSONS = ("sampling", "access", "routing", "evaluations")
MODULES = {
    "sampling": {
        "distribution": ("distribution", "logits", "repeat"),
        "grading": ("grade_response",),
    },
    "access": {"policy": ("make_database", "ticket_tool", "run_lookup")},
    "routing": {"router": ("cosine", "decision", "outbound")},
}
EXAMPLES = {
    "sampling": ("transport", "provider", "report", "experiments", "recorded"),
    "access": ("transport", "assistant", "ctd", "recorded"),
    "routing": ("transport", "ollama", "routes", "recorded"),
    "evaluations": ("transport", "tracing", "report", "recorded"),
}
CDN = "https://cdn.jsdelivr.net/pyodide/v314.0.8/full/"
EXTRAS = {
    "https://files.pythonhosted.org/packages/60/97/"
    "891a0971e1e4a8c5d2b20bbe0e524dc04548d2307fee33cdeba148fd4fc7/"
    "comm-0.2.3-py3-none-any.whl": "c615d91d75f7f04f095b30d1c1711babd43bdc6419c1be9886a85f2f4e489417",
    "https://files.pythonhosted.org/packages/af/01/"
    "dcd28874ec2754588980cba7d957322b08e1ce916373353fa9a41433a979/"
    "ipython_pygments_lexers-1.2.0-py3-none-any.whl": "6e3bff09c54a4f39050fcf99b4da5e07442831ba14cd1d1537728adf5222ad1f",
}
KERNEL = "@jupyterlite/pyodide-kernel-extension:kernel"


def wheel_index(*, local=False):
    """Pin additional IPython dependencies using JupyterLite's piplite format."""
    packages = {}
    for url, sha in EXTRAS.items():
        filename = url.rsplit("/", 1)[1]
        name, release, _ = filename.split("-", 2)
        artifact = {
            "url": "./" + filename if local else url,
            "filename": filename,
            "packagetype": "bdist_wheel",
            "digests": {"sha256": sha},
            "yanked": False,
        }
        packages[name.replace("_", "-")] = {"releases": {release: [artifact]}}
    return json.dumps(packages, indent=2).encode()


def index_url(index):
    return "./extras/all.json?sha256=" + hashlib.sha256(index).hexdigest()


LITE_CONFIG = {
    "jupyter-lite-schema-version": 0,
    "jupyter-config-data": {
        "appName": "Fernando’s Python workshops",
        # All data is in the cells. Avoid mounting a browser filesystem.
        "disabledExtensions": ["@jupyterlite/application-extension:service-worker-manager"],
        "litePluginSettings": {
            KERNEL: {
                "pyodideUrl": CDN + "pyodide.mjs",
                "disablePyPIFallback": True,
                "pipliteUrls": [index_url(wheel_index())],
            }
        },
    },
}


@cache
def reading_links():
    """Use the same bibliography for notebook links and Quarto citeproc."""
    raw = subprocess.check_output(
        ["pandoc", "-f", "bibtex", "-t", "csljson", ROOT / "references/reading.bib"]
    )
    links = {}
    for work in json.loads(raw):
        names = [a.get("family") or a["literal"] for a in work["author"]]
        author = names[0] + " et al." if len(names) > 2 else " and ".join(names)
        if work.get("issued"):
            author += ", " + str(work["issued"]["date-parts"][0][0])
        links[work["id"]] = f"([{author}]({work['URL']}))"
    return links


def markdown(text, title):
    text = re.sub(r"\A---\n.*?\n---\n", f"# {title}\n", text, flags=re.DOTALL)
    # Stable Quarto section links stay on the site. Jupyter displays IDs literally.
    text = re.sub(r"(?m)^(#{1,6} .+?) +\{#[\w-]+\}$", r"\1", text)
    text = re.sub(r"\s*\{#(?:eq|tbl|fig)-[^}]+\}", "", text)
    text = re.sub(r"@eq-(?:softmax|cosine)", "the following equation", text)
    text = text.replace("@fig-distribution", "the bar chart")
    text = re.sub(r"\[@([\w-]+)\]", lambda m: reading_links()[m[1]], text)
    text = re.sub(r"(?m)^: (.+)$", r"*\1*", text)
    return re.sub(r"\n{3,}", "\n\n", text).strip()


def modules(slug, code, header):
    """Reuse named definitions in the form and the two opt-in examples."""
    for name, exports in MODULES.get(slug, {}).items():
        source = []
        found = set()
        for cell in code:
            nodes = ast.parse(cell).body
            definitions = {}
            for node in nodes:
                if isinstance(node, ast.FunctionDef):
                    definitions[node.name] = node
                elif isinstance(node, ast.Assign):
                    for target in node.targets:
                        if isinstance(target, ast.Name):
                            definitions[target.id] = node
            wanted = definitions.keys() & set(exports)
            if wanted:
                for node in nodes:
                    if isinstance(node, (ast.Import, ast.ImportFrom)) or any(
                        node is definitions[key] for key in wanted
                    ):
                        source.append(ast.get_source_segment(cell, node))
                found.update(wanted)
        if set(exports) != found:
            raise ValueError(f"Missing definitions for {name}")
        (FILES / f"{name}.py").write_text(header + "\n\n".join(source) + "\n")


def convert(slug):
    import nbformat

    source = ROOT / "tutorials" / slug / "index.qmd"
    text = source.read_text()
    meta = yaml.safe_load(text.split("---\n", 2)[1])
    if meta["lesson"] != slug or meta.get("draft") or meta["status"] != "reviewed":
        raise ValueError(f"Unreviewed lesson {slug}")
    name = f"{slug}.ipynb"
    # Keep the release instructions and the in-page form outside notebooks.
    clean = re.sub(r"<!-- web-only -->.*?<!-- /web-only -->", "", text, flags=re.DOTALL)
    digest = hashlib.sha256(clean.encode() + (ROOT / "pixi.lock").read_bytes()).hexdigest()
    folder = BUILD / "converted" / digest
    folder.mkdir(parents=True, exist_ok=True)
    raw = folder / name
    signature = folder / f"{slug}.sha256"
    if raw.is_symlink() or signature.is_symlink():
        raise ValueError("Unexpected link in notebook cache")
    if not (
        raw.exists()
        and signature.exists()
        and signature.read_text() == hashlib.sha256(raw.read_bytes()).hexdigest()
    ):
        src = folder / f"{slug}.qmd"
        src.write_text(clean)
        subprocess.run(
            ["quarto", "convert", src.name, "-o", name, "--quiet"],
            cwd=folder,
            check=True,
        )
        signature.write_text(hashlib.sha256(raw.read_bytes()).hexdigest(), encoding="utf-8")
    notebook = nbformat.read(raw, as_version=4)
    notebook.nbformat_minor = nbformat.current_nbformat_minor
    notebook.metadata = nbformat.from_dict(
        {
            "authors": [{"name": meta["author"]}],
            "portfolio": {
                "id": meta["content-id"],
                "source": source.relative_to(ROOT).as_posix(),
                "modified": meta["date-modified"],
                "rights": meta["rights"],
                "execution": meta["execution"],
            },
            "kernelspec": {
                "name": "python3",
                "display_name": "Python 3",
                "language": "python",
            },
        }
    )
    code = []
    cells = []
    for cell in notebook.cells:
        if cell.cell_type == "code":
            if "#| label: verify-environment" in cell.source:
                continue
            clean = re.sub(r"(?m)^#\|.*\n?", "", cell.source).strip()
            code.append(clean)
            cell = nbformat.v4.new_code_cell(clean)
        elif cell.cell_type == "markdown":
            clean = markdown(cell.source, meta["title"])
            if not clean:
                continue
            cell = nbformat.v4.new_markdown_cell(clean)
        else:
            raise ValueError(f"Unreviewed cell type {cell.cell_type}")
        cell.id = f"{slug}-{len(cells):02}"
        cells.append(cell)
    if not code:
        raise ValueError(f"No code in {source}")
    credit = f"{meta['author']} · {meta['rights']} · {meta['date-modified']}"
    header = f"# {credit}\n# Derived from {source.relative_to(ROOT).as_posix()}\n\n"
    modules(slug, code, header)
    notebook.cells = cells
    from metadata import BASE

    note = (
        f"[Return to the tutorial]({BASE}tutorials/{slug}/) · "
        f"[Notebook help]({BASE}getting-started/notebooks.html)\n\n"
        "Wait for Python to become idle, then run cells in order with **Shift+Enter**. "
        "Edit inputs and rerun the cells below them. "
        "JupyterLite saves edits in this browser. Download your copy to keep it. "
        "Use only the sample data and keep keys and private information out of this notebook."
    )
    if cells[0].cell_type != "markdown" or not cells[0].source.startswith("# "):
        raise ValueError("Notebook needs a title")
    title, _, introduction = cells[0].source.partition("\n")
    cells[0].source = f"{title}\n\n{note}\n\n{introduction.strip()}"
    if meta.get("course") == "ics601":
        credit += "\n\nTeaching exercise informed by Ethan Chung’s ICS 601 materials."
    cells[0].source += "\n\n" + credit
    nbformat.validate(notebook)
    nbformat.write(notebook, FILES / name)
    (FILES / f"{slug}.py").write_text(header + "\n\n\n".join(code) + "\n")
    shutil.copyfile(source, FILES / f"{slug}.qmd")
    notebook.metadata.kernelspec.update(name="python", display_name="Python (Pyodide)")
    nbformat.write(notebook, LAB / name)


def execute():
    import nbformat
    from nbclient import NotebookClient

    target = BUILD / "executed"
    target.mkdir(exist_ok=True)
    for slug in LESSONS:
        name = f"{slug}.ipynb"
        nb = nbformat.read(FILES / name, as_version=4)
        nb.cells.insert(
            0,
            nbformat.v4.new_code_cell(
                f"import sys\nassert sys.prefix == {sys.prefix!r}, sys.prefix"
            ),
        )
        NotebookClient(nb, timeout=90, kernel_name="python3", allow_errors=False).execute(
            cwd=target
        )
        nb.cells.pop(0)
        if slug == "sampling":
            assert any(
                "image/png" in o.get("data", {}) for c in nb.cells for o in c.get("outputs", [])
            )
        nbformat.write(nb, target / name)
        total = sum(c.cell_type == "code" for c in nb.cells)
        print(f"{slug}: executed {total} code cells with {sys.executable}", flush=True)


def lite_digest(folder):
    """Check the contents as well as the inputs of a cached JupyterLite build."""
    digest = hashlib.sha256()
    for file in sorted(folder.rglob("*")):
        if file.is_symlink():
            raise ValueError(f"Unexpected link in JupyterLite: {file}")
        if file.is_file():
            digest.update(file.relative_to(folder).as_posix().encode() + b"\0")
            digest.update(hashlib.sha256(file.read_bytes()).digest())
    return digest.hexdigest()


def check_lite(folder):
    """A stale doit database once suppressed the settings merge on a rebuild."""
    actual = json.loads((folder / "jupyter-lite.json").read_bytes())["jupyter-config-data"]
    expected = LITE_CONFIG["jupyter-config-data"]
    config = actual.get("litePluginSettings", {}).get(KERNEL, {})
    if (
        not set(expected["disabledExtensions"]) <= set(actual.get("disabledExtensions", []))
        or config.get("disablePyPIFallback") is not True
        or config.get("pyodideUrl") != CDN + "pyodide.mjs"
        or index_url(wheel_index()) not in config.get("pipliteUrls", [])
        or (folder / "extras/all.json").read_bytes() != wheel_index()
    ):
        raise ValueError("JupyterLite did not apply the reviewed runtime settings")
    for notebook in LAB.glob("*.ipynb"):
        if (folder / "files" / notebook.name).read_bytes() != notebook.read_bytes():
            raise ValueError(f"JupyterLite copy out of date for {notebook.name}")


def build_lite():
    from html import escape

    from metadata import BASE

    config_text = json.dumps(LITE_CONFIG)
    digest = hashlib.sha256(config_text.encode())
    digest.update(Path(__file__).read_bytes())
    digest.update(BASE.encode("utf-8"))
    toolbar = ROOT / "assets/notebook.css"
    status = ROOT / "assets/notebook.js"
    digest.update(toolbar.read_bytes())
    digest.update(status.read_bytes())
    for package in ("jupyterlite-core", "jupyterlite-pyodide-kernel"):
        digest.update(version(package).encode())
    for file in sorted(LAB.glob("*.ipynb")):
        digest.update(file.read_bytes())
    stamp = BUILD / "lite.sha256"
    integrity = BUILD / "lite-files.sha256"
    if LITE.is_symlink():
        raise ValueError("Unexpected JupyterLite directory link")
    if LITE.exists() and integrity.exists():
        if lite_digest(LITE) != integrity.read_text():
            raise ValueError("Generated labs changed. Move that directory aside and rebuild.")
        if stamp.exists() and stamp.read_text() == digest.hexdigest():
            check_lite(LITE)
            return
    if LITE.exists() and not (LITE / "jupyter-lite.json").is_file():
        raise ValueError("Expected a generated JupyterLite directory")
    # The builder caches which tasks ran in its working directory. A new output
    # tree must also start with a new task database or the settings can be lost.
    with TemporaryDirectory(dir=BUILD) as tmp:
        config = Path(tmp) / "source"
        config.mkdir()
        target = Path(tmp) / "labs"
        (config / "jupyter-lite.json").write_text(config_text, encoding="utf-8")
        subprocess.run(
            [
                "jupyter",
                "lite",
                "build",
                "--no-sourcemaps",
                "--contents",
                LAB,
                "--output-dir",
                target,
            ],
            cwd=config,
            check=True,
        )
        extras = target / "extras"
        extras.mkdir()
        (extras / "all.json").write_bytes(wheel_index())
        for app in ("lab", "notebooks"):
            assert (target / app / "index.html").exists()
        # The mobile editor wraps the trust label into a fixed-height menubar.
        # Preserve the native controls and status, including for keyboard users.
        editor = target / "notebooks/index.html"
        html = editor.read_text(encoding="utf-8")
        if html.count("</head>") != 1:
            raise ValueError("Inspect the updated JupyterLite editor layout")
        editor.write_text(
            html.replace(
                "</head>",
                '<link rel="stylesheet" href="notebook.css">\n'
                f'<script src="notebook.js" data-site="{escape(BASE)}" defer></script>\n</head>',
            ),
            encoding="utf-8",
        )
        shutil.copyfile(toolbar, editor.with_name("notebook.css"))
        shutil.copyfile(status, editor.with_name("notebook.js"))
        check_lite(target)
        if LITE.exists():
            shutil.rmtree(LITE)
        target.rename(LITE)
    integrity.write_text(lite_digest(LITE))
    stamp.write_text(digest.hexdigest())


def generate():
    FILES.mkdir(parents=True, exist_ok=True)
    if LAB.exists():
        if LAB.is_symlink() or any(
            p.suffix != ".ipynb" or p.is_symlink() for p in LAB.iterdir()
        ):
            raise ValueError("Unexpected files in generated notebook directory")
        shutil.rmtree(LAB)
    LAB.mkdir(parents=True)
    for slug in LESSONS:
        convert(slug)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--execute", action="store_true")
    args = parser.parse_args()
    generate()
    execute() if args.execute else build_lite()


if __name__ == "__main__":
    main()
