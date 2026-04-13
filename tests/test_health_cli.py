from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile


REPO_ROOT = Path(__file__).resolve().parents[1]
FIXTURES_ROOT = REPO_ROOT / "tests" / "fixtures" / "apple_health_export"
PYTHON = sys.executable


def run_cli(*args: str, expect_ok: bool = True) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    existing = env.get("PYTHONPATH")
    env["PYTHONPATH"] = (
        f"{REPO_ROOT}{os.pathsep}{existing}" if existing else str(REPO_ROOT)
    )
    result = subprocess.run(
        [PYTHON, "-m", "health", *args],
        cwd=REPO_ROOT,
        capture_output=True,
        text=True,
        env=env,
    )
    if expect_ok and result.returncode != 0:
        raise AssertionError(
            f"CLI failed for args={args!r}\nstdout:\n{result.stdout}\nstderr:\n{result.stderr}"
        )
    return result


def build_export_zip(path: Path, *, xml_fixture_name: str = "export.xml") -> None:
    with ZipFile(path, "w", compression=ZIP_DEFLATED) as archive:
        archive.writestr(
            "apple_health_export/export.xml",
            (FIXTURES_ROOT / xml_fixture_name).read_text(encoding="utf-8"),
        )
        for file_path in sorted(FIXTURES_ROOT.rglob("*")):
            if not file_path.is_file() or file_path.name.startswith("export"):
                continue
            archive.write(
                file_path,
                arcname=file_path.relative_to(FIXTURES_ROOT.parent).as_posix(),
            )


def fetch_scalar(connection: sqlite3.Connection, query: str) -> int:
    return int(connection.execute(query).fetchone()[0])


class HealthWorkflowCliTests(unittest.TestCase):
    maxDiff = None

    def test_reingest_is_deduplicated(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            temp_root = Path(tmpdir)
            db_path = temp_root / "health.sqlite3"
            export_path = temp_root / "export.zip"
            build_export_zip(export_path)

            first = json.loads(run_cli("ingest", str(export_path), "--db", str(db_path)).stdout)
            second = json.loads(run_cli("ingest", str(export_path), "--db", str(db_path)).stdout)

            self.assertEqual(first["counts"]["records_inserted"], 3)
            self.assertEqual(first["counts"]["workouts_inserted"], 1)
            self.assertEqual(first["counts"]["activity_summaries_inserted"], 1)
            self.assertEqual(first["counts"]["ecg_files_inserted"], 1)
            self.assertEqual(first["counts"]["workout_route_assets_inserted"], 1)

            self.assertEqual(second["counts"]["records_inserted"], 0)
            self.assertEqual(second["counts"]["workouts_inserted"], 0)
            self.assertGreaterEqual(second["counts"]["records_skipped"], 3)

            counts = json.loads(run_cli("query", "record-counts", "--db", str(db_path)).stdout)
            self.assertEqual(counts["health_records"], 3)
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

            run_cli("ingest", str(first_export), "--db", str(db_path))
            second = json.loads(run_cli("ingest", str(second_export), "--db", str(db_path)).stdout)

            self.assertEqual(second["counts"]["records_inserted"], 1)
            self.assertGreaterEqual(second["counts"]["records_skipped"], 3)

            with sqlite3.connect(db_path) as connection:
                self.assertEqual(fetch_scalar(connection, "SELECT COUNT(*) FROM import_runs"), 2)
                self.assertEqual(fetch_scalar(connection, "SELECT COUNT(*) FROM source_assets"), 4)
                self.assertEqual(fetch_scalar(connection, "SELECT COUNT(*) FROM health_records"), 4)
                self.assertEqual(
                    fetch_scalar(
                        connection,
                        "SELECT COUNT(*) FROM daily_metrics WHERE record_type='HKQuantityTypeIdentifierStepCount'",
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

            self.assertEqual(len(active_targets), 1)
            self.assertEqual(active_targets[0]["value_text"], "12000")
            self.assertEqual(updated_target["status"], "active")
            self.assertEqual(len(history), 2)
            self.assertTrue(
                {row["value_text"] for row in history} >= {"10000", "12000"}
            )
            self.assertEqual(len(advice_history), 1)
            self.assertEqual(advice_history[0]["agent_name"], "codex")
            self.assertIn(added_target["target_id"], advice_history[0]["target_ids"])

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
            run_cli(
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
                "--target-id",
                added_target["target_id"],
                "--tag",
                "recovery",
            )

            context = json.loads(run_cli("context", "build", "--db", str(db_path), "--days", "30").stdout)
            daily_metrics = json.loads(run_cli("query", "daily-metrics", "--db", str(db_path)).stdout)
            weekly_metrics = json.loads(run_cli("query", "weekly-metrics", "--db", str(db_path)).stdout)
            snapshots = json.loads(
                run_cli("query", "latest-metric-snapshots", "--db", str(db_path)).stdout
            )

            self.assertEqual(len(context["active_targets"]), 1)
            self.assertEqual(context["active_targets"][0]["metric"], "HKQuantityTypeIdentifierStepCount")
            self.assertEqual(len(context["recent_advice"]), 1)
            self.assertEqual(context["recent_advice"][0]["agent_name"], "codex")
            self.assertIn(added_target["target_id"], context["recent_advice"][0]["target_ids"])
            self.assertTrue(context["daily_metrics"])
            self.assertTrue(context["weekly_metrics"])
            self.assertTrue(context["latest_metric_snapshots"])
            self.assertEqual(len(context["recent_workouts"]), 1)
            self.assertEqual(context["recent_workouts"][0]["workout_activity_type"], "HKWorkoutActivityTypeWalking")
            self.assertEqual(len(context["recent_activity_summaries"]), 1)
            self.assertEqual(context["sleep_daily"][0]["sleep_hours"], 6.5)
            self.assertEqual(context["workout_daily"][0]["workout_count"], 1)
            self.assertEqual(context["workout_daily"][0]["total_distance_km"], 2.5)
            self.assertEqual(context["workout_daily"][0]["total_active_energy_cal"], 200.0)
            self.assertTrue(
                any(
                    row["record_type"] == "HKQuantityTypeIdentifierStepCount"
                    for row in daily_metrics
                )
            )
            self.assertTrue(weekly_metrics)
            self.assertTrue(
                any(
                    row["record_type"] == "HKQuantityTypeIdentifierStepCount"
                    for row in snapshots
                )
            )


if __name__ == "__main__":
    unittest.main()
