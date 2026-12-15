"""Render on edits. HTTP requests only read the finished Quarto website."""

import argparse
import hashlib
import json
import re
import subprocess
import threading
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

import yaml

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "_site"
STATE = ROOT / "_build/preview.json"


def inputs():
    """Never walk the checkout, environments, notebook output or review folders."""
    from prepare import project_files

    paths = project_files()
    config = yaml.safe_load((ROOT / "_quarto.yml").read_text(encoding="utf-8"))
    for entry in config["project"]["render"]:
        path = ROOT / entry.strip("/")
        if path.is_dir():
            for item in path.rglob("*"):
                if item.is_symlink():
                    raise ValueError(f"Unexpected linked document {item.name}")
                if any(name.startswith((".", "_")) for name in item.relative_to(path).parts):
                    continue
                if item.suffix.lower() in {".ipynb", ".rmd", ".md", ".markdown"}:
                    raise ValueError(f"Unexpected document in a render root: {item.name}")
                if item.suffix == ".qmd":
                    paths.add(item)
        else:
            paths.add(path)
    return sorted(paths)


def snapshot(cache=None):
    # Retain a separate front matter hash. Title, date, aliases and tags can
    # affect many other pages even if this is the only source that was edited.
    state = {}
    for path in inputs():
        name = path.relative_to(ROOT).as_posix()
        if path.is_symlink() or not path.resolve().is_relative_to(ROOT):
            raise ValueError(f"Unexpected link in preview inputs: {name}")
        stat = path.stat()
        key = (stat.st_ino, stat.st_size, stat.st_mtime_ns, stat.st_ctime_ns)
        if cache is not None and name in cache and cache[name][0] == key:
            state[name] = cache[name][1]
            continue
        data = path.read_bytes()
        header = (
            data.replace(b"\r\n", b"\n").split(b"---\n", 2)[1:2]
            if name.endswith(".qmd")
            else []
        )
        state[name] = [
            hashlib.sha256(data).hexdigest(),
            hashlib.sha256(b"".join(header)).hexdigest(),
        ]
        if cache is not None:
            cache[name] = key, state[name]
    return state


def output_state():
    if SITE.is_symlink() or not (SITE / "index.html").is_file():
        return None
    digest = hashlib.sha256()
    for file in sorted(SITE.rglob("*")):
        if file.is_symlink():
            raise ValueError("Unexpected link in the website output")
        if file.is_file():
            digest.update(file.relative_to(SITE).as_posix().encode() + b"\0")
            digest.update(hashlib.sha256(file.read_bytes()).digest())
    return digest.hexdigest()


def remember(state):
    digest = output_state()
    if not digest:
        raise ValueError("Quarto did not produce a home page in _site")
    temp = STATE.with_suffix(".tmp")
    temp.write_text(json.dumps({"inputs": state, "output": digest}), encoding="utf-8")
    temp.replace(STATE)


def previous():
    try:
        record = json.loads(STATE.read_text(encoding="utf-8"))
        if record["output"] and record["output"] == output_state():
            return record["inputs"]
    except (FileNotFoundError, KeyError, json.JSONDecodeError):
        pass
    return {}


