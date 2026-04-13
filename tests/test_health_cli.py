import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import textwrap
import unittest
import zipfile
from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[1]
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


def write_export_zip(path: Path, *, include_extra_record: bool = False) -> None:
    extra_record = ""
    if include_extra_record:
        extra_record = """
  <Record
    type="HKQuantityTypeIdentifierStepCount"
    sourceName="Watch"
    sourceVersion="10.0"
    unit="count"
    creationDate="2026-04-13 08:15:00 +0000"
    startDate="2026-04-13 08:00:00 +0000"
    endDate="2026-04-13 08:00:00 +0000"
    value="4321"
  />
"""
    xml = textwrap.dedent(
        f"""\
        <?xml version="1.0" encoding="UTF-8"?>
        <HealthData locale="en_US">
          <ExportDate value="2026-04-13 12:00:00 +0000"/>
          <Me
            HKCharacteristicTypeIdentifierDateOfBirth="1990-01-01"
            HKCharacteristicTypeIdentifierBiologicalSex="HKBiologicalSexMale"
            HKCharacteristicTypeIdentifierBloodType="HKBloodTypeOPositive"
            HKCharacteristicTypeIdentifierFitzpatrickSkinType="HKFitzpatrickSkinTypeNone"
            HKCharacteristicTypeIdentifierCardioFitnessMedicationsUse="NO"
          />
          <Record
            type="HKQuantityTypeIdentifierStepCount"
            sourceName="Watch"
            sourceVersion="10.0"
            unit="count"
            creationDate="2026-04-12 09:00:00 +0000"
            startDate="2026-04-12 09:00:00 +0000"
            endDate="2026-04-12 09:00:00 +0000"
            value="1234"
          >
            <MetadataEntry key="HKWasUserEntered" value="NO"/>
          </Record>
          <Record
            type="HKQuantityTypeIdentifierHeartRate"
            sourceName="Watch"
            sourceVersion="10.0"
            unit="count/min"
            creationDate="2026-04-12 09:10:00 +0000"
            startDate="2026-04-12 09:10:00 +0000"
            endDate="2026-04-12 09:10:00 +0000"
            value="60"
          />
          <Record
            type="HKCategoryTypeIdentifierSleepAnalysis"
            sourceName="Watch"
            sourceVersion="10.0"
            value="HKCategoryValueSleepAnalysisAsleep"
            creationDate="2026-04-12 06:30:00 +0000"
            startDate="2026-04-12 00:00:00 +0000"
            endDate="2026-04-12 06:30:00 +0000"
          >
            <MetadataEntry key="HKTimeZone" value="UTC"/>
          </Record>
          <Workout
            workoutActivityType="HKWorkoutActivityTypeWalking"
            duration="30"
            durationUnit="min"
            totalDistance="2.5"
            totalDistanceUnit="km"
            totalEnergyBurned="200"
            totalEnergyBurnedUnit="Cal"
            sourceName="Watch"
            sourceVersion="10.0"
            creationDate="2026-04-12 07:30:00 +0000"
            startDate="2026-04-12 07:00:00 +0000"
            endDate="2026-04-12 07:30:00 +0000"
          >
            <MetadataEntry key="HKIndoorWorkout" value="0"/>
            <WorkoutEvent
              type="pause"
              date="2026-04-12 07:15:00 +0000"
              duration="1"
              durationUnit="min"
            />
            <WorkoutStatistics
              type="HKQuantityTypeIdentifierHeartRate"
              startDate="2026-04-12 07:00:00 +0000"
              endDate="2026-04-12 07:30:00 +0000"
              average="120"
              minimum="100"
              maximum="140"
              unit="count/min"
            />
            <WorkoutRoute
              sourceName="Watch"
              sourceVersion="10.0"
              creationDate="2026-04-12 07:30:00 +0000"
              startDate="2026-04-12 07:00:00 +0000"
              endDate="2026-04-12 07:30:00 +0000"
            >
              <FileReference path="apple_health_export/workout-routes/route_2026-04-12_7.00am.gpx"/>
            </WorkoutRoute>
          </Workout>
          <ActivitySummary
            dateComponents="2026-04-12"
            activeEnergyBurned="400"
            activeEnergyBurnedGoal="500"
            activeEnergyBurnedUnit="Cal"
            appleMoveTime="45"
            appleMoveTimeGoal="60"
            appleExerciseTime="30"
            appleExerciseTimeGoal="30"
            appleStandHours="10"
            appleStandHoursGoal="12"
          />
{extra_record}        </HealthData>
        """
    )
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("apple_health_export/export.xml", xml)
        archive.writestr(
            "apple_health_export/workout-routes/route_2026-04-12_7.00am.gpx",
            textwrap.dedent(
                """\
                <?xml version="1.0" encoding="UTF-8"?>
                <gpx version="1.1" creator="test">
                  <trk>
                    <name>Morning walk</name>
                    <trkseg>
                      <trkpt lat="37.7749" lon="-122.4194"></trkpt>
                      <trkpt lat="37.7750" lon="-122.4195"></trkpt>
                    </trkseg>
                  </trk>
                </gpx>
                """
            ),
        )
        archive.writestr(
            "apple_health_export/electrocardiograms/ecg_2026-04-12.csv",
            "timestamp,leadI\n2026-04-12T08:00:00Z,0.12\n2026-04-12T08:00:01Z,0.13\n",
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
            write_export_zip(export_path)

            first = json.loads(run_cli("ingest", str(export_path), "--db", str(db_path)).stdout)
            second = json.loads(run_cli("ingest", str(export_path), "--db", str(db_path)).stdout)

            self.assertEqual(first["import_run"]["inserted_count"], 8)
            self.assertEqual(first["import_run"]["skipped_count"], 0)
            self.assertEqual(second["import_run"]["inserted_count"], 1)
            self.assertEqual(second["import_run"]["skipped_count"], 8)

            with sqlite3.connect(db_path) as connection:
                self.assertEqual(fetch_scalar(connection, "SELECT COUNT(*) FROM import_runs"), 2)
                self.assertEqual(fetch_scalar(connection, "SELECT COUNT(*) FROM source_assets"), 3)
                self.assertEqual(fetch_scalar(connection, "SELECT COUNT(*) FROM health_records"), 3)
                self.assertEqual(fetch_scalar(connection, "SELECT COUNT(*) FROM record_metadata"), 2)
                self.assertEqual(fetch_scalar(connection, "SELECT COUNT(*) FROM workouts"), 1)
                self.assertEqual(fetch_scalar(connection, "SELECT COUNT(*) FROM workout_events"), 1)
                self.assertEqual(fetch_scalar(connection, "SELECT COUNT(*) FROM workout_statistics"), 1)
                self.assertEqual(fetch_scalar(connection, "SELECT COUNT(*) FROM workout_routes"), 1)
                self.assertEqual(fetch_scalar(connection, "SELECT COUNT(*) FROM activity_summaries"), 1)
                self.assertEqual(fetch_scalar(connection, "SELECT COUNT(*) FROM ecg_files"), 1)
                self.assertGreater(fetch_scalar(connection, "SELECT COUNT(*) FROM daily_metrics"), 0)
                self.assertGreater(fetch_scalar(connection, "SELECT COUNT(*) FROM weekly_metrics"), 0)
                self.assertGreater(
                    fetch_scalar(connection, "SELECT COUNT(*) FROM latest_metric_snapshots"), 0
                )

    def test_newer_full_export_adds_only_new_rows(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            temp_root = Path(tmpdir)
            db_path = temp_root / "health.sqlite3"
            first_export = temp_root / "export-first.zip"
            second_export = temp_root / "export-second.zip"
            write_export_zip(first_export)
            write_export_zip(second_export, include_extra_record=True)

            run_cli("ingest", str(first_export), "--db", str(db_path))
            second = json.loads(run_cli("ingest", str(second_export), "--db", str(db_path)).stdout)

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

    def test_context_targets_and_queries(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            temp_root = Path(tmpdir)
            db_path = temp_root / "health.sqlite3"
            export_path = temp_root / "export.zip"
            write_export_zip(export_path)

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

            context = json.loads(run_cli("context", "build", "--db", str(db_path), "--days", "30").stdout)
            active_targets = json.loads(run_cli("query", "active-targets", "--db", str(db_path)).stdout)
            snapshots = json.loads(
                run_cli("query", "latest-metric-snapshots", "--db", str(db_path)).stdout
            )

            self.assertEqual(len(context["active_targets"]), 1)
            self.assertEqual(context["active_targets"][0]["metric"], "HKQuantityTypeIdentifierStepCount")
            self.assertEqual(len(context["recent_advice"]), 1)
            self.assertEqual(context["recent_advice"][0]["agent_name"], "codex")
            self.assertTrue(context["daily_metrics"])
            self.assertTrue(context["weekly_metrics"])
            self.assertTrue(context["latest_metric_snapshots"])
            self.assertEqual(len(context["recent_workouts"]), 1)
            self.assertEqual(len(context["recent_activity_summaries"]), 1)
            self.assertEqual(len(active_targets["rows"]), 1)
            self.assertEqual(active_targets["rows"][0]["priority"], "high")
            self.assertTrue(
                any(
                    row["metric_type"] == "HKQuantityTypeIdentifierStepCount"
                    for row in snapshots["rows"]
                )
            )

    def test_wrapper_files_exist(self) -> None:
        plugin_path = REPO_ROOT / ".codex-plugin" / "plugin.json"
        skill_path = REPO_ROOT / "skills" / "health" / "SKILL.md"
        wrapper_path = REPO_ROOT / "bin" / "health"

        self.assertTrue(plugin_path.exists(), "Codex wrapper plugin.json should exist.")
        self.assertTrue(skill_path.exists(), "Claude wrapper skill should exist.")
        self.assertTrue(wrapper_path.exists(), "bin/health wrapper should exist.")

        plugin = json.loads(plugin_path.read_text(encoding="utf-8"))
        self.assertEqual(plugin["name"], "health")
        self.assertIn("python3 -m health", skill_path.read_text(encoding="utf-8"))

        result = subprocess.run(
            [str(wrapper_path), "--help"],
            cwd=REPO_ROOT,
            capture_output=True,
            text=True,
            env={
                **os.environ,
                "PYTHONPATH": f"{REPO_ROOT}{os.pathsep}{os.environ.get('PYTHONPATH', '')}".rstrip(
                    os.pathsep
                ),
            },
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("usage:", result.stdout.lower())


if __name__ == "__main__":
    unittest.main()
