from __future__ import annotations

import json
import sqlite3
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from .db import connect, initialize
from .util import clamp_recent_cutoff, list_from_rows, now_utc_iso, stable_hash


def _connect(db_path: str | Path) -> sqlite3.Connection:
    connection = connect(db_path)
    initialize(connection)
    return connection


def _advice_target_ids(connection: sqlite3.Connection, advice_ids: list[str]) -> dict[str, list[str]]:
    if not advice_ids:
        return {}
    placeholders = ",".join("?" for _ in advice_ids)
    rows = connection.execute(
        f"""
        SELECT advice_id, target_id
        FROM advice_target_links
        WHERE advice_id IN ({placeholders})
        ORDER BY target_id
        """,
        advice_ids,
    ).fetchall()
    payload: dict[str, list[str]] = {advice_id: [] for advice_id in advice_ids}
    for row in rows:
        payload.setdefault(row["advice_id"], []).append(row["target_id"])
    return payload


def _serialize_advice_rows(connection: sqlite3.Connection, rows: list[sqlite3.Row]) -> list[dict[str, Any]]:
    payload = list_from_rows(rows)
    advice_ids = [item["advice_id"] for item in payload]
    targets_by_advice = _advice_target_ids(connection, advice_ids)
    for item in payload:
        item["tags"] = json.loads(item.pop("tags_json") or "[]")
        item["target_ids"] = targets_by_advice.get(item["advice_id"], [])
    return payload


