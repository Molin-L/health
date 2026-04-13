# Health Workflow Foundation

This repository is set up for a local, stdlib-first Apple Health workflow built around a shared Python + SQLite CLI.

## Current status

- Approved workflow and source context exist under `.omx/plans/` and `.omx/context/`.
- The sample Apple Health export is available at `.omx/input/export.zip`.
- Core implementation is expected to land as a Python CLI plus thin Codex and Claude wrappers.

## Workflow goals

The workflow is intended to support repeated full Apple Health `export.zip` drops without creating duplicates, while also keeping agent-facing summaries fast enough for daily use.

Primary capabilities:

1. Incremental ingest of repeated full exports using content-derived stable IDs.
2. Normalized SQLite storage for records, workouts, metadata, ECG files, and routes.
3. Fast daily and weekly summary tables for common queries.
4. Target tracking with revision history.
5. Advice logging with provenance and links back to relevant targets.
6. Thin Codex plugin and Claude skill wrappers that call the same CLI.

## Planned command surface

The approved command surface is:

- `health ingest <export.zip>`
- `health targets add|update|list|history`
- `health advice log|list`
- `health context build [--days N] [--target <id|active>]`
- `health query <named-query>`

Keep all parsing, dedupe, schema, and query logic in the shared Python CLI. Wrapper layers should stay thin.

## Input expectations

The sample export currently contains:

- `apple_health_export/export.xml`
- `apple_health_export/workout-routes/*.gpx`
- `apple_health_export/electrocardiograms/*.csv`

The XML export is large, so the implementation should prefer streaming parse patterns instead of loading the full document into memory.

## Expected storage model

### Ingest + provenance

- `import_runs`
- `source_assets`
- `record_types`

### Health data

- `health_records`
- `record_metadata`
- `workouts`
- `workout_events`
- `workout_statistics`
- `activity_summaries`
- `workout_routes`
- `ecg_files`

### Targets + advice

- `targets`
- `target_revisions`
- `advice_events`
- `advice_target_links`

### Fast-query tables

- `daily_metrics`
- `weekly_metrics`
- `sleep_daily`
- `workout_daily`
- `latest_metric_snapshots`

## Quality guardrails

- Use deterministic IDs derived from Apple export content, never ingest order.
- Never delete previously ingested rows during a new import run.
- Enforce uniqueness at the database layer for stable IDs and hashed source assets.
- Refresh summary/query tables in an idempotent way.
- Keep wrapper behavior fully delegated to the shared CLI to avoid logic drift.
- Prefer stdlib implementations unless a dependency is clearly justified.

## Required verification

The approved workflow is not complete until it proves:

1. Re-ingesting the same `export.zip` produces skips instead of duplicates.
2. Ingesting a later full export only inserts net-new rows and assets.
3. Health records, workouts, activity summaries, routes, and ECG manifests land in the expected tables.
4. Target history preserves prior revisions correctly.
5. Advice logging stores provenance and links to relevant targets.
6. Agent-facing context and named queries return the expected daily/weekly summaries.
7. Codex and Claude wrappers both succeed against the same underlying database and CLI.
