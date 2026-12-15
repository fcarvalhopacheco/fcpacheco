"""Screen public wave observations, then verify one invented current forecast cycle."""

import argparse
import csv
import hashlib
import json
from datetime import UTC, datetime, timedelta
from math import asin, atan2, cos, degrees, fsum, hypot, isfinite, radians, sin, sqrt
from pathlib import Path
from statistics import fmean

HERE = Path(__file__).resolve().parent
GRID = "51d6830644c8da29a038e1df36db973969954b5b189f9b7e9a621a4ac0f0a9b5"
CDIP = "3c43ce787eced201cd48cc3c18b0383e1f2607dfa91302b385c2c44249c9ad82"
RADIUS_KM = 20
WAVE = {
    "product": "NOAA/NCEP GFS-Wave",
    "cycle_utc": "2026-12-09T12:00:00Z",
    "lead_hours": 114,
    "acquired_utc": "2026-12-09T21:48:34Z",
    "version": None,
    "issued_utc": None,
    "grid_degrees": 0.25,
    "quantity": "sea_surface_wave_significant_height",
    "units": "m",
    "level": "sea surface",
}


def require(ok, message):
    if not ok:
        raise ValueError(message)


def number(value):
    return type(value) in (int, float) and isfinite(value)


def timestamp(value):
    require(isinstance(value, str) and value.endswith("Z"), "Supply UTC times ending in Z")
    parsed = datetime.fromisoformat(value)
    require(parsed.tzinfo == UTC, "UTC offset required")
    return parsed


def location(row):
    lat, lon = row["latitude"], row["longitude"]
    require(number(lat) and -90 <= lat <= 90, "Latitude must be between -90 and 90")
    require(number(lon) and -180 <= lon <= 180, "Use signed longitude in [-180, 180]")
    return radians(lat), radians(lon)


def distance_km(one, two):
    """Great-circle separation on a sphere. This does not measure route length."""
    a, b = location(one)
    c, d = location(two)
    h = sin((c - a) / 2) ** 2 + cos(a) * cos(c) * sin((d - b) / 2) ** 2
    return 2 * 6371.0 * asin(sqrt(min(1.0, h)))


def layer_mean(bins, layer):
    """Assume a uniform velocity in each bin and weight by overlap thickness."""
    top, bottom = layer
    end, east, north = top, [], []
    for z0, z1, u, v, flag in bins:
        require(number(z0) and number(z1) and 0 <= z0 < z1, "Invalid bin edges")
        low, high = max(z0, top), min(z1, bottom)
        if high <= low:
            continue
        require(low >= end, "Overlapping or unsorted depth bins")
        if low != end:
            return None, "partial layer"
        if flag != "good":
            return None, "quality flag"
        if u is None or v is None:
            return None, "missing observed component"
        require(number(u) and number(v), "Use finite components or null")
        east.append((high - low) * u)
        north.append((high - low) * v)
        end = high
    if end != bottom:
        return None, "partial layer"
    return [fsum(values) / (bottom - top) for values in (east, north)], "paired"


def direction_error(forecast, observed, floor):
    """Signed clockwise difference of bearings toward which the water moves."""
    if min(hypot(*forecast), hypot(*observed)) < floor:
        return None
    delta = degrees(atan2(*forecast) - atan2(*observed))
    return (delta + 180) % 360 - 180


def metrics(pairs):
    """Give each accepted window equal weight. No assumption of independence."""
    if not pairs:
        return None

    def scalar(errors):
        return {
            "bias": fmean(errors),
            "mae": fmean(map(abs, errors)),
            "rmse": sqrt(fmean(e**2 for e in errors)),
        }

    angles = [p["direction_deg"] for p in pairs if p["direction_deg"] is not None]
    return {
        "east_m_s": scalar([p["error_uv"][0] for p in pairs]),
        "north_m_s": scalar([p["error_uv"][1] for p in pairs]),
        "speed_m_s": scalar([p["speed_error"] for p in pairs]),
        "vector_rmse_m_s": sqrt(fmean(p["vector_error"] ** 2 for p in pairs)),
        "direction_count": len(angles),
        "direction_mae_deg": fmean(map(abs, angles)) if angles else None,
    }


