"""Offline link and route checks for a rendered Quarto project, including aliases."""

import json
import re
from pathlib import Path
from urllib.parse import parse_qs, unquote, urljoin, urlsplit
from xml.etree import ElementTree

import yaml
from bs4 import BeautifulSoup

from catalog import ROOT
from metadata import BASE, documents, frontmatter

SITE = ROOT / "_site"
PREFIX = urlsplit(BASE)
REDIRECT = re.compile(r"var redirects = ({[^\n]+});")
CSS_URL = re.compile(r"""url\(\s*['"]?([^)'"\s]+)""")


def destination(source, link):
    """Resolve like a reader at the repository URL. Reject escapes from its path."""
    url = urlsplit(urljoin(BASE + source, link))
    if url.scheme not in ("https", "http", "mailto", "tel", "data"):
        raise ValueError(f"unexpected scheme {url.scheme}")
    if url.netloc != PREFIX.netloc:
        return None
    path = unquote(url.path)
    if not path.startswith(PREFIX.path):
        raise ValueError("escapes the project path")
    path = path[len(PREFIX.path) :]
    if path.startswith("/") or ".." in Path(path).parts or "\\" in path:
        raise ValueError("unsafe relative path")
    return path + ("index.html" if not path or path.endswith("/") else ""), unquote(
        url.fragment
    )


def check(site=SITE):
    """Check the site that a visitor can load. No external requests."""
    html, anchors, redirects, refs, errors = {}, {}, {}, [], []
    for file in site.rglob("*.html"):
        name = file.relative_to(site).as_posix()
        if name.startswith(("labs/", "site_libs/")):
            continue
        raw = file.read_text()
        if match := REDIRECT.search(raw):
            aliases = json.loads(match[1])
            if not aliases.get(""):
                errors.append(f"{name} has no default redirect")
            redirects[name] = aliases
            refs.extend((name, value) for value in aliases.values())
            continue
        soup = BeautifulSoup(raw, "html.parser")
        html[name] = soup
        anchors[name] = {node["id"] for node in soup.select("[id]")}
        for attr in ("href", "src", "poster", "data-src"):
            for item in soup.select(f"[{attr}]"):
                link = item[attr].strip()
                if link and not link.startswith("data:"):
                    refs.append((name, link))
        for img in soup.select("img:not([alt])"):
            errors.append(f"{name} missing alt for {img.get('src')}")
        if len(soup.select("main h1")) != 1:
            errors.append(f"{name} needs one main heading")
    for file in site.rglob("*.css"):
        name = file.relative_to(site).as_posix()
        if name.startswith("labs/"):
            continue
        for link in CSS_URL.findall(file.read_text()):
            if not link.startswith(("data:", "#")):
                refs.append((name, link))
    for entry in json.loads((site / "search.json").read_text()):
        refs.append(("search.json", entry["href"]))
    listed = set()
    for node in ElementTree.parse(site / "sitemap.xml").findall(".//{*}loc"):
        if not node.text.startswith(BASE):
            errors.append("unexpected sitemap URL " + node.text)
            continue
        listed.add(destination("sitemap.xml", node.text)[0])
        refs.append(("sitemap.xml", node.text))
    if set(html) != listed:
        errors.append(f"HTML and sitemap disagree about {sorted(set(html) ^ listed)}")
    approved = {
        f.relative_to(ROOT).with_suffix(".html").as_posix()
        for f in documents()
        if not frontmatter(f).get("draft")
    }
    if approved != listed:
        errors.append(f"Rendered pages differ from reviewed pages: {sorted(approved ^ listed)}")
    feeds = yaml.safe_load((ROOT / "records/feeds.yml").read_text())["feeds"]
    for file in ["/blog/index.xml", *feeds]:
        xml = file.lstrip("/")
        items = ElementTree.parse(site / xml).findall("./channel/item")
        if not items:
            errors.append(f"{xml} has no articles")
        for item in items:
            refs.append((xml, item.findtext("link")))
    history = ROOT / "docs/historical-paths.yml"
    if history.exists():
        for old in yaml.safe_load(history.read_text())["pages"]:
            if old.lstrip("/") not in html | redirects:
                errors.append(f"Missing historical route {old}")
    count = 0
    for source, link in refs:
        try:
            target = destination(source, link)
            if target is None:
                continue
            count += 1
            name, fragment = target
            path = site / name
            if not path.is_file() or path.is_symlink():
                raise ValueError(f"missing file {name}")
            if source in redirects and name not in html:
                raise ValueError("redirect does not point to a canonical page")
            if fragment and name in html and fragment not in anchors[name]:
                raise ValueError(f"missing fragment {fragment} in {name}")
            if name in {"labs/lab/index.html", "labs/notebooks/index.html"}:
                query = parse_qs(urlsplit(link).query)
                if "path" in query and not (site / "labs/files" / query["path"][0]).is_file():
                    raise ValueError("missing notebook")
        except ValueError as exc:
            errors.append(f"{source} → {link} ({exc})")
    print(
        f"{len(html)} pages, {len(redirects)} redirects, {len(feeds) + 1} RSS files, {count} local references"
    )
    if errors:
        issues = list(dict.fromkeys(errors))
        raise ValueError(f"{len(issues)} link or structure problems\n" + "\n".join(issues))


if __name__ == "__main__":
    check()