def add_target(
    db_path: str | Path,
    *,
    category: str,
    metric: str,
    operator: str,
    value: str,
    secondary_value: str | None,
    unit: str | None,
    priority: int,
    note: str | None,
    effective_start: str | None,
    effective_end: str | None,
    status: str = "active",
) -> dict[str, Any]:
    connection = _connect(db_path)
    now = now_utc_iso()
    target_id = uuid.uuid4().hex
    effective_start = effective_start or now
    connection.execute(
        """
        INSERT INTO targets (
            target_id, category, metric, operator, value_text, secondary_value_text, unit,
            priority, status, note, effective_start, effective_end, created_at, updated_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (target_id, category, metric, operator, value, secondary_value, unit, priority, status, note, effective_start, effective_end, now, now),
    )
    revision_id = stable_hash("target-revision", target_id, 1, now)
    connection.execute(
        """
        INSERT INTO target_revisions (
            revision_id, target_id, revision_number, category, metric, operator, value_text,
            secondary_value_text, unit, priority, status, note, effective_start, effective_end, changed_at
        ) VALUES (?, ?, 1, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (revision_id, target_id, category, metric, operator, value, secondary_value, unit, priority, status, note, effective_start, effective_end, now),
    )
    connection.commit()
    connection.close()
    return {"target_id": target_id, "revision_id": revision_id, "status": status}


def update_target(
    db_path: str | Path,
    *,
    target_id: str,
    category: str | None,
    metric: str | None,
    operator: str | None,
    value: str | None,
    secondary_value: str | None,
    unit: str | None,
    priority: int | None,
    note: str | None,
    effective_start: str | None,
    effective_end: str | None,
    status: str | None,
) -> dict[str, Any]:
    connection = _connect(db_path)
    current = connection.execute("SELECT * FROM targets WHERE target_id = ?", (target_id,)).fetchone()
    if current is None:
        raise SystemExit(f"unknown target_id: {target_id}")
    now = now_utc_iso()
    next_revision = connection.execute(
        "SELECT COALESCE(MAX(revision_number), 0) + 1 FROM target_revisions WHERE target_id = ?",
        (target_id,),
    ).fetchone()[0]
    payload = {
        "category": category or current["category"],
        "metric": metric or current["metric"],
        "operator": operator or current["operator"],
        "value_text": value or current["value_text"],
        "secondary_value_text": secondary_value if secondary_value is not None else current["secondary_value_text"],
        "unit": unit if unit is not None else current["unit"],
        "priority": priority if priority is not None else current["priority"],
        "status": status or current["status"],
        "note": note if note is not None else current["note"],
        "effective_start": effective_start or current["effective_start"],
        "effective_end": effective_end if effective_end is not None else current["effective_end"],
    }
    connection.execute(
        """
        UPDATE targets
        SET category = ?, metric = ?, operator = ?, value_text = ?, secondary_value_text = ?, unit = ?,
            priority = ?, status = ?, note = ?, effective_start = ?, effective_end = ?, updated_at = ?
        WHERE target_id = ?
        """,
        (
            payload["category"], payload["metric"], payload["operator"], payload["value_text"], payload["secondary_value_text"], payload["unit"],
            payload["priority"], payload["status"], payload["note"], payload["effective_start"], payload["effective_end"], now, target_id,
        ),
    )
    revision_id = stable_hash("target-revision", target_id, next_revision, now)
    connection.execute(
        """
        INSERT INTO target_revisions (
            revision_id, target_id, revision_number, category, metric, operator, value_text,
            secondary_value_text, unit, priority, status, note, effective_start, effective_end, changed_at
        ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            revision_id,
            target_id,
            next_revision,
            payload["category"], payload["metric"], payload["operator"], payload["value_text"], payload["secondary_value_text"], payload["unit"],
            payload["priority"], payload["status"], payload["note"], payload["effective_start"], payload["effective_end"], now,
        ),
    )
    connection.commit()
    connection.close()
    return {"target_id": target_id, "revision_id": revision_id, "status": payload["status"]}


def list_targets(db_path: str | Path, *, status: str | None = None) -> list[dict[str, Any]]:
    connection = _connect(db_path)
    if status:
        rows = connection.execute("SELECT * FROM targets WHERE status = ? ORDER BY priority DESC, created_at DESC", (status,)).fetchall()
    else:
        rows = connection.execute("SELECT * FROM targets ORDER BY priority DESC, created_at DESC").fetchall()
    connection.close()
    return list_from_rows(rows)


def target_history(db_path: str | Path, *, target_id: str) -> list[dict[str, Any]]:
    connection = _connect(db_path)
    rows = connection.execute(
        "SELECT * FROM target_revisions WHERE target_id = ? ORDER BY revision_number DESC",
        (target_id,),
    ).fetchall()
    connection.close()
    return list_from_rows(rows)


def log_advice(
    db_path: str | Path,
    *,
    agent_name: str,
    advice_text: str,
    window_start: str | None,
    window_end: str | None,
    targets: list[str],
    tags: list[str],
    follow_up: str | None,
    outcome: str | None,
) -> dict[str, Any]:
    connection = _connect(db_path)
    advice_id = uuid.uuid4().hex
    created_at = now_utc_iso()
    connection.execute(
        """
        INSERT INTO advice_events (advice_id, created_at, agent_name, advice_text, window_start, window_end, tags_json, follow_up, outcome)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (advice_id, created_at, agent_name, advice_text, window_start, window_end, json.dumps(tags), follow_up, outcome),
    )
    for target_id in targets:
        connection.execute(
            "INSERT OR IGNORE INTO advice_target_links (advice_id, target_id) VALUES (?, ?)",
            (advice_id, target_id),
        )
    connection.commit()
    connection.close()
    return {"advice_id": advice_id, "target_count": len(targets)}


def list_advice(db_path: str | Path, *, limit: int = 20, days: int | None = None) -> list[dict[str, Any]]:
    connection = _connect(db_path)
    if days is not None:
        cutoff = (datetime.now(UTC) - timedelta(days=max(days, 0))).isoformat().replace("+00:00", "Z")
        rows = connection.execute(
            "SELECT * FROM advice_events WHERE created_at >= ? ORDER BY created_at DESC LIMIT ?",
            (cutoff, limit),
        ).fetchall()
    else:
        rows = connection.execute(
            "SELECT * FROM advice_events ORDER BY created_at DESC LIMIT ?",
            (limit,),
        ).fetchall()
    payload = _serialize_advice_rows(connection, rows)
    connection.close()
    return payload


def _latest_available_day(connection: sqlite3.Connection) -> str | None:
    row = connection.execute(
        """
        SELECT MAX(day) AS day
        FROM (
            SELECT day FROM daily_metrics
            UNION ALL SELECT day FROM sleep_daily
            UNION ALL SELECT day FROM workout_daily
            UNION ALL SELECT day FROM activity_summaries
        )
        """
    ).fetchone()
    return row["day"] if row else None


def build_context(db_path: str | Path, *, days: int, target: str | None = None) -> dict[str, Any]:
    connection = _connect(db_path)
    latest_day = _latest_available_day(connection)
    cutoff = clamp_recent_cutoff(latest_day, days)

    if target and target != "active":
        active_targets = connection.execute("SELECT * FROM targets WHERE target_id = ?", (target,)).fetchall()
    else:
        active_targets = connection.execute(
            "SELECT * FROM targets WHERE status = 'active' ORDER BY priority DESC, updated_at DESC"
        ).fetchall()

    if cutoff:
        daily_metrics = connection.execute(
            "SELECT * FROM daily_metrics WHERE day >= ? ORDER BY day DESC, record_type ASC", (cutoff,)
        ).fetchall()
        weekly_metrics = connection.execute(
            "SELECT * FROM weekly_metrics WHERE week_start >= ? ORDER BY week_start DESC, record_type ASC", (cutoff,)
        ).fetchall()
        sleep_daily = connection.execute(
            "SELECT * FROM sleep_daily WHERE day >= ? ORDER BY day DESC", (cutoff,)
        ).fetchall()
        workout_daily = connection.execute(
            "SELECT * FROM workout_daily WHERE day >= ? ORDER BY day DESC", (cutoff,)
        ).fetchall()
        recent_workouts = connection.execute(
            "SELECT * FROM workouts WHERE local_day >= ? ORDER BY start_date DESC LIMIT 20", (cutoff,)
        ).fetchall()
        activity_summaries = connection.execute(
            "SELECT * FROM activity_summaries WHERE day >= ? ORDER BY day DESC", (cutoff,)
        ).fetchall()
    else:
        daily_metrics = weekly_metrics = sleep_daily = workout_daily = recent_workouts = activity_summaries = []

    latest_metric_snapshots = connection.execute(
        "SELECT * FROM latest_metric_snapshots ORDER BY recorded_at DESC, record_type ASC LIMIT 20"
    ).fetchall()
    recent_advice = connection.execute(
        "SELECT * FROM advice_events ORDER BY created_at DESC LIMIT 20"
    ).fetchall()
    advice_payload = _serialize_advice_rows(connection, recent_advice)
    connection.close()

    return {
        "latest_day": latest_day,
        "cutoff_day": cutoff,
        "active_targets": list_from_rows(active_targets),
        "daily_metrics": list_from_rows(daily_metrics),
        "weekly_metrics": list_from_rows(weekly_metrics),
        "sleep_daily": list_from_rows(sleep_daily),
        "workout_daily": list_from_rows(workout_daily),
        "recent_workouts": list_from_rows(recent_workouts),
        "recent_activity_summaries": list_from_rows(activity_summaries),
        "latest_metric_snapshots": list_from_rows(latest_metric_snapshots),
        "recent_advice": advice_payload,
    }


def named_query(db_path: str | Path, *, name: str, limit: int = 20) -> Any:
    connection = _connect(db_path)
    try:
        if name == "record-counts":
            payload = {
                "health_records": connection.execute("SELECT COUNT(*) FROM health_records").fetchone()[0],
                "workouts": connection.execute("SELECT COUNT(*) FROM workouts").fetchone()[0],
                "activity_summaries": connection.execute("SELECT COUNT(*) FROM activity_summaries").fetchone()[0],
                "workout_routes": connection.execute("SELECT COUNT(*) FROM workout_routes").fetchone()[0],
                "ecg_files": connection.execute("SELECT COUNT(*) FROM ecg_files").fetchone()[0],
                "targets": connection.execute("SELECT COUNT(*) FROM targets").fetchone()[0],
                "advice_events": connection.execute("SELECT COUNT(*) FROM advice_events").fetchone()[0],
            }
        elif name in {"latest-snapshots", "latest-metric-snapshots"}:
            payload = list_from_rows(
                connection.execute(
                    "SELECT * FROM latest_metric_snapshots ORDER BY recorded_at DESC, record_type ASC LIMIT ?", (limit,)
                ).fetchall()
            )
        elif name == "active-targets":
            payload = list_from_rows(
                connection.execute(
                    "SELECT * FROM targets WHERE status = 'active' ORDER BY priority DESC, updated_at DESC LIMIT ?", (limit,)
                ).fetchall()
            )
        elif name == "daily-metrics":
            payload = list_from_rows(
                connection.execute(
                    "SELECT * FROM daily_metrics ORDER BY day DESC, record_type ASC LIMIT ?", (limit,)
                ).fetchall()
            )
        elif name == "weekly-metrics":
            payload = list_from_rows(
                connection.execute(
                    "SELECT * FROM weekly_metrics ORDER BY week_start DESC, record_type ASC LIMIT ?", (limit,)
                ).fetchall()
            )
        elif name == "advice-history":
            rows = connection.execute(
                "SELECT * FROM advice_events ORDER BY created_at DESC LIMIT ?", (limit,)
            ).fetchall()
            payload = _serialize_advice_rows(connection, rows)
        else:
            raise SystemExit(f"unknown query name: {name}")
    finally:
        connection.close()
    return payload