def validate(data):
    model, instrument, limits = data["model"], data["instrument"], data["limits"]
    require(data["case"] == "synthetic", "Only synthetic currents may be scored")
    require(model["product"] == "forecast", "Expected a forecast cycle")
    for source in (model, instrument):
        for field in ("name", "source"):
            require(
                isinstance(source[field], str) and source[field].strip(), f"Missing {field}"
            )
        require(source["components"] == "true_east_north", "Rotate to true east and north")
        require(source["units"] == "m s-1", "Convert velocity to m s-1 first")
        require(
            source["depth_reference"] == "below_sea_surface", "Incompatible depth reference"
        )
        require(source["tides"] == "included", "Supply total currents including tides")
        duration = source["centered_mean_minutes"]
        require(number(duration) and duration > 0, "Expected a centered mean interval")
    duration = model["centered_mean_minutes"]
    require(instrument["centered_mean_minutes"] == duration, "Mean intervals differ")
    require(instrument["processing"] == "reviewed", "Require reviewed observations")
    unc = instrument["nominal_uncertainty_m_s"]
    require(number(unc) and unc > 0, "Declare positive instrument uncertainty")
    version = model["version"]
    require(
        isinstance(version, str) and version.strip().lower() not in ("", "unknown", "n/a"),
        "Missing version",
    )
    require(number(model["grid_km"]) and model["grid_km"] > 0, "Declare grid spacing")
    location(model)
    z0, z1 = model["layer_m"]
    require(number(z0) and number(z1) and 0 <= z0 < z1, "Check model layer")
    for key in ("minutes", "distance_km", "direction_floor_m_s"):
        require(number(limits[key]) and limits[key] >= 0, f"Invalid {key}")
    require(limits["direction_floor_m_s"] > 0, "Set a positive direction floor")
    require(limits["minutes"] < duration, "Time windows must overlap")
    cycle = timestamp(model["cycle_utc"])
    available = timestamp(model["available_utc"])
    acquired = timestamp(model["acquired_utc"])
    require(cycle <= available <= acquired, "Check availability and acquisition order")
    require(data["forecasts"], "Empty forecast schedule")
    return cycle, acquired, timedelta(minutes=duration / 2)


def evaluate(data):
    """Compare disjoint means at one model point. Retain every scheduled lead."""
    cycle, acquired, half_window = validate(data)
    model, limits = data["model"], data["limits"]
    latest = timestamp(data["instrument"]["acquired_utc"])
    observations = []
    for row in data["observations"]:
        t = timestamp(row["time_utc"])
        require(t + half_window <= latest, "Observation acquired before its window ended")
        observations.append((t, distance_km(model, row), row))
    results, previous, last_observation = [], None, None
    for forecast in data["forecasts"]:
        valid = timestamp(forecast["valid_utc"])
        lead = forecast["lead_h"]
        require(number(lead) and lead > 0, "Expected positive forecast lead")
        require(valid == cycle + timedelta(hours=lead), "Cycle plus lead must equal valid time")
        if previous is not None:
            gap = valid - previous
            require(gap >= 2 * half_window, "Duplicate, unsorted or overlapping forecasts")
            require(gap > timedelta(minutes=2 * limits["minutes"]), "Ambiguous time windows")
        previous = valid
        result = {"lead_h": lead, "valid_utc": forecast["valid_utc"]}
        results.append(result)
        if acquired >= valid - half_window:
            result["status"] = "late forecast acquisition"
            continue
        u, v = forecast["uv"]
        if u is None or v is None:
            result["status"] = "missing model component"
            continue
        require(number(u) and number(v), "Use finite components or null")
        result["forecast_uv"] = [u, v]
        nearby = [
            (t, d, row)
            for t, d, row in observations
            if abs(t - valid) <= timedelta(minutes=limits["minutes"])
        ]
        if not nearby:
            result["status"] = "outside time window"
            continue
        located = [item for item in nearby if item[1] <= limits["distance_km"]]
        if not located:
            result["status"] = "outside radius"
            result["nearest_km"] = min(item[1] for item in nearby)
            continue
        if len(located) != 1:
            result["status"] = "ambiguous match"
            continue
        t, distance, row = located[0]
        result.update(
            time_utc=row["time_utc"],
            offset_minutes=(t - valid).total_seconds() / 60,
            distance_km=distance,
        )
        if acquired >= t - half_window:
            result["status"] = "late acquisition for observation"
            continue
        observed, result["status"] = layer_mean(row["bins"], model["layer_m"])
        if observed is None:
            continue
        if last_observation is not None:
            require(t - last_observation >= 2 * half_window, "Overlapping observation windows")
        last_observation = t
        error = [u - observed[0], v - observed[1]]
        result.update(
            observed_uv=observed,
            error_uv=error,
            vector_error=hypot(*error),
            speed_error=hypot(u, v) - hypot(*observed),
            direction_deg=direction_error([u, v], observed, limits["direction_floor_m_s"]),
        )
    accepted = [p for p in results if p["status"] == "paired"]
    return {
        "case": data["case"],
        "model": model,
        "instrument": data["instrument"],
        "limits": limits,
        "scheduled": len(results),
        "paired": len(accepted),
        "coverage": len(accepted) / len(results),
        "metrics": metrics(accepted),
        "windows": results,
    }


