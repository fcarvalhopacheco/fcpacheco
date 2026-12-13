"""Fetch or verify pinned development-only data. The site never loads it."""

import argparse
import hashlib
import json
from pathlib import Path
from urllib.request import Request, urlopen

ROOT = Path(__file__).resolve().parents[1]
CACHE = ROOT / ".local" / "qa"
FILES = {
    "axe.min.js": (
        "https://cdn.jsdelivr.net/npm/axe-core@4.14.1/axe.min.js",
        "29348999450cdf2849a8e70b7912fc2da85a849da39c0d0d5394f51d4a9ed95c",
    ),
    "cff.json": (
        "https://raw.githubusercontent.com/citation-file-format/citation-file-format/1.2.0/schema.json",
        "0b8d22140da702d766df318dcff3a91af2f39521298dcf36d76315fd99cc169b",
    ),
    "csl.json": (
        "https://raw.githubusercontent.com/citation-style-language/schema/v1.0.2/schemas/input/csl-data.json",
        "257f86d4c3f19e15c7208657512ad4c9559a3b0d83b03360ed006c5f02d2977c",
    ),
}


def verified(name, fetch=False):
    url, sha = FILES[name]
    path = CACHE / name
    if not path.exists():
        if not fetch:
            raise FileNotFoundError(f"Missing {name}. First run pixi run fetch-qa.")
        CACHE.mkdir(exist_ok=True, parents=True)
        with urlopen(
            Request(url, headers={"User-Agent": "portfolio-checks/0.1"}), timeout=30
        ) as data:
            payload = data.read(2_000_000)
        if hashlib.sha256(payload).hexdigest() != sha:
            raise ValueError(
                f"Unexpected upstream contents for {name}. Inspect before updating."
            )
        path.write_bytes(payload)
    if hashlib.sha256(path.read_bytes()).hexdigest() != sha:
        raise ValueError(f"Unexpected cached file {name}")
    return path


def validate_citations():
    import jsonschema
    import yaml

    for path, schema in [
        ("CITATION.cff", "cff.json"),
        ("downloads/publications.csl.json", "csl.json"),
    ]:
        source = (ROOT / path).read_text()
        records = json.loads(source) if path.endswith(".json") else yaml.safe_load(source)
        jsonschema.validate(
            records,
            json.loads(verified(schema).read_text()),
            format_checker=jsonschema.Draft7Validator.FORMAT_CHECKER,
        )
        print(f"{path} validates against {schema}")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--validate", action="store_true", help="Use cached schemas and validate both formats"
    )
    if parser.parse_args().validate:
        validate_citations()
    else:
        for filename in FILES:
            print(f"Verified {verified(filename, fetch=True).relative_to(ROOT)}")
