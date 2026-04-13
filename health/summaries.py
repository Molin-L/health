from __future__ import annotations

import sqlite3


def refresh(connection: sqlite3.Connection) -> None:
    connection.executescript(
        """
        DELETE FROM daily_metrics;
        INSERT INTO daily_metrics (day, record_type, total_value, average_value, min_value, max_value, sample_count, unit)
        SELECT
            local_day,
            record_type,
            SUM(numeric_value),
            AVG(numeric_value),
            MIN(numeric_value),
            MAX(numeric_value),
            COUNT(*),
            MIN(unit)
        FROM health_records
        WHERE numeric_value IS NOT NULL
        GROUP BY local_day, record_type;

        DELETE FROM weekly_metrics;
        INSERT INTO weekly_metrics (week_start, record_type, total_value, average_value, min_value, max_value, sample_count, unit)
        SELECT
            date(day, '-' || ((CAST(strftime('%w', day) AS INTEGER) + 6) % 7) || ' days') AS week_start,
            record_type,
            SUM(total_value),
            AVG(average_value),
            MIN(min_value),
            MAX(max_value),
            SUM(sample_count),
            MIN(unit)
        FROM daily_metrics
        GROUP BY week_start, record_type;

        DELETE FROM sleep_daily;
        INSERT INTO sleep_daily (day, sleep_hours, sample_count)
        SELECT
            local_day,
            ROUND(SUM((julianday(end_date) - julianday(start_date)) * 24.0), 4),
            COUNT(*)
        FROM health_records
        WHERE record_type = 'HKCategoryTypeIdentifierSleepAnalysis'
          AND value_text LIKE '%Asleep%'
        GROUP BY local_day;

        DELETE FROM workout_daily;
        WITH workout_stats AS (
            SELECT
                workout_uid,
                SUM(CASE WHEN statistic_type = 'HKQuantityTypeIdentifierDistanceWalkingRunning' THEN COALESCE(sum_value, 0) ELSE 0 END) AS distance_km,
                SUM(CASE WHEN statistic_type = 'HKQuantityTypeIdentifierActiveEnergyBurned' THEN COALESCE(sum_value, 0) ELSE 0 END) AS active_energy_cal
            FROM workout_statistics
            GROUP BY workout_uid
        )
        INSERT INTO workout_daily (day, workout_count, total_duration, total_distance_km, total_active_energy_cal)
        SELECT
            w.local_day,
            COUNT(*),
            ROUND(COALESCE(SUM(w.duration), 0), 4),
            ROUND(COALESCE(SUM(ws.distance_km), 0), 4),
            ROUND(COALESCE(SUM(ws.active_energy_cal), 0), 4)
        FROM workouts AS w
        LEFT JOIN workout_stats AS ws ON ws.workout_uid = w.workout_uid
        GROUP BY w.local_day;

        DELETE FROM latest_metric_snapshots;
        INSERT INTO latest_metric_snapshots (record_type, record_uid, recorded_at, numeric_value, value_text, unit)
        SELECT h.record_type, h.record_uid, h.start_date, h.numeric_value, h.value_text, h.unit
        FROM health_records AS h
        INNER JOIN (
            SELECT record_type, MAX(start_date) AS max_start_date
            FROM health_records
            WHERE numeric_value IS NOT NULL
            GROUP BY record_type
        ) AS latest
            ON latest.record_type = h.record_type AND latest.max_start_date = h.start_date
        INNER JOIN (
            SELECT record_type, start_date, MAX(record_uid) AS max_record_uid
            FROM health_records
            WHERE numeric_value IS NOT NULL
            GROUP BY record_type, start_date
        ) AS dedupe
            ON dedupe.record_type = h.record_type AND dedupe.start_date = h.start_date AND dedupe.max_record_uid = h.record_uid;
        """
    )
    connection.commit()
