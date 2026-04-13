---
name: health
description: Use when you need to run the repo-local Apple Health workflow commands for ingest, targets, advice, context building, or named queries through the shared Python CLI.
---

# Health wrapper skill

This skill is a thin wrapper around the shared Python CLI for the local Apple Health workflow.

## Commands

Prefer the repo-local wrapper:

```bash
./bin/health <command> [options]
```

The wrapper delegates to the shared Python CLI contract:

```bash
python3 -m health <command> [options]
```

If you need a skill-local helper path, use:

```bash
./skills/health/scripts/run-health.sh <command> [options]
```

## Supported command surface

- `ingest <export.zip>`
- `targets add|update|list|history`
- `advice log|list`
- `context build [--days N] [--target <id|active>]`
- `query <named-query>`

## Rules

- Keep this wrapper thin.
- Do not duplicate ingest, schema, dedupe, or query logic here.
- If behavior needs to change, update the shared Python CLI instead of the wrapper.
- Use `./bin/health --help` first if you need a quick reminder of the command surface.