def targets(old, new):
    """Return None for a full render, [] for no work or a list of Quarto inputs."""
    if not old or new.keys() != old.keys():
        return None
    changed = {p for p in new if old[p] != new[p]}
    pages = set()
    for name in changed:
        if name.endswith(".qmd") and old[name][1] == new[name][1]:
            pages.add(name)
        elif name in {"records/career.yml", "templates/career.typ"}:
            pages.add("cv/index.qmd")
            if name == "records/career.yml":
                file = ROOT / "_build/includes/documents.json"
                if not file.is_file():
                    return None
                prior = json.loads(file.read_bytes())
                record = yaml.safe_load((ROOT / name).read_text(encoding="utf-8"))
                if (
                    prior["basics"] != record["basics"]
                    or prior["selection"] != record["selection"]
                ):
                    pages.update(("index.qmd", "about.qmd"))
        elif name == "records/publications.yml":
            # Include citations, the project links and the selected output lists.
            pages.update(("cv/index.qmd", "index.qmd", "publications/index.qmd"))
            file = SITE / "downloads/publications.json"
            if not file.is_file():
                return None
            prior = {r["id"]: r for r in json.loads(file.read_bytes())}
            after = {
                r["id"]: r for r in yaml.safe_load((ROOT / name).read_text(encoding="utf-8"))
            }
            ids = {k for k in prior.keys() | after.keys() if prior.get(k) != after.get(k)}
            # Removing a link changes the old project just as adding it changes the new one.
            for key in ids:
                for record in (prior.get(key, {}), after.get(key, {})):
                    for project in record.get("projects", []):
                        page = f"projects/{project}/index.qmd"
                        if page not in new:
                            return None
                        pages.add(page)
                    if record.get("cruise", "").startswith("HOT-"):
                        pages.add("projects/hot/index.qmd")
            for path in (ROOT / p for p in new if p.endswith(".qmd")):
                text = path.read_text(encoding="utf-8")
                meta = yaml.safe_load(text.split("---\n", 2)[1])
                citations = set(re.findall(r"@([a-zA-Z0-9_-]+)", text))
                if not meta.get("draft") and ids.intersection(citations):
                    pages.add(path.relative_to(ROOT).as_posix())
        else:
            return None
    return sorted(pages)


def render(old, new):
    pages = targets(old, new)
    if pages == []:
        return
    from render import build

    print("Rendering", ", ".join(pages or ["the website"]), flush=True)
    build(new, pages)
    remember(new)
    print("Updated. Refresh your browser.", flush=True)


class StaticSite(SimpleHTTPRequestHandler):
    """Do not serve listings, links to the source tree, or private folders."""

    def list_directory(self, path):
        self.send_error(404)
        return None

    def send_head(self):
        root = Path(self.directory)
        parts = unquote(urlsplit(self.path).path).split("/")
        if any(part.startswith(".") and part != ".nojekyll" for part in parts):
            self.send_error(404)
            return None
        file = Path(self.translate_path(self.path))
        if file.is_dir():
            file /= "index.html"
        if (
            root.is_symlink()
            or file.resolve() != file
            or not file.is_relative_to(root)
            or not file.is_file()
        ):
            self.send_error(404)
            return None
        return super().send_head()

    def log_message(self, fmt, *args):
        if len(args) > 1 and str(args[1]).startswith(("4", "5")):
            super().log_message(fmt, *args)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=0, help="By default, use a free local port")
    args = parser.parse_args()
    if not 0 <= args.port <= 65535:
        parser.error("Choose a port between 0 and 65535.")
    from render import retain_numbered_outputs

    retain_numbered_outputs("_site")
    cache = {}
    current = snapshot(cache)
    render(previous(), current)
    if not (SITE / "index.html").is_file() or SITE.is_symlink():
        raise SystemExit("Preview requires a successful Quarto render in _site.")
    handler = partial(StaticSite, directory=str(SITE))
    try:
        listener = ThreadingHTTPServer(("127.0.0.1", args.port), handler)
    except OSError as error:
        raise SystemExit(
            f"Unable to open the local preview port ({error}). The files remain in _site."
        ) from error
    with listener as server:
        print(f"Browse at http://127.0.0.1:{server.server_port}/", flush=True)
        print("Watching source files. Press Control+C to stop.", flush=True)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        stop = threading.Event()
        attempted = current
        try:
            while not stop.wait(1):
                try:
                    new = snapshot(cache)
                    if new != attempted:
                        attempted = new
                        render(current, new)
                        current = new
                except (
                    OSError,
                    ValueError,
                    KeyError,
                    TypeError,
                    subprocess.CalledProcessError,
                    yaml.YAMLError,
                ) as e:
                    print(f"Preview update failed. Save a correction to retry. {e}", flush=True)
                    current = {}
        except KeyboardInterrupt:
            pass
        finally:
            server.shutdown()


if __name__ == "__main__":
    main()