def load_case(path):
    raw = path.read_bytes()
    result = evaluate(json.loads(raw.decode("utf-8")))
    return {"input_sha256": hashlib.sha256(raw).hexdigest(), **result}


def checked_rows(path, expected):
    """Check the reviewed ASCII extract, allowing a Windows checkout with CRLF."""
    raw = path.read_bytes().replace(b"\r\n", b"\n")
    require(hashlib.sha256(raw).hexdigest() == expected, f"Unreviewed file {path.name}")
    return list(csv.DictReader(raw.decode("ascii").splitlines()))


def inspect_sample(sample, nodes, valid, acquired):
    """Check geometry before looking at height. Keep the nearest cell even if masked."""
    site = {
        "latitude": float(sample["metaLatitude"]),
        "longitude": float(sample["metaLongitude"]),
    }
    distances = [(distance_km(site, node), node) for node in nodes]
    distance = min(d for d, _ in distances)
    nearest = [node for d, node in distances if d == distance]
    require(len(nearest) == 1, "Ambiguous nearest grid point")
    node = nearest[0]
    primary = int(sample["waveFlagPrimary"])
    secondary = int(sample["waveFlagSecondary"])
    height = float(sample["waveHs"])
    offset = int(sample["waveTimeOffset"])
    start, end = (int(sample[f"waveTimeBounds{i}"]) for i in (0, 1))
    require(int(sample["waveTime"]) == start and end - start == 1600, "Check CDIP bounds")
    require(primary in (1, 2, 3, 4, 9) and 0 <= secondary <= 19, "Unknown CDIP flag")

    issues = []
    if primary != 1:
        issues.append("primary flag is not good")
    if secondary:
        issues.append("inspect secondary flag")
    if node["masked"]:
        issues.append("nearest node masked")
    if distance > RADIUS_KM:
        issues.append(f"outside {RADIUS_KM} km")
    require(height == -999.99 or 0 <= height <= 20, "Invalid CDIP height")
    missing = offset == -99999 or height == -999.99
    if missing:
        issues.append("missing time offset or height")

    center = first = last = None
    if offset != -99999:
        first, last = (datetime.fromtimestamp(t + offset, UTC) for t in (start, end))
        require(acquired < first, "Forecast must precede sampling")
        center = first + (last - first) / 2
        if center != valid:
            issues.append("sample center differs from forecast time")
    return {
        "station": sample["metaWMOid"],
        "site": sample["metaSiteLabel"],
        "deployment": sample["metaDeployLabel"],
        "label": f"{sample['metaSiteLabel']} {sample['metaDeployLabel'].rstrip('_')}",
        "nominal_utc": datetime.fromtimestamp(start, UTC).isoformat(),
        "start_utc": first.isoformat() if first else None,
        "end_utc": last.isoformat() if last else None,
        "nearby_with_good_primary": (
            primary == 1 and not missing and not node["masked"] and distance <= RADIUS_KM
        ),
        "center_offset_seconds": (center - valid).total_seconds() if center else None,
        "flags": [primary, secondary],
        "nearest_node": node,
        "separation_km": round(distance, 1),
        "sample_issues": issues,
    }


