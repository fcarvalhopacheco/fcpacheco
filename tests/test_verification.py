"""Numerical and evidence checks, runnable in the lesson ZIP with plain Python."""

import json
import math
import unittest
from pathlib import Path
from unittest.mock import patch

if Path(__file__).with_name("verify.py").is_file():
    import verify

    GRID = verify.HERE / "aloha-grid.csv"
else:
    from examples.verification import verify

    GRID = Path(__file__).resolve().parents[1] / "data/phase2/aloha-grid.csv"

CASE = verify.HERE / "currents.json"


class Currents(unittest.TestCase):
    def setUp(self):
        self.data = json.loads(CASE.read_text(encoding="utf-8"))

    def test_hand_calculation(self):
        # Four errors (+.20,0), (0,-.10), (0,-.02), (-.04,0) in m/s.
        report = verify.load_case(CASE)
        self.assertEqual(report["case"], "synthetic")
        self.assertEqual(
            (report["paired"], report["scheduled"], report["coverage"]), (4, 8, 0.5)
        )
        rows = report["windows"]
        self.assertEqual(
            [row["status"] for row in rows],
            [
                "paired",
                "paired",
                "quality flag",
                "paired",
                "outside radius",
                "paired",
                "partial layer",
                "outside time window",
            ],
        )
        self.assertAlmostEqual(rows[0]["observed_uv"][0], 0.10)
        self.assertEqual(rows[1]["offset_minutes"], 4)
        self.assertIsNone(rows[3]["direction_deg"])
        self.assertEqual(rows[5]["speed_error"], 0)
        self.assertAlmostEqual(rows[5]["vector_error"], 0.04)
        metrics = report["metrics"]
        self.assertAlmostEqual(metrics["east_m_s"]["bias"], 0.04)
        self.assertAlmostEqual(metrics["east_m_s"]["mae"], 0.06)
        self.assertAlmostEqual(metrics["north_m_s"]["bias"], -0.03)
        self.assertAlmostEqual(metrics["north_m_s"]["rmse"], math.sqrt(0.0026))
        self.assertAlmostEqual(metrics["vector_rmse_m_s"], math.sqrt(0.013))
        self.assertAlmostEqual(
            metrics["speed_m_s"]["bias"],
            (0.5 - math.sqrt(0.17) + math.sqrt(0.0436) - math.sqrt(0.0136) - 0.02) / 4,
        )
        self.assertEqual(metrics["direction_count"], 3)

    def test_layer_coverage_and_vector_cancellation(self):
        # Two opposing velocities have zero vector mean and unit mean speed.
        first = (4, 15, 1, 0, "good")
        layer = [10, 20]
        self.assertEqual(
            verify.layer_mean([first, (15, 25, -1, 0, "good")], layer), ([0, 0], "paired")
        )
        self.assertEqual(
            verify.layer_mean([first, (16, 20, 0, 1, "good")], layer)[1], "partial layer"
        )
        with self.assertRaisesRegex(ValueError, "Overlapping"):
            verify.layer_mean([first, (14, 20, 0, 1, "good")], layer)

    def test_direction_wrap_and_low_speed(self):
        def toward(degrees):
            return math.sin(math.radians(degrees)), math.cos(math.radians(degrees))

        self.assertAlmostEqual(verify.direction_error(toward(1), toward(359), 0.1), 2)
        self.assertAlmostEqual(verify.direction_error(toward(359), toward(1), 0.1), -2)
        self.assertEqual(verify.direction_error((0.1, 0), (0, 0.1), 0.1), 90)
        self.assertIsNone(verify.direction_error((0, 0), (0, 1), 0.05))
        self.assertIsNone(verify.direction_error((0, 1), (0.04, 0), 0.05))

    def test_no_eligible_observations(self):
        self.data["observations"] = []
        self.data["forecasts"][0]["uv"] = [None, 0.2]
        report = verify.evaluate(self.data)
        self.assertEqual(report["coverage"], 0)
        self.assertIsNone(report["metrics"])
        self.assertFalse(any("error_uv" in w for w in report["windows"]))

    def test_late_retrieval_excludes_the_window_even_for_earlier_issuance(self):
        self.data["observations"][0]["time_utc"] = "2000-01-01T00:55:00Z"
        for time, expected in (
            ("00:39:59", "paired"),
            ("00:40:00", "late acquisition for observation"),
            ("00:45:00", "late forecast acquisition"),
            ("01:20:00", "late forecast acquisition"),
        ):
            self.data["model"]["acquired_utc"] = f"2000-01-01T{time}Z"
            row = verify.evaluate(self.data)["windows"][0]
            self.assertEqual(row["status"], expected)
            self.assertEqual("error_uv" in row, expected == "paired")

    def test_ambiguous_observation_and_duplicate_forecast(self):
        self.data["observations"].append(self.data["observations"][0])
        self.assertEqual(verify.evaluate(self.data)["windows"][0]["status"], "ambiguous match")
        self.data["forecasts"].insert(0, self.data["forecasts"][0])
        with self.assertRaisesRegex(ValueError, "Duplicate"):
            verify.evaluate(self.data)

    def test_overlapping_observed_averages(self):
        for source in ("model", "instrument"):
            self.data[source]["centered_mean_minutes"] = 60
        self.data["observations"][0]["time_utc"] = "2000-01-01T01:05:00Z"
        with self.assertRaisesRegex(ValueError, "Overlapping observation"):
            verify.evaluate(self.data)

    def test_unsupported_comparisons(self):
        for target, key, value in (
            (self.data, "case", "observed"),
            (self.data["model"], "product", "reanalysis"),
            (self.data["model"], "product", "hindcast"),
            (self.data["model"], "version", ""),
            (self.data["model"], "acquired_utc", "2000-01-01T00:00:01Z"),
            (self.data["instrument"], "units", "cm s-1"),
            (self.data["instrument"], "centered_mean_minutes", 15),
            (self.data["instrument"], "depth_reference", "pressure"),
            (self.data["instrument"], "components", "magnetic"),
            (self.data["instrument"], "tides", "removed"),
            (self.data["instrument"], "processing", "provisional"),
            (self.data["instrument"], "acquired_utc", "2000-01-01T00:00:01Z"),
            (self.data["forecasts"][0], "lead_h", 2),
            (self.data["forecasts"][0], "uv", [1.0, math.nan]),
        ):
            with (
                self.subTest(key=key, value=value),
                patch.dict(target, {key: value}),
                self.assertRaises(ValueError),
            ):
                verify.evaluate(self.data)


