from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from zipfile import ZipFile

REPO_ROOT = Path(__file__).resolve().parents[1]
FIXTURES_ROOT = REPO_ROOT / "tests" / "fixtures" / "apple_health_export"
PYTHON = sys.executable


def _attrs(attributes: dict[str, str]) -> str:
    return " ".join(f'{key}="{value}"' for key, value in attributes.items())


def build_export_zip(path: Path, *, xml_fixture_name: str = "export.xml") -> None:
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(
            "apple_health_export/export.xml",
            (FIXTURES_ROOT / xml_fixture_name).read_text(encoding="utf-8"),
        )
        for file_path in sorted(FIXTURES_ROOT.rglob("*")):
            if not file_path.is_file() or file_path.name.startswith("export"):
                continue
            archive.write(file_path, arcname=file_path.relative_to(FIXTURES_ROOT.parent).as_posix())


class HealthCliTests(unittest.TestCase):
    maxDiff = None

    def test_reingest_is_deduplicated(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            temp_root = Path(tmpdir)
            db_path = temp_root / "health.sqlite3"
            export_path = temp_root / "export.zip"
            build_export_zip(export_path)

            first = run_cli("ingest", str(export_path), "--db", str(db_path))
            self.assertEqual(first.returncode, 0, first.stderr)
            first_payload = json.loads(first.stdout)
            self.assertEqual(first_payload["counts"]["records_inserted"], 2)
            self.assertEqual(first_payload["counts"]["workouts_inserted"], 1)
            self.assertEqual(first_payload["counts"]["activity_summaries_inserted"], 1)
            self.assertEqual(first_payload["counts"]["ecg_files_inserted"], 1)
            self.assertEqual(first_payload["counts"]["workout_route_assets_inserted"], 1)

            second = run_cli("ingest", str(export_path), "--db", str(db_path))
            self.assertEqual(second.returncode, 0, second.stderr)
            second_payload = json.loads(second.stdout)
            self.assertEqual(second_payload["counts"]["records_inserted"], 0)
            self.assertEqual(second_payload["counts"]["workouts_inserted"], 0)
            self.assertGreaterEqual(second_payload["counts"]["records_skipped"], 2)

            query = run_cli("query", "record-counts", "--db", str(db_path))
            self.assertEqual(query.returncode, 0, query.stderr)
            counts = json.loads(query.stdout)
            self.assertEqual(counts["health_records"], 2)
            self.assertEqual(counts["workouts"], 1)
            self.assertEqual(counts["activity_summaries"], 1)
            self.assertEqual(counts["ecg_files"], 1)
            self.assertEqual(counts["workout_routes"], 1)

    def test_newer_full_export_adds_only_new_rows(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            temp_root = Path(tmpdir)
            db_path = temp_root / "health.sqlite3"
            first_export = temp_root / "export-first.zip"
            second_export = temp_root / "export-second.zip"
            build_export_zip(first_export)
            build_export_zip(second_export, xml_fixture_name="export_with_extra_record.xml")

            first = run_cli("ingest", str(export_v1), "--db", str(db_path))
            self.assertEqual(first.returncode, 0, first.stderr)
            second = run_cli("ingest", str(export_v2), "--db", str(db_path))
            self.assertEqual(second.returncode, 0, second.stderr)
            second_payload = json.loads(second.stdout)
            self.assertEqual(second_payload["counts"]["records_inserted"], 1)
            self.assertGreaterEqual(second_payload["counts"]["records_skipped"], 2)

            self.assertEqual(second["import_run"]["inserted_count"], 2)
            self.assertEqual(second["import_run"]["skipped_count"], 8)

            with sqlite3.connect(db_path) as connection:
                self.assertEqual(fetch_scalar(connection, "SELECT COUNT(*) FROM import_runs"), 2)
                self.assertEqual(fetch_scalar(connection, "SELECT COUNT(*) FROM source_assets"), 4)
                self.assertEqual(fetch_scalar(connection, "SELECT COUNT(*) FROM health_records"), 4)
                self.assertEqual(
                    fetch_scalar(
                        connection,
                        "SELECT COUNT(*) FROM daily_metrics WHERE metric_type='HKQuantityTypeIdentifierStepCount'",
                    ),
                    2,
                )

    def test_target_history_and_advice_listing_are_queryable(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            temp_root = Path(tmpdir)
            db_path = temp_root / "health.sqlite3"
            export_path = temp_root / "export.zip"
            build_export_zip(export_path)

            run_cli("ingest", str(export_path), "--db", str(db_path))
            added_target = json.loads(
                run_cli(
                    "targets",
                    "add",
                    "--db",
                    str(db_path),
                    "--category",
                    "activity",
                    "--metric",
                    "HKQuantityTypeIdentifierStepCount",
                    "--operator",
                    ">=",
                    "--target",
                    "10000",
                    "--unit",
                    "count",
                    "--priority",
                    "high",
                    "--effective-start",
                    "2026-04-12",
                    "--rationale",
                    "Maintain daily activity.",
                ).stdout
            )
            updated_target = json.loads(
                run_cli(
                    "targets",
                    "update",
                    "--db",
                    str(db_path),
                    "--target-id",
                    added_target["target_id"],
                    "--target",
                    "12000",
                    "--effective-start",
                    "2026-04-13",
                    "--rationale",
                    "Raise the daily goal.",
                ).stdout
            )
            run_cli(
                "advice",
                "log",
                "--db",
                str(db_path),
                "--agent",
                "codex",
                "--text",
                "Increase walking volume this afternoon.",
                "--window-start",
                "2026-04-12",
                "--window-end",
                "2026-04-18",
                "--tag",
                "activity",
                "--target-id",
                added_target["target_id"],
            )

            active_targets = json.loads(run_cli("query", "active-targets", "--db", str(db_path)).stdout)
            history = json.loads(
                run_cli(
                    "targets",
                    "history",
                    "--db",
                    str(db_path),
                    "--target-id",
                    added_target["target_id"],
                ).stdout
            )
            advice_history = json.loads(
                run_cli("advice", "list", "--db", str(db_path), "--days", "30").stdout
            )

            self.assertEqual(len(active_targets["rows"]), 1)
            self.assertEqual(active_targets["rows"][0]["target_value"], "12000")
            self.assertEqual(updated_target["target_revision"]["target_value"], "12000")
            self.assertEqual(len(history["rows"]), 2)
            self.assertTrue(
                {row["target_value"] for row in history["rows"]} >= {"10000", "12000"}
            )
            self.assertEqual(len(advice_history["rows"]), 1)
            self.assertEqual(advice_history["rows"][0]["agent_name"], "codex")
            self.assertIn(added_target["target_id"], advice_history["rows"][0]["target_ids"])

    def test_context_bundle_and_named_queries_return_agent_facing_rows(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            temp_root = Path(tmpdir)
            db_path = temp_root / "health.sqlite3"
            export_path = temp_root / "export.zip"
            build_export_zip(export_path)

            run_cli("ingest", str(export_path), "--db", str(db_path))
            added_target = json.loads(
                run_cli(
                    "targets",
                    "add",
                    "--db",
                    str(db_path),
                    "--category",
                    "activity",
                    "--metric",
                    "HKQuantityTypeIdentifierStepCount",
                    "--operator",
                    ">=",
                    "--target",
                    "10000",
                    "--unit",
                    "count",
                    "--priority",
                    "high",
                    "--effective-start",
                    "2026-04-12",
                    "--rationale",
                    "Maintain daily activity.",
                ).stdout
            )
            self.assertEqual(target_add.returncode, 0, target_add.stderr)
            target_payload = json.loads(target_add.stdout)
            target_id = target_payload["target_id"]

            advice = run_cli(
                "advice",
                "log",
                "--db",
                str(db_path),
                "--agent",
                "codex",
                "--text",
                "Increase walking volume tomorrow.",
                "--window-start",
                "2026-04-10T00:00:00+00:00",
                "--window-end",
                "2026-04-10T23:59:59+00:00",
                "--target",
                target_id,
                "--tag",
                "recovery",
            )
            self.assertEqual(advice.returncode, 0, advice.stderr)

            context = run_cli("context", "build", "--db", str(db_path), "--days", "7")
            self.assertEqual(context.returncode, 0, context.stderr)
            context_payload = json.loads(context.stdout)
            self.assertEqual(len(context_payload["active_targets"]), 1)
            self.assertEqual(context_payload["active_targets"][0]["metric"], "HKQuantityTypeIdentifierStepCount")
            self.assertEqual(len(context_payload["recent_advice"]), 1)
            self.assertEqual(context_payload["recent_workouts"][0]["workout_activity_type"], "HKWorkoutActivityTypeRunning")
            self.assertTrue(any(item["record_type"] == "HKQuantityTypeIdentifierStepCount" for item in context_payload["latest_metric_snapshots"]))
            self.assertTrue(any(item["record_type"] == "HKQuantityTypeIdentifierHeartRate" for item in context_payload["latest_metric_snapshots"]))
            self.assertEqual(context_payload["sleep_daily"][0]["sleep_hours"], 6.0)
            self.assertEqual(context_payload["workout_daily"][0]["workout_count"], 1)
            self.assertEqual(context_payload["workout_daily"][0]["total_distance_km"], 5.0)
            self.assertEqual(context_payload["workout_daily"][0]["total_active_energy_cal"], 250.0)

            self.assertEqual(len(context["active_targets"]), 1)
            self.assertEqual(context["active_targets"][0]["metric"], "HKQuantityTypeIdentifierStepCount")
            self.assertEqual(len(context["recent_advice"]), 1)
            self.assertEqual(context["recent_advice"][0]["agent_name"], "codex")
            self.assertTrue(context["daily_metrics"])
            self.assertTrue(context["weekly_metrics"])
            self.assertTrue(context["latest_metric_snapshots"])
            self.assertEqual(len(context["recent_workouts"]), 1)
            self.assertEqual(len(context["recent_activity_summaries"]), 1)
            self.assertTrue(
                any(
                    row["metric_type"] == "HKQuantityTypeIdentifierStepCount"
                    for row in daily_metrics["rows"]
                )
            )
            self.assertTrue(weekly_metrics["rows"])
            self.assertTrue(
                any(
                    row["metric_type"] == "HKQuantityTypeIdentifierStepCount"
                    for row in snapshots["rows"]
                )
            )

            targets = run_cli("query", "active-targets", "--db", str(db_path))
            self.assertEqual(targets.returncode, 0, targets.stderr)
            active_targets = json.loads(targets.stdout)
            self.assertEqual(active_targets[0]["target_id"], target_id)

            with sqlite3.connect(db_path) as connection:
                advice_links = connection.execute("SELECT COUNT(*) FROM advice_target_links").fetchone()[0]
                daily_rows = connection.execute("SELECT COUNT(*) FROM daily_metrics").fetchone()[0]
            self.assertEqual(advice_links, 1)
            self.assertGreaterEqual(daily_rows, 2)


if __name__ == "__main__":
    unittest.main()