def screen_region(grid_path=HERE / "aloha-grid.csv"):
    """Screen the archived grid. A spatial candidate never implies a valid comparison."""
    target = WAVE.copy()
    grid = checked_rows(grid_path, GRID)
    require({r["cycle_utc"] for r in grid} == {target["cycle_utc"]}, "Cycle mismatch")
    require(target["lead_hours"] == 114, "Expected +114 h")
    cycle = timestamp(target["cycle_utc"])
    valid = cycle + timedelta(hours=target["lead_hours"])
    samples = checked_rows(HERE / "region.csv", CDIP)
    acquired = timestamp(target["acquired_utc"])
    require(cycle <= acquired < valid, "Check acquisition against forecast cycle")
    nodes = [
        {
            "latitude": float(row["latitude"]),
            "longitude": float(row["longitude"]),
            "masked": not row["htsgw_114h_m"].strip(),
        }
        for row in grid
    ]
    results = [inspect_sample(s, nodes, valid, acquired) for s in samples]
    # Adjacent samples are alternative windows at the same deployment.
    candidates = {r["label"] for r in results if r["nearby_with_good_primary"]}
    return {
        "forecast": target,
        "valid_utc": valid.isoformat(),
        "observation": {
            "source": "CDIP_latest_realtime_20261212010000",
            "created_utc": "2026-12-15T00:39:30Z",
            "retrieved_date_utc": "2026-12-15",
            "position": "nominal deployment coordinates",
            "processing": "provisional",
        },
        "search_radius_km": RADIUS_KM,
        "nearby_deployments": sorted(candidates),
        "grid_sha256": GRID,
        "cdip_sha256": CDIP,
        "result": "withheld",
        "reasons": [
            "Provisional CDIP observations",
            "Coastal exposure, bathymetry and temporal support unverified",
            "Exact model version and separate issuance time absent from archive",
        ],
        "samples": results,
    }


def summary(waves, currents):
    print(f"Wave forecast valid at {waves['valid_utc']}. Score {waves['result']}.")
    print("Nearby deployments with a good primary flag")
    for label in waves["nearby_deployments"]:
        rows = [
            r for r in waves["samples"] if r["nearby_with_good_primary"] and r["label"] == label
        ]
        times = ", ".join(f"{r['center_offset_seconds']:+g} s" for r in rows)
        print(f" {label}  {rows[0]['separation_km']} km  midpoint offsets {times}")
    for reason in waves["reasons"]:
        print(" -", reason)
    print(
        f"\nSynthetic currents. Paired {currents['paired']} of {currents['scheduled']} windows."
    )
    for row in currents["windows"]:
        print(f" +{row['lead_h']} h  {row['status']}")
    if stats := currents["metrics"]:
        print(f"Vector RMSE {stats['vector_rmse_m_s']:.4f} m/s")
        print(f"Direction comparisons {stats['direction_count']}")
    else:
        print("No paired windows. No error estimate.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--grid", type=Path, default=HERE / "aloha-grid.csv", help="Archived grid"
    )
    parser.add_argument(
        "--case", type=Path, default=HERE / "currents.json", help="Synthetic inputs"
    )
    parser.add_argument(
        "--json", action="store_true", help="Print all checks and metrics as JSON"
    )
    args = parser.parse_args()
    try:
        waves = screen_region(args.grid)
        currents = load_case(args.case)
        if args.json:
            print(json.dumps({"waves": waves, "currents": currents}, allow_nan=False, indent=2))
        else:
            summary(waves, currents)
    except (OSError, ValueError, KeyError, TypeError, OverflowError) as error:
        parser.error(str(error))
