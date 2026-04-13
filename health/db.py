from __future__ import annotations

import sqlite3
from pathlib import Path

SCHEMA = """
PRAGMA journal_mode=WAL;
PRAGMA foreign_keys=ON;

CREATE TABLE IF NOT EXISTS import_runs (
    import_run_id INTEGER PRIMARY KEY AUTOINCREMENT,
    source_zip_path TEXT NOT NULL,
    source_zip_hash TEXT NOT NULL,
    started_at TEXT NOT NULL,
    completed_at TEXT,
    status TEXT NOT NULL,
    counts_json TEXT
);

CREATE TABLE IF NOT EXISTS source_assets (
    asset_id TEXT PRIMARY KEY,
    import_run_id INTEGER NOT NULL REFERENCES import_runs(import_run_id),
    member_path TEXT NOT NULL,
    kind TEXT NOT NULL,
    content_hash TEXT NOT NULL UNIQUE,
    size_bytes INTEGER NOT NULL,
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_source_assets_kind ON source_assets(kind);

CREATE TABLE IF NOT EXISTS record_types (
    record_type TEXT PRIMARY KEY
);

CREATE TABLE IF NOT EXISTS health_records (
    record_uid TEXT PRIMARY KEY,
    record_type TEXT NOT NULL REFERENCES record_types(record_type),
    source_name TEXT,
    source_version TEXT,
    device TEXT,
    unit TEXT,
    value_text TEXT,
    numeric_value REAL,
    creation_date TEXT,
    start_date TEXT NOT NULL,
    end_date TEXT NOT NULL,
    local_day TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_health_records_type_day ON health_records(record_type, local_day);
CREATE INDEX IF NOT EXISTS idx_health_records_start_date ON health_records(start_date);

CREATE TABLE IF NOT EXISTS record_metadata (
    record_uid TEXT NOT NULL REFERENCES health_records(record_uid) ON DELETE CASCADE,
    meta_key TEXT NOT NULL,
    meta_value TEXT,
    PRIMARY KEY (record_uid, meta_key, meta_value)
);
CREATE INDEX IF NOT EXISTS idx_record_metadata_key ON record_metadata(meta_key);

CREATE TABLE IF NOT EXISTS workouts (
    workout_uid TEXT PRIMARY KEY,
    workout_activity_type TEXT NOT NULL,
    duration REAL,
    duration_unit TEXT,
    source_name TEXT,
    source_version TEXT,
    device TEXT,
    creation_date TEXT,
    start_date TEXT NOT NULL,
    end_date TEXT NOT NULL,
    local_day TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_workouts_day ON workouts(local_day);
CREATE INDEX IF NOT EXISTS idx_workouts_type ON workouts(workout_activity_type);

CREATE TABLE IF NOT EXISTS workout_events (
    event_uid TEXT PRIMARY KEY,
    workout_uid TEXT NOT NULL REFERENCES workouts(workout_uid) ON DELETE CASCADE,
    event_type TEXT NOT NULL,
    event_date TEXT NOT NULL,
    duration REAL,
    duration_unit TEXT
);
CREATE INDEX IF NOT EXISTS idx_workout_events_workout ON workout_events(workout_uid);

CREATE TABLE IF NOT EXISTS workout_statistics (
    stat_uid TEXT PRIMARY KEY,
    workout_uid TEXT NOT NULL REFERENCES workouts(workout_uid) ON DELETE CASCADE,
    statistic_type TEXT NOT NULL,
    start_date TEXT,
    end_date TEXT,
    sum_value REAL,
    avg_value REAL,
    min_value REAL,
    max_value REAL,
    unit TEXT
);
CREATE INDEX IF NOT EXISTS idx_workout_statistics_type ON workout_statistics(statistic_type);
CREATE INDEX IF NOT EXISTS idx_workout_statistics_workout ON workout_statistics(workout_uid);

CREATE TABLE IF NOT EXISTS activity_summaries (
    summary_uid TEXT PRIMARY KEY,
    day TEXT NOT NULL UNIQUE,
    active_energy_burned REAL,
    active_energy_burned_goal REAL,
    active_energy_burned_unit TEXT,
    apple_move_time REAL,
    apple_move_time_goal REAL,
    apple_exercise_time REAL,
    apple_exercise_time_goal REAL,
    apple_stand_hours REAL,
    apple_stand_hours_goal REAL
);
CREATE INDEX IF NOT EXISTS idx_activity_summaries_day ON activity_summaries(day);

CREATE TABLE IF NOT EXISTS workout_routes (
    route_uid TEXT PRIMARY KEY,
    member_path TEXT NOT NULL,
    content_hash TEXT NOT NULL UNIQUE,
    size_bytes INTEGER NOT NULL,
    inferred_day TEXT
);
CREATE INDEX IF NOT EXISTS idx_workout_routes_day ON workout_routes(inferred_day);

CREATE TABLE IF NOT EXISTS ecg_files (
    ecg_uid TEXT PRIMARY KEY,
    member_path TEXT NOT NULL,
    content_hash TEXT NOT NULL UNIQUE,
    size_bytes INTEGER NOT NULL,
    recorded_on TEXT
);
CREATE INDEX IF NOT EXISTS idx_ecg_files_day ON ecg_files(recorded_on);

CREATE TABLE IF NOT EXISTS targets (
    target_id TEXT PRIMARY KEY,
    category TEXT NOT NULL,
    metric TEXT NOT NULL,
    operator TEXT NOT NULL,
    value_text TEXT NOT NULL,
    secondary_value_text TEXT,
    unit TEXT,
    priority INTEGER NOT NULL DEFAULT 0,
    status TEXT NOT NULL,
    note TEXT,
    effective_start TEXT NOT NULL,
    effective_end TEXT,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_targets_status_metric ON targets(status, metric);

CREATE TABLE IF NOT EXISTS target_revisions (
    revision_id TEXT PRIMARY KEY,
    target_id TEXT NOT NULL REFERENCES targets(target_id) ON DELETE CASCADE,
    revision_number INTEGER NOT NULL,
    category TEXT NOT NULL,
    metric TEXT NOT NULL,
    operator TEXT NOT NULL,
    value_text TEXT NOT NULL,
    secondary_value_text TEXT,
    unit TEXT,
    priority INTEGER NOT NULL,
    status TEXT NOT NULL,
    note TEXT,
    effective_start TEXT NOT NULL,
    effective_end TEXT,
    changed_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_target_revisions_target ON target_revisions(target_id, revision_number);

CREATE TABLE IF NOT EXISTS advice_events (
    advice_id TEXT PRIMARY KEY,
    created_at TEXT NOT NULL,
    agent_name TEXT NOT NULL,
    advice_text TEXT NOT NULL,
    window_start TEXT,
    window_end TEXT,
    tags_json TEXT,
    follow_up TEXT,
    outcome TEXT
);
CREATE INDEX IF NOT EXISTS idx_advice_events_created_at ON advice_events(created_at DESC);

CREATE TABLE IF NOT EXISTS advice_target_links (
    advice_id TEXT NOT NULL REFERENCES advice_events(advice_id) ON DELETE CASCADE,
    target_id TEXT NOT NULL REFERENCES targets(target_id) ON DELETE CASCADE,
    PRIMARY KEY (advice_id, target_id)
);

CREATE TABLE IF NOT EXISTS daily_metrics (
    day TEXT NOT NULL,
    record_type TEXT NOT NULL,
    total_value REAL,
    average_value REAL,
    min_value REAL,
    max_value REAL,
    sample_count INTEGER NOT NULL,
    unit TEXT,
    PRIMARY KEY (day, record_type)
);
CREATE INDEX IF NOT EXISTS idx_daily_metrics_type_day ON daily_metrics(record_type, day);

CREATE TABLE IF NOT EXISTS weekly_metrics (
    week_start TEXT NOT NULL,
    record_type TEXT NOT NULL,
    total_value REAL,
    average_value REAL,
    min_value REAL,
    max_value REAL,
    sample_count INTEGER NOT NULL,
    unit TEXT,
    PRIMARY KEY (week_start, record_type)
);
CREATE INDEX IF NOT EXISTS idx_weekly_metrics_type_week ON weekly_metrics(record_type, week_start);

CREATE TABLE IF NOT EXISTS sleep_daily (
    day TEXT PRIMARY KEY,
    sleep_hours REAL NOT NULL,
    sample_count INTEGER NOT NULL
);

CREATE TABLE IF NOT EXISTS workout_daily (
    day TEXT PRIMARY KEY,
    workout_count INTEGER NOT NULL,
    total_duration REAL NOT NULL,
    total_distance_km REAL NOT NULL,
    total_active_energy_cal REAL NOT NULL
);

CREATE TABLE IF NOT EXISTS latest_metric_snapshots (
    record_type TEXT PRIMARY KEY,
    record_uid TEXT NOT NULL REFERENCES health_records(record_uid) ON DELETE CASCADE,
    recorded_at TEXT NOT NULL,
    numeric_value REAL,
    value_text TEXT,
    unit TEXT
);
"""


def connect(db_path: str | Path) -> sqlite3.Connection:
    path = Path(db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(path)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA journal_mode=WAL")
    connection.execute("PRAGMA foreign_keys=ON")
    return connection


def initialize(connection: sqlite3.Connection) -> None:
    connection.executescript(SCHEMA)
    connection.commit()
