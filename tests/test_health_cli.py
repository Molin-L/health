from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path
from zipfile import ZipFile

REPO_ROOT = Path(__file__).resolve().parents[1]

ME_ATTRIBUTES = {
    "HKCharacteristicTypeIdentifierDateOfBirth": "1990-01-01",
    "HKCharacteristicTypeIdentifierBiologicalSex": "HKBiologicalSexMale",
    "HKCharacteristicTypeIdentifierBloodType": "HKBloodTypeNotSet",
    "HKCharacteristicTypeIdentifierFitzpatrickSkinType": "HKFitzpatrickSkinTypeNotSet",
    "HKCharacteristicTypeIdentifierCardioFitnessMedicationsUse": "0",
}


def _attrs(attributes: dict[str, str]) -> str:
    return " ".join(f'{key}="{value}"' for key, value in attributes.items())


def build_export_xml(*, include_extra_record: bool = False) -> str:
    extra_record = ""
    if include_extra_record:
        extra_record = (
            '<Record type="HKQuantityTypeIdentifierHeartRate" unit="count/min" value="72" '
            'sourceName="Watch" sourceVersion="1.0" creationDate="2026-04-10 09:31:00 +0000" '
            'startDate="2026-04-10 09:30:00 +0000" endDate="2026-04-10 09:30:00 +0000" />'
        )

    return textwrap.dedent(
        f"""\
        <?xml version="1.0" encoding="UTF-8"?>
        <HealthData locale="en_US">
          <ExportDate value="2026-04-11 00:00:00 +0000" />
          <Me {_attrs(ME_ATTRIBUTES)} />
          <Record type="HKQuantityTypeIdentifierStepCount" unit="count" value="1000" sourceName="Watch" sourceVersion="1.0" creationDate="2026-04-10 08:10:00 +0000" startDate="2026-04-10 08:00:00 +0000" endDate="2026-04-10 08:10:00 +0000">
            <MetadataEntry key="HKWasUserEntered" value="NO" />
          </Record>
          <Record type="HKCategoryTypeIdentifierSleepAnalysis" value="HKCategoryValueSleepAnalysisAsleepCore" sourceName="Watch" sourceVersion="1.0" creationDate="2026-04-10 06:30:00 +0000" startDate="2026-04-10 00:00:00 +0000" endDate="2026-04-10 06:00:00 +0000" />
          {extra_record}
          <Workout workoutActivityType="HKWorkoutActivityTypeRunning" duration="30" durationUnit="min" sourceName="Watch" sourceVersion="1.0" creationDate="2026-04-10 09:30:05 +0000" startDate="2026-04-10 09:00:00 +0000" endDate="2026-04-10 09:30:00 +0000">
            <MetadataEntry key="HKIndoorWorkout" value="0" />
            <WorkoutEvent type="HKWorkoutEventTypeSegment" date="2026-04-10 09:00:00 +0000" duration="30" durationUnit="min" />
            <WorkoutStatistics type="HKQuantityTypeIdentifierDistanceWalkingRunning" startDate="2026-04-10 09:00:00 +0000" endDate="2026-04-10 09:30:00 +0000" sum="5.0" unit="km" />
            <WorkoutStatistics type="HKQuantityTypeIdentifierActiveEnergyBurned" startDate="2026-04-10 09:00:00 +0000" endDate="2026-04-10 09:30:00 +0000" sum="250" unit="Cal" />
            <WorkoutRoute sourceName="Watch" sourceVersion="1.0" creationDate="2026-04-10 09:30:05 +0000" startDate="2026-04-10 09:00:00 +0000" endDate="2026-04-10 09:30:00 +0000" />
          </Workout>
          <ActivitySummary dateComponents="2026-04-10" activeEnergyBurned="500" activeEnergyBurnedGoal="600" activeEnergyBurnedUnit="Cal" appleMoveTime="45" appleMoveTimeGoal="30" appleExerciseTime="35" appleExerciseTimeGoal="30" appleStandHours="10" appleStandHoursGoal="12" />
        </HealthData>
        """
    ).strip()


def create_export_zip(path: Path, *, include_extra_record: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with ZipFile(path, "w") as archive:
        archive.writestr("apple_health_export/export.xml", build_export_xml(include_extra_record=include_extra_record))
        archive.writestr(
            "apple_health_export/workout-routes/route_2026-04-10_9.30am.gpx",
            "<gpx><trk><name>sample route</name></trk></gpx>",
        )
        archive.writestr(
            "apple_health_export/electrocardiograms/ecg_2026-04-10.csv",
            "time,value\n0,0.10\n1,0.12\n",
        )


def run_cli(*args: str, cwd: Path = REPO_ROOT) -> subprocess.CompletedProcess[str]:
    env = os.environ.copy()
    python_path = env.get("PYTHONPATH")
    env["PYTHONPATH"] = str(REPO_ROOT) if not python_path else f"{REPO_ROOT}{os.pathsep}{python_path}"
    return subprocess.run(
        [sys.executable, "-m", "health.cli", *args],
        cwd=cwd,
        env=env,
        check=False,
        capture_output=True,
        text=True,
    )


class HealthCliTests(unittest.TestCase):
    maxDiff = None

    def test_reingest_skips_duplicates_and_preserves_counts(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            temp_path = Path(temp_dir)
            db_path = temp_path / "health.sqlite3"
            export_path = temp_path / "export.zip"
            create_export_zip(export_path)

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

    def test_incremental_export_and_agent_queries(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            temp_path = Path(temp_dir)
            db_path = temp_path / "health.sqlite3"
            export_v1 = temp_path / "export-v1.zip"
            export_v2 = temp_path / "export-v2.zip"
            create_export_zip(export_v1, include_extra_record=False)
            create_export_zip(export_v2, include_extra_record=True)

            first = run_cli("ingest", str(export_v1), "--db", str(db_path))
            self.assertEqual(first.returncode, 0, first.stderr)
            second = run_cli("ingest", str(export_v2), "--db", str(db_path))
            self.assertEqual(second.returncode, 0, second.stderr)
            second_payload = json.loads(second.stdout)
            self.assertEqual(second_payload["counts"]["records_inserted"], 1)
            self.assertGreaterEqual(second_payload["counts"]["records_skipped"], 2)

            target_add = run_cli(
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
                "--value",
                "8000",
                "--unit",
                "count",
                "--priority",
                "2",
                "--note",
                "Daily walking target",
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

            snapshots = run_cli("query", "latest-snapshots", "--db", str(db_path), "--limit", "10")
            self.assertEqual(snapshots.returncode, 0, snapshots.stderr)
            snapshots_payload = json.loads(snapshots.stdout)
            self.assertEqual({item["record_type"] for item in snapshots_payload}, {"HKQuantityTypeIdentifierHeartRate", "HKQuantityTypeIdentifierStepCount"})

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
