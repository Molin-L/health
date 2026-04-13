# Health Workflow Review Notes

## Review status

As of 2026-04-13, this worker branch started from the initial repository state and did not contain implementation code yet. These notes capture the main quality risks and the review criteria that should be applied as the workflow lands.

## Highest-risk areas

### 1. Large XML ingest behavior

`export.xml` is large enough that a whole-document parse is risky. Review for:

- streaming or iterative parsing
- bounded memory use
- timely cleanup of parsed nodes
- safe handling of malformed or partial export content

### 2. Stable ID correctness

The design depends on content-derived stable identifiers. Review for:

- deterministic hashing inputs
- normalization choices that do not accidentally collapse distinct records
- database uniqueness constraints that match the chosen stable IDs
- repeat-ingest behavior that clearly separates inserted vs skipped rows

### 3. Import provenance and asset dedupe

Repeated full exports should register a new import run without duplicating old data. Review for:

- per-run import accounting
- source asset hashing for `export.xml`, ECG CSVs, and GPX files
- consistent handling of renamed-but-identical files
- explicit inserted/skipped counts in ingest results

### 4. Summary-table refresh strategy

Fast query tables are part of the approved scope. Review for:

- idempotent refresh behavior
- correct day/week bucketing
- index coverage for common query paths
- no requirement for agents to scan raw tables for common daily/weekly prompts

### 5. Wrapper thinness

Codex and Claude wrappers should stay thin. Review for:

- one shared CLI as the source of truth
- no duplicated parsing or query logic in wrapper layers
- wrapper commands limited to argument mapping and display formatting

### 6. Target and advice history

Targets and advice logs need durable provenance. Review for:

- immutable revision history for target changes
- clear active/inactive window handling
- advice records storing timestamp, agent/tool name, text, and optional structured metadata
- join/link support between advice events and relevant targets

## Pre-merge checklist

- [ ] Same export ingested twice without duplicate rows or assets.
- [ ] Later full export adds only net-new data.
- [ ] Records, workouts, summaries, ECG files, and route manifests populate expected tables.
- [ ] Summary tables answer common daily/weekly agent questions without raw-table scans.
- [ ] Target history preserves revisions and active windows cleanly.
- [ ] Advice logging preserves provenance and target linkage.
- [ ] Wrapper commands exercise the shared CLI instead of reimplementing it.
- [ ] Verification output includes concrete commands and PASS/FAIL evidence.

## Recommended implementation guardrails

- Prefer transactional ingest batches over one giant autocommit stream.
- Normalize timestamps consistently before deriving stable IDs.
- Use schema constraints as the primary dedupe backstop, not only in-memory checks.
- Keep summary refresh logic separate from raw ingest parsing so it can be rerun safely.
- Add regression tests around duplicate ingest, net-new ingest, and agent-facing query outputs first.
