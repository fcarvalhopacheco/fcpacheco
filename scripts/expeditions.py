"""Join the monthly HOT participation roster to public, independently dated evidence."""

import csv
import io
import re
from collections import Counter
from datetime import date
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
CHIEF = "Chief scientist"


def registry_data():
    return yaml.safe_load((ROOT / "records/expeditions.yml").read_text(encoding="utf-8"))


def roster(registry=None):
    """The original attributed CSV is immutable. Append only new verified rows."""
    source_data = registry_data() if registry is None else registry
    more = source_data.get("additions", [])
    for row in more:
        if (
            set(row) != {"cruise", "start_month", "role", "vessel", "status"}
            or row["status"] != "completed"
        ):
            raise ValueError("Unverified HOT addition")
    with (ROOT / "data/phase2/hot-cruises.csv").open(encoding="utf-8", newline="") as source:
        original = list(csv.DictReader(source))
    return [*original, *more]


def records(entries=None, registry=None):
    """The roster alone determines participation. Reports cannot introduce a sailing."""
    if entries is None:
        entries = roster() if registry is None else roster(registry)
    if registry is None:
        registry = registry_data()
    notes, programs = registry["details"], registry["programs"]
    if not entries:
        raise ValueError("Empty cruise log")
    with (ROOT / "data/stations.csv").open(encoding="utf-8") as source:
        stations = {r["name"] for r in csv.DictReader(source)}
    for program, meta in programs.items():
        if not re.fullmatch("[A-Z]+", program) or not all(
            meta.get(k) for k in ("institution", "name", "region")
        ):
            raise ValueError("Missing expedition program metadata")
        for k in ("archive", "chiefs", "participants", "data"):
            if not meta[k].startswith("https://"):
                raise ValueError(f"Missing public {program} {k} reference")
    trips = {}
    previous = {}
    for row in entries:
        program = row.get("program", "HOT")
        number = int(row["cruise"])
        key = f"{program}-{number}"
        month = row["start_month"]
        start_month = date.fromisoformat(month + "-01")
        prior, prior_month = previous.get(program, (0, date.min))
        if (
            program not in programs
            or key in trips
            or str(number) != row["cruise"]
            or number <= prior
            or start_month < prior_month
            or row["role"] not in (CHIEF, "Participant")
        ):
            raise ValueError(f"Check order, program, duplication and role for {key}")
        ship = row["vessel"]
        if not ship.strip() or not all(c.isalpha() or c in " -" for c in ship):
            raise ValueError(f"Check vessel for {key}")
        previous[program] = (number, start_month)
        info = notes.get(key, {})
        if set(info) - {"start", "end", "operation", "stations", "report", "sha256"}:
            raise ValueError(f"Unexpected cruise detail for {key}")
        if ("start" in info or "end" in info) and not (
            info.get("start", "").startswith(month + "-")
            and info.get("end")
            and date.fromisoformat(info["start"]) <= date.fromisoformat(info["end"])
        ):
            raise ValueError(f"Inconsistent dates for {key}")
        if "sha256" in info and (
            "report" not in info or not re.fullmatch("[0-9a-f]{64}", info["sha256"])
        ):
            raise ValueError(f"Invalid report evidence for {key}")
        if "report" in info and (
            not info["report"].startswith("https://")
            or program == "HOT"
            and info["report"]
            != f"https://hahana.soest.hawaii.edu/hot/csreports/cs{number}.pdf"
        ):
            raise ValueError(f"Check report for {key}")
        if info.get("operation") and not info.get("report"):
            raise ValueError(f"Missing report for {key}")
        if any(
            name not in stations and not re.fullmatch(r"WHOTS station [1-9][0-9]*", name)
            for name in info.get("stations", [])
        ):
            raise ValueError(f"Unknown station for {key}")
        trips[key] = {**row, **info, "program": program, "id": key}
    if notes.keys() - trips.keys():
        raise ValueError("Cruise details outside the participation roster")
    return programs, trips


def cruise_csv(registry=None):
    """Keep the first four columns compatible. Leave unsupported days empty."""
    programs, trips = records(registry=registry)
    hot = programs["HOT"]
    output = io.StringIO(newline="")
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow(
        [
            "cruise",
            "start_month",
            "vessel",
            "role",
            "program",
            "id",
            "date_precision",
            "start_date",
            "end_date",
            "status",
            "report_url",
            "participant_source",
            "ship_source",
            "chief_source",
        ]
    )
    for key, trip in trips.items():
        if trip["program"] != "HOT":
            continue
        writer.writerow(
            [
                trip["cruise"],
                trip["start_month"],
                trip["vessel"],
                trip["role"],
                "HOT",
                key,
                "day" if "start" in trip else "month",
                trip.get("start", ""),
                trip.get("end", ""),
                "completed",
                trip.get("report", ""),
                hot["participants"],
                hot["archive"],
                hot["chiefs"] if trip["role"] == CHIEF else "",
            ]
        )
    return output.getvalue().encode("utf-8")


def annual(trips):
    """Count a sailing in its start year. Leadership is a subset of the total."""
    return Counter(int(r["start_month"][:4]) for r in trips.values())


def summary(trips):
    hot = [trip for trip in trips.values() if trip["program"] == "HOT"]
    last = max(int(t["cruise"]) for t in hot)
    chiefs = sum(t["role"] == CHIEF for t in hot)
    return f"{len(hot)} HOT cruises through HOT-{last}, including {chiefs} as chief scientist"


def dates(trip):
    """Preserve month precision for the roster and unresolved day conflicts."""
    if "start" not in trip:
        return trip["start_month"]
    start, end = trip["start"], trip["end"]
    if start == end:
        return start
    if start[:7] == end[:7]:
        return f"{start}–{end[-2:]}"
    return f"{start} – {end}"


def enrich(career, trips):
    """Link the small set of narrative CV highlights to the same dates and ships."""
    for row in career["cruises"]:
        if row["id"] == "hot-and-whots-r-v-kilo-moana":
            row["summary"] += " Across all vessels, " + summary(trips) + "."
        if key := row.get("expedition"):
            if key not in trips or "name" in row or "date" in row:
                raise ValueError(f"Missing or duplicated cruise reference {key}")
            trip = trips[key]
            focus = row.get("focus", "R/V " + trip["vessel"])
            row.update(name=f"{key} · {focus}", date=dates(trip))