class Region(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.screen = verify.screen_region(GRID)
        cls.samples = cls.screen["samples"]

    def test_screen_limited_to_unique_deployments(self):
        self.assertEqual(self.screen["result"], "withheld")
        self.assertNotIn("metrics", self.screen)
        self.assertFalse(any("error" in row or "score" in row for row in self.samples))
        self.assertEqual(self.screen["valid_utc"], "2026-12-14T06:00:00+00:00")
        self.assertEqual(
            self.screen["nearby_deployments"], ["098p1 d25", "233p1 d10", "238p1 d07"]
        )
        self.assertEqual(len({r["label"] for r in self.samples if r["station"] == "51201"}), 2)

    def test_cdip_flags_coordinates_and_adjusted_centers(self):
        for site, lat, lon, km, flags in (
            ("098p1", 21.50, -157.75, 11.9, [1, 0]),
            ("233p1", 21.25, -158.00, 6.8, [1, 14]),
            ("238p1", 21.25, -158.25, 13.2, [1, 14]),
        ):
            rows = [r for r in self.samples if r["site"] == site]
            self.assertEqual([r["center_offset_seconds"] for r in rows], [-1000, 800])
            for row in rows:
                self.assertEqual(
                    row["nearest_node"], {"latitude": lat, "longitude": lon, "masked": False}
                )
                self.assertEqual(row["separation_km"], km)
                self.assertEqual(row["flags"], flags)
                self.assertEqual(
                    "inspect secondary flag" in row["sample_issues"], flags[1] == 14
                )

    def test_no_substitution_for_a_masked_node_or_bad_record(self):
        rows = {r["site"]: r for r in self.samples}
        self.assertTrue(rows["106p1"]["nearest_node"]["masked"])
        self.assertEqual(rows["106p1"]["flags"], [1, 0])
        self.assertEqual(rows["198p0"]["flags"], [4, 1])
        self.assertEqual(rows["225p1"]["flags"], [9, 0])
        self.assertIsNone(rows["225p1"]["center_offset_seconds"])
        self.assertIn("outside 20 km", rows["239p3"]["sample_issues"])
        for site in ("106p1", "198p0", "225p1", "239p3"):
            self.assertFalse(rows[site]["nearby_with_good_primary"])

    def test_offset_applies_to_both_wave_bounds_and_advance_retrieval(self):
        records = verify.checked_rows(verify.HERE / "region.csv", verify.CDIP)
        row = next(
            r
            for r in records
            if r["metaSiteLabel"] == "098p1" and r["waveTime"] == "1797228000"
        )
        valid = verify.timestamp("2026-12-14T06:00:00Z")
        nodes = [{"latitude": 21.5, "longitude": -157.75, "masked": False}]
        # Alter a copy. The snapshot itself has zero offsets where available.
        shifted = dict(row, waveTimeOffset="-30")
        early = verify.timestamp("2026-12-14T05:59:00Z")
        sample = verify.inspect_sample(shifted, nodes, valid, early)
        self.assertEqual(sample["center_offset_seconds"], 770)
        self.assertEqual(sample["start_utc"], "2026-12-14T05:59:30+00:00")
        self.assertEqual(sample["end_utc"], "2026-12-14T06:26:10+00:00")
        with self.assertRaisesRegex(ValueError, "precede"):
            verify.inspect_sample(
                shifted, nodes, valid, verify.timestamp("2026-12-14T05:59:31Z")
            )
        with self.assertRaisesRegex(ValueError, "Ambiguous"):
            verify.inspect_sample(row, nodes * 2, valid, early)
        with self.assertRaisesRegex(ValueError, "Unreviewed"):
            verify.checked_rows(GRID, verify.CDIP)

    def test_spherical_distance_across_dateline(self):
        km = verify.distance_km(
            {"latitude": 0, "longitude": 179.5}, {"latitude": 0, "longitude": -179.5}
        )
        self.assertAlmostEqual(km, math.pi * 6371 / 180)


if __name__ == "__main__":
    unittest.main()
