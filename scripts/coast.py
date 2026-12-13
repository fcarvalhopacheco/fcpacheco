"""Select seven land rings from the unmodified Natural Earth 5.1.2 dataset."""

import argparse
import hashlib
import json
from pathlib import Path

SHA = "1ac90796408bc6ad6911d69448485d3c4dbf2190370080368a09976e1c9f7416"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("land", type=Path)
    source = parser.parse_args().land.read_bytes()
    if hashlib.sha256(source).hexdigest() != SHA:
        raise ValueError("Expected the reviewed Natural Earth v5.1.2 1:10m GeoJSON file")
    islands = []
    for feature in json.loads(source)["features"]:
        g = feature["geometry"]
        parts = g["coordinates"] if g["type"] == "MultiPolygon" else [g["coordinates"]]
        for part in parts:
            if any(-160.7 <= x <= -155.3 and 20.55 <= y <= 22.9 for x, y in part[0]):
                islands.append([part[0]])
    assert len(islands) == 7
    data = {"type": "MultiPolygon", "coordinates": islands}
    Path("data/islands.geojson").write_text(json.dumps(data, separators=(",", ":")) + "\n")


if __name__ == "__main__":
    main()
