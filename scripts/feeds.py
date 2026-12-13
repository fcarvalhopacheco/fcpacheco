"""Preserve legacy subscriptions by copying or filtering Quarto's native blog feed."""

import json
import os
from pathlib import Path
from xml.etree import ElementTree as ET

import yaml

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "_site"


def main():
    original = SITE / "blog/index.xml"
    if not original.exists():
        if (SITE / "blog/index.html").exists():
            raise FileNotFoundError(original)
        return
    mapping = yaml.safe_load((ROOT / "records/feeds.yml").read_text())
    raw = original.read_bytes()
    root = ET.fromstring(raw)
    channel = root.find("channel")
    for item in channel.findall("item"):
        if "/blog/my-first-post/" not in item.findtext("link", ""):
            channel.remove(item)
    historical = ET.tostring(root, encoding="utf-8", xml_declaration=True)
    for dest in mapping["feeds"]:
        dest = dest.lstrip("/")
        assert dest.endswith("index.xml") and ".." not in Path(dest).parts
        file = SITE / dest
        file.parent.mkdir(parents=True, exist_ok=True)
        content = raw if dest in {"index.xml", "posts/index.xml"} else historical
        if not file.is_file() or file.read_bytes() != content:
            file.write_bytes(content)
    if os.getenv("QUARTO_PROJECT_RENDER_ALL") == "1" and not os.getenv("PORTFOLIO_PREVIEW"):
        from preview import STATE, remember, snapshot

        pending = STATE.with_suffix(".pending")
        current = snapshot()
        if pending.is_file() and json.loads(pending.read_text(encoding="utf-8")) == current:
            remember(current)
        pending.unlink(missing_ok=True)


if __name__ == "__main__":
    main()
