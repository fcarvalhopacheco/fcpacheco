"""Report differences for reviewed DOIs. Never insert, merge, or publish records."""

import argparse
import json
import unicodedata
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import quote

from catalog import ROOT, dump, read_records
from sync_fetch import Client, Unavailable

DATACITE = {"10.5281", "10.26008"}


def endpoint(row):
    agency = row.get("registry")
    if agency is None:
        agency = "datacite" if row["doi"].split("/")[0] in DATACITE else "crossref"
    root = {
        "datacite": "https://api.datacite.org/dois/",
        "crossref": "https://api.crossref.org/works/",
    }[agency]
    return root + quote(row["doi"], safe="/.:;")


def byline(author):
    # DataCite may abbreviate givenName while retaining the complete creator name.
    if "name" in author:
        name = author["name"]
        return (
            " ".join(reversed(name.split(", ", 1)))
            if author.get("nameType") != "Organizational"
            else name
        )
    if "familyName" in author or "family" in author:
        return " ".join(
            author[key]
            for key in ("givenName", "given", "familyName", "family", "suffix")
            if author.get(key)
        )
    raise ValueError("Missing author display name")


def fields(response):
    if "message" in response:
        info = response["message"]
        date = info["issued"]["date-parts"][0]
        return {
            "doi": info["DOI"],
            "name": info["title"][0],
            "authors": [byline(person) for person in info["author"]],
            "releaseDate": "-".join(f"{n:02d}" for n in date),
        }
    info = response["data"]["attributes"]
    issued = (
        next((d["date"] for d in info.get("dates", []) if d["dateType"] == "Issued"), None)
        or info.get("published")
        or str(info["publicationYear"])
    )
    result = {
        "doi": info["doi"],
        "name": info["titles"][0]["title"],
        "authors": [byline(person) for person in info["creators"]],
        "releaseDate": issued,
    }
    if info.get("version"):
        result["version"] = str(info["version"])
    return result


def compare(row, payload):
    remote = fields(payload)
    if remote["doi"].casefold() != row["doi"].casefold():
        raise ValueError("Returned different DOI for " + row["id"])
    keys = []
    for key, value in remote.items():
        original = row.get(key)
        if key == "doi":
            continue
        if key == "authors":
            different = [unicodedata.normalize("NFC", s) for s in original] != [
                unicodedata.normalize("NFC", s) for s in value
            ]
        else:
            different = original != value
        if different:
            keys.append(key)
    return {
        "id": row["id"],
        "doi": row["doi"],
        "source": endpoint(row),
        "status": "review" if keys else "matches compared fields",
        "differences": {key: {"local": row.get(key), "registry": remote[key]} for key in keys},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument(
        "--online", action="store_true", help="Look up the current reviewed DOI list"
    )
    mode.add_argument(
        "--snapshots", type=Path, help="Read previously retrieved responses by record ID"
    )
    args = parser.parse_args()
    queue = []
    client = Client()
    root = ROOT / ".review"
    for row in read_records()[1]:
        if "doi" not in row:
            continue
        name = row["id"] + ".json"
        try:
            if args.online:
                payload = client.json(endpoint(row))
            else:
                file = args.snapshots / name
                if file.is_symlink() or file.stat().st_size > 8_000_000:
                    raise ValueError("unexpected snapshot")
                payload = json.loads(file.read_text(encoding="utf-8"))
            result = compare(row, payload)
        except (Unavailable, OSError, TypeError, ValueError, KeyError, IndexError):
            queue.append({"id": row["id"], "status": "unavailable", "differences": {}})
            print(row["id"], "unavailable")
            continue
        if args.online:
            dump(root / "registries" / name, payload)
        queue.append(result)
        print(result["id"], result["status"], ", ".join(result["differences"]))
    dump(
        root / "publication-comparison.json",
        {
            "compared": datetime.now(UTC).isoformat(),
            "mode": "online" if args.online else "snapshots",
            "records": queue,
        },
    )


if __name__ == "__main__":
    main()
