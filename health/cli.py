from __future__ import annotations

import argparse
import json
from typing import Any

from .ingest import ingest_zip
from .service import (
    add_target,
    build_context,
    list_advice,
    list_targets,
    log_advice,
    named_query,
    target_history,
    update_target,
)


def _print(payload: Any) -> int:
    print(json.dumps(payload, ensure_ascii=False, indent=2, sort_keys=True))
    return 0


def _parse_priority(value: str) -> int:
    aliases = {
        "low": 1,
        "medium": 5,
        "med": 5,
        "high": 10,
    }
    lowered = value.strip().lower()
    if lowered in aliases:
        return aliases[lowered]
    return int(value)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="health")
    parser.add_argument("--db", default="health.sqlite3", help="SQLite database path")
    db_parent = argparse.ArgumentParser(add_help=False)
    db_parent.add_argument("--db", default="health.sqlite3", help="SQLite database path")
    subparsers = parser.add_subparsers(dest="command", required=True)

    ingest_parser = subparsers.add_parser("ingest", parents=[db_parent], help="Ingest an Apple Health export.zip")
    ingest_parser.add_argument("export_zip")
    ingest_parser.set_defaults(func=lambda args: _print(ingest_zip(args.db, args.export_zip)))

    targets_parser = subparsers.add_parser("targets", help="Manage target definitions")
    targets_subparsers = targets_parser.add_subparsers(dest="targets_command", required=True)

    targets_add = targets_subparsers.add_parser("add", parents=[db_parent])
    targets_add.add_argument("--category", required=True)
    targets_add.add_argument("--metric", required=True)
    targets_add.add_argument("--operator", required=True)
    targets_add.add_argument("--value", "--target", dest="value", required=True)
    targets_add.add_argument("--secondary-value")
    targets_add.add_argument("--unit")
    targets_add.add_argument("--priority", type=_parse_priority, default=0)
    targets_add.add_argument("--note", "--rationale", dest="note")
    targets_add.add_argument("--effective-start")
    targets_add.add_argument("--effective-end")
    targets_add.set_defaults(
        func=lambda args: _print(
            add_target(
                args.db,
                category=args.category,
                metric=args.metric,
                operator=args.operator,
                value=args.value,
                secondary_value=args.secondary_value,
                unit=args.unit,
                priority=args.priority,
                note=args.note,
                effective_start=args.effective_start,
                effective_end=args.effective_end,
            )
        )
    )

    targets_update = targets_subparsers.add_parser("update", parents=[db_parent])
    targets_update.add_argument("--target-id", required=True)
    targets_update.add_argument("--category")
    targets_update.add_argument("--metric")
    targets_update.add_argument("--operator")
    targets_update.add_argument("--value", "--target", dest="value")
    targets_update.add_argument("--secondary-value")
    targets_update.add_argument("--unit")
    targets_update.add_argument("--priority", type=_parse_priority)
    targets_update.add_argument("--note", "--rationale", dest="note")
    targets_update.add_argument("--effective-start")
    targets_update.add_argument("--effective-end")
    targets_update.add_argument("--status")
    targets_update.set_defaults(
        func=lambda args: _print(
            update_target(
                args.db,
                target_id=args.target_id,
                category=args.category,
                metric=args.metric,
                operator=args.operator,
                value=args.value,
                secondary_value=args.secondary_value,
                unit=args.unit,
                priority=args.priority,
                note=args.note,
                effective_start=args.effective_start,
                effective_end=args.effective_end,
                status=args.status,
            )
        )
    )

    targets_list = targets_subparsers.add_parser("list", parents=[db_parent])
    targets_list.add_argument("--status")
    targets_list.set_defaults(func=lambda args: _print(list_targets(args.db, status=args.status)))

    targets_history = targets_subparsers.add_parser("history", parents=[db_parent])
    targets_history.add_argument("--target-id", required=True)
    targets_history.set_defaults(func=lambda args: _print(target_history(args.db, target_id=args.target_id)))

    advice_parser = subparsers.add_parser("advice", help="Manage advice history")
    advice_subparsers = advice_parser.add_subparsers(dest="advice_command", required=True)

    advice_log = advice_subparsers.add_parser("log", parents=[db_parent])
    advice_log.add_argument("--agent", required=True)
    advice_log.add_argument("--text", required=True)
    advice_log.add_argument("--window-start")
    advice_log.add_argument("--window-end")
    advice_log.add_argument("--target", "--target-id", dest="target_ids", action="append", default=[])
    advice_log.add_argument("--tag", action="append", default=[])
    advice_log.add_argument("--follow-up")
    advice_log.add_argument("--outcome")
    advice_log.set_defaults(
        func=lambda args: _print(
            log_advice(
                args.db,
                agent_name=args.agent,
                advice_text=args.text,
                window_start=args.window_start,
                window_end=args.window_end,
                targets=args.target_ids,
                tags=args.tag,
                follow_up=args.follow_up,
                outcome=args.outcome,
            )
        )
    )

    advice_list = advice_subparsers.add_parser("list", parents=[db_parent])
    advice_list.add_argument("--limit", type=int, default=20)
    advice_list.add_argument("--days", type=int)
    advice_list.set_defaults(func=lambda args: _print(list_advice(args.db, limit=args.limit, days=args.days)))

    context_parser = subparsers.add_parser("context", help="Build agent context bundle")
    context_subparsers = context_parser.add_subparsers(dest="context_command", required=True)
    context_build = context_subparsers.add_parser("build", parents=[db_parent])
    context_build.add_argument("--days", type=int, default=14)
    context_build.add_argument("--target")
    context_build.set_defaults(func=lambda args: _print(build_context(args.db, days=args.days, target=args.target)))

    query_parser = subparsers.add_parser("query", parents=[db_parent], help="Run named queries")
    query_parser.add_argument("name")
    query_parser.add_argument("--limit", type=int, default=20)
    query_parser.set_defaults(func=lambda args: _print(named_query(args.db, name=args.name, limit=args.limit)))
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
