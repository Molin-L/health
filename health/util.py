from __future__ import annotations

import hashlib
import json
import os
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, Iterable

APPLE_DT_FORMAT = "%Y-%m-%d %H:%M:%S %z"


def now_utc_iso() -> str:
    return datetime.now(UTC).isoformat().replace("+00:00", "Z")


def parse_apple_datetime(value: str | None) -> str | None:
    if not value:
        return None
    return datetime.strptime(value, APPLE_DT_FORMAT).isoformat()


def iso_to_day(value: str | None) -> str | None:
    if not value:
        return None
    return value[:10]


def clamp_recent_cutoff(latest_day: str | None, days: int) -> str | None:
    if not latest_day:
        return None
    latest = datetime.strptime(latest_day, "%Y-%m-%d")
    cutoff = latest - timedelta(days=max(days - 1, 0))
    return cutoff.strftime("%Y-%m-%d")


def json_dumps(payload: Any) -> str:
    return json.dumps(payload, ensure_ascii=False, sort_keys=True)


def stable_hash(*parts: Any) -> str:
    digest = hashlib.sha256()
    digest.update(json_dumps(parts).encode("utf-8"))
    return digest.hexdigest()


def file_sha256(path: str | os.PathLike[str]) -> str:
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def coerce_float(value: str | None) -> float | None:
    if value in (None, ""):
        return None
    try:
        return float(value)
    except ValueError:
        return None


def dict_from_row(row: Any) -> dict[str, Any]:
    return dict(row) if row is not None else {}


def list_from_rows(rows: Iterable[Any]) -> list[dict[str, Any]]:
    return [dict(row) for row in rows]
