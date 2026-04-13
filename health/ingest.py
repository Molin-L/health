from __future__ import annotations

import json
import re
import sqlite3
import xml.etree.ElementTree as ET
from pathlib import Path
from zipfile import ZipFile, ZipInfo

from . import summaries
from .db import connect, initialize
from .util import coerce_float, file_sha256, now_utc_iso, parse_apple_datetime, stable_hash

ROUTE_PATH_RE = re.compile(r"route_(\d{4}-\d{2}-\d{2})")
ECG_PATH_RE = re.compile(r"ecg_(\d{4}-\d{2}-\d{2})")


def _hash_zip_member(archive: ZipFile, info: ZipInfo) -> str:
    import hashlib

    digest = hashlib.sha256()
    with archive.open(info, "r") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _insert_with_count(connection: sqlite3.Connection, sql: str, parameters: tuple) -> bool:
    before = connection.total_changes
    connection.execute(sql, parameters)
    return connection.total_changes > before


def _register_import_run(connection: sqlite3.Connection, zip_path: str) -> int:
    started_at = now_utc_iso()
    zip_hash = file_sha256(zip_path)
    cursor = connection.execute(
        """
        INSERT INTO import_runs (source_zip_path, source_zip_hash, started_at, status, counts_json)
        VALUES (?, ?, ?, 'running', '{}')
        """,
        (str(zip_path), zip_hash, started_at),
    )
    return int(cursor.lastrowid)


def _record_uid(attributes: dict[str, str], metadata: list[tuple[str, str]]) -> str:
    return stable_hash("record", attributes, sorted(metadata))


def _workout_uid(attributes: dict[str, str], events: list[dict[str, str]], stats: list[dict[str, str]]) -> str:
    return stable_hash("workout", attributes, events, stats)


def _event_uid(workout_uid: str, attributes: dict[str, str]) -> str:
    return stable_hash("workout-event", workout_uid, attributes)


def _stat_uid(workout_uid: str, attributes: dict[str, str]) -> str:
    return stable_hash("workout-stat", workout_uid, attributes)


def _summary_uid(attributes: dict[str, str]) -> str:
    return stable_hash("activity-summary", attributes)


def _asset_id(kind: str, member_path: str, content_hash: str) -> str:
    return stable_hash("asset", kind, member_path, content_hash)


def _infer_day(pattern: re.Pattern[str], member_path: str) -> str | None:
    match = pattern.search(member_path)
    return match.group(1) if match else None


def _insert_source_asset(
    connection: sqlite3.Connection,
    *,
    import_run_id: int,
    member_path: str,
    kind: str,
    content_hash: str,
    size_bytes: int,
) -> bool:
    return _insert_with_count(
        connection,
        """
        INSERT OR IGNORE INTO source_assets (asset_id, import_run_id, member_path, kind, content_hash, size_bytes, created_at)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        (_asset_id(kind, member_path, content_hash), import_run_id, member_path, kind, content_hash, size_bytes, now_utc_iso()),
    )


def _ingest_sidecar_assets(connection: sqlite3.Connection, archive: ZipFile, import_run_id: int, counts: dict[str, int]) -> None:
    for info in archive.infolist():
        if info.is_dir():
            continue
        member_path = info.filename
        if member_path.endswith("export.xml"):
            content_hash = _hash_zip_member(archive, info)
            inserted = _insert_source_asset(
                connection,
                import_run_id=import_run_id,
                member_path=member_path,
                kind="export_xml",
                content_hash=content_hash,
                size_bytes=info.file_size,
            )
            counts["source_assets_inserted"] += int(inserted)
            counts["source_assets_skipped"] += int(not inserted)
            continue
        if "/workout-routes/" in member_path:
            content_hash = _hash_zip_member(archive, info)
            inserted = _insert_source_asset(
                connection,
                import_run_id=import_run_id,
                member_path=member_path,
                kind="workout_route_gpx",
                content_hash=content_hash,
                size_bytes=info.file_size,
            )
            counts["source_assets_inserted"] += int(inserted)
            counts["source_assets_skipped"] += int(not inserted)
            route_inserted = _insert_with_count(
                connection,
                """
                INSERT OR IGNORE INTO workout_routes (route_uid, member_path, content_hash, size_bytes, inferred_day)
                VALUES (?, ?, ?, ?, ?)
                """,
                (stable_hash("route", member_path, content_hash), member_path, content_hash, info.file_size, _infer_day(ROUTE_PATH_RE, member_path)),
            )
            counts["workout_route_assets_inserted"] += int(route_inserted)
            counts["workout_route_assets_skipped"] += int(not route_inserted)
            continue
        if "/electrocardiograms/" in member_path and member_path.endswith(".csv"):
            content_hash = _hash_zip_member(archive, info)
            inserted = _insert_source_asset(
                connection,
                import_run_id=import_run_id,
                member_path=member_path,
                kind="ecg_csv",
                content_hash=content_hash,
                size_bytes=info.file_size,
            )
            counts["source_assets_inserted"] += int(inserted)
            counts["source_assets_skipped"] += int(not inserted)
            ecg_inserted = _insert_with_count(
                connection,
                """
                INSERT OR IGNORE INTO ecg_files (ecg_uid, member_path, content_hash, size_bytes, recorded_on)
                VALUES (?, ?, ?, ?, ?)
                """,
                (stable_hash("ecg", member_path, content_hash), member_path, content_hash, info.file_size, _infer_day(ECG_PATH_RE, member_path)),
            )
            counts["ecg_files_inserted"] += int(ecg_inserted)
            counts["ecg_files_skipped"] += int(not ecg_inserted)


def _ingest_records(connection: sqlite3.Connection, archive: ZipFile, counts: dict[str, int]) -> None:
    with archive.open("apple_health_export/export.xml", "r") as handle:
        context = ET.iterparse(handle, events=("start", "end"))
        _start_event, root = next(context)
        for event, elem in context:
            if event != "end":
                continue
            if elem.tag == "Record":
                metadata = [
                    (child.attrib.get("key", ""), child.attrib.get("value", ""))
                    for child in list(elem)
                    if child.tag == "MetadataEntry"
                ]
                record_uid = _record_uid(elem.attrib, metadata)
                record_type = elem.attrib["type"]
                connection.execute("INSERT OR IGNORE INTO record_types (record_type) VALUES (?)", (record_type,))
                inserted = _insert_with_count(
                    connection,
                    """
                    INSERT OR IGNORE INTO health_records (
                        record_uid, record_type, source_name, source_version, device, unit, value_text, numeric_value,
                        creation_date, start_date, end_date, local_day
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        record_uid,
                        record_type,
                        elem.attrib.get("sourceName"),
                        elem.attrib.get("sourceVersion"),
                        elem.attrib.get("device"),
                        elem.attrib.get("unit"),
                        elem.attrib.get("value"),
                        coerce_float(elem.attrib.get("value")),
                        parse_apple_datetime(elem.attrib.get("creationDate")),
                        parse_apple_datetime(elem.attrib.get("startDate")),
                        parse_apple_datetime(elem.attrib.get("endDate")),
                        elem.attrib.get("startDate", "")[:10],
                    ),
                )
                counts["records_inserted"] += int(inserted)
                counts["records_skipped"] += int(not inserted)
                if inserted:
                    for meta_key, meta_value in metadata:
                        _insert_with_count(
                            connection,
                            "INSERT OR IGNORE INTO record_metadata (record_uid, meta_key, meta_value) VALUES (?, ?, ?)",
                            (record_uid, meta_key, meta_value),
                        )
                elem.clear()
                root.clear()
            elif elem.tag == "Workout":
                stats = [dict(child.attrib) for child in list(elem) if child.tag == "WorkoutStatistics"]
                events = [dict(child.attrib) for child in list(elem) if child.tag == "WorkoutEvent"]
                workout_uid = _workout_uid(elem.attrib, events, stats)
                inserted = _insert_with_count(
                    connection,
                    """
                    INSERT OR IGNORE INTO workouts (
                        workout_uid, workout_activity_type, duration, duration_unit, source_name, source_version,
                        device, creation_date, start_date, end_date, local_day
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        workout_uid,
                        elem.attrib.get("workoutActivityType"),
                        coerce_float(elem.attrib.get("duration")),
                        elem.attrib.get("durationUnit"),
                        elem.attrib.get("sourceName"),
                        elem.attrib.get("sourceVersion"),
                        elem.attrib.get("device"),
                        parse_apple_datetime(elem.attrib.get("creationDate")),
                        parse_apple_datetime(elem.attrib.get("startDate")),
                        parse_apple_datetime(elem.attrib.get("endDate")),
                        elem.attrib.get("startDate", "")[:10],
                    ),
                )
                counts["workouts_inserted"] += int(inserted)
                counts["workouts_skipped"] += int(not inserted)
                has_distance_stat = False
                has_energy_stat = False
                for child in list(elem):
                    if child.tag == "WorkoutEvent":
                        event_inserted = _insert_with_count(
                            connection,
                            """
                            INSERT OR IGNORE INTO workout_events (event_uid, workout_uid, event_type, event_date, duration, duration_unit)
                            VALUES (?, ?, ?, ?, ?, ?)
                            """,
                            (
                                _event_uid(workout_uid, child.attrib),
                                workout_uid,
                                child.attrib.get("type", ""),
                                parse_apple_datetime(child.attrib.get("date")) or "",
                                coerce_float(child.attrib.get("duration")),
                                child.attrib.get("durationUnit"),
                            ),
                        )
                        counts["workout_events_inserted"] += int(event_inserted)
                        counts["workout_events_skipped"] += int(not event_inserted)
                    elif child.tag == "WorkoutStatistics":
                        statistic_type = child.attrib.get("type", "")
                        has_distance_stat = has_distance_stat or statistic_type == "HKQuantityTypeIdentifierDistanceWalkingRunning"
                        has_energy_stat = has_energy_stat or statistic_type == "HKQuantityTypeIdentifierActiveEnergyBurned"
                        stat_inserted = _insert_with_count(
                            connection,
                            """
                            INSERT OR IGNORE INTO workout_statistics (
                                stat_uid, workout_uid, statistic_type, start_date, end_date, sum_value, avg_value, min_value, max_value, unit
                            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                            """,
                            (
                                _stat_uid(workout_uid, child.attrib),
                                workout_uid,
                                statistic_type,
                                parse_apple_datetime(child.attrib.get("startDate")),
                                parse_apple_datetime(child.attrib.get("endDate")),
                                coerce_float(child.attrib.get("sum")),
                                coerce_float(child.attrib.get("average")),
                                coerce_float(child.attrib.get("minimum")),
                                coerce_float(child.attrib.get("maximum")),
                                child.attrib.get("unit"),
                            ),
                        )
                        counts["workout_statistics_inserted"] += int(stat_inserted)
                        counts["workout_statistics_skipped"] += int(not stat_inserted)
                synthetic_statistics: list[dict[str, str]] = []
                if not has_distance_stat and elem.attrib.get("totalDistance"):
                    synthetic_statistics.append(
                        {
                            "type": "HKQuantityTypeIdentifierDistanceWalkingRunning",
                            "startDate": elem.attrib.get("startDate", ""),
                            "endDate": elem.attrib.get("endDate", ""),
                            "sum": elem.attrib.get("totalDistance", ""),
                            "unit": elem.attrib.get("totalDistanceUnit", ""),
                        }
                    )
                if not has_energy_stat and elem.attrib.get("totalEnergyBurned"):
                    synthetic_statistics.append(
                        {
                            "type": "HKQuantityTypeIdentifierActiveEnergyBurned",
                            "startDate": elem.attrib.get("startDate", ""),
                            "endDate": elem.attrib.get("endDate", ""),
                            "sum": elem.attrib.get("totalEnergyBurned", ""),
                            "unit": elem.attrib.get("totalEnergyBurnedUnit", ""),
                        }
                    )
                for synthetic in synthetic_statistics:
                    stat_inserted = _insert_with_count(
                        connection,
                        """
                        INSERT OR IGNORE INTO workout_statistics (
                            stat_uid, workout_uid, statistic_type, start_date, end_date, sum_value, avg_value, min_value, max_value, unit
                        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            _stat_uid(workout_uid, synthetic),
                            workout_uid,
                            synthetic["type"],
                            parse_apple_datetime(synthetic.get("startDate")),
                            parse_apple_datetime(synthetic.get("endDate")),
                            coerce_float(synthetic.get("sum")),
                            None,
                            None,
                            None,
                            synthetic.get("unit"),
                        ),
                    )
                    counts["workout_statistics_inserted"] += int(stat_inserted)
                    counts["workout_statistics_skipped"] += int(not stat_inserted)
                elem.clear()
                root.clear()
            elif elem.tag == "ActivitySummary":
                summary_inserted = _insert_with_count(
                    connection,
                    """
                    INSERT OR IGNORE INTO activity_summaries (
                        summary_uid, day, active_energy_burned, active_energy_burned_goal, active_energy_burned_unit,
                        apple_move_time, apple_move_time_goal, apple_exercise_time, apple_exercise_time_goal,
                        apple_stand_hours, apple_stand_hours_goal
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        _summary_uid(elem.attrib),
                        elem.attrib.get("dateComponents"),
                        coerce_float(elem.attrib.get("activeEnergyBurned")),
                        coerce_float(elem.attrib.get("activeEnergyBurnedGoal")),
                        elem.attrib.get("activeEnergyBurnedUnit"),
                        coerce_float(elem.attrib.get("appleMoveTime")),
                        coerce_float(elem.attrib.get("appleMoveTimeGoal")),
                        coerce_float(elem.attrib.get("appleExerciseTime")),
                        coerce_float(elem.attrib.get("appleExerciseTimeGoal")),
                        coerce_float(elem.attrib.get("appleStandHours")),
                        coerce_float(elem.attrib.get("appleStandHoursGoal")),
                    ),
                )
                counts["activity_summaries_inserted"] += int(summary_inserted)
                counts["activity_summaries_skipped"] += int(not summary_inserted)
                elem.clear()
                root.clear()


def ingest_zip(db_path: str | Path, zip_path: str | Path) -> dict[str, object]:
    db_path = Path(db_path)
    zip_path = Path(zip_path)
    connection = connect(db_path)
    initialize(connection)
    import_run_id = _register_import_run(connection, str(zip_path))
    counts = {
        "source_assets_inserted": 0,
        "source_assets_skipped": 0,
        "records_inserted": 0,
        "records_skipped": 0,
        "workouts_inserted": 0,
        "workouts_skipped": 0,
        "workout_events_inserted": 0,
        "workout_events_skipped": 0,
        "workout_statistics_inserted": 0,
        "workout_statistics_skipped": 0,
        "activity_summaries_inserted": 0,
        "activity_summaries_skipped": 0,
        "workout_route_assets_inserted": 0,
        "workout_route_assets_skipped": 0,
        "ecg_files_inserted": 0,
        "ecg_files_skipped": 0,
    }
    with ZipFile(zip_path) as archive:
        _ingest_sidecar_assets(connection, archive, import_run_id, counts)
        _ingest_records(connection, archive, counts)
    summaries.refresh(connection)
    connection.execute(
        "UPDATE import_runs SET completed_at = ?, status = 'completed', counts_json = ? WHERE import_run_id = ?",
        (now_utc_iso(), json.dumps(counts, sort_keys=True), import_run_id),
    )
    connection.commit()
    connection.close()
    return {"import_run_id": import_run_id, "database": str(db_path), "zip_path": str(zip_path), "counts": counts}
