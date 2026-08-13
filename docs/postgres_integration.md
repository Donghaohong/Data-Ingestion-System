# Controlled PostgreSQL Integration

## Schema Change

`review_quality_indicators` now uses the composite primary key
`(processed_review_id, indicator_version)`. This allows assessments produced by
different rule versions to coexist. Re-running an existing rule version keeps
the original assessment; changed rules must use a new `indicator_version`.

No migration is required because database integration had not begun and the
controlled test creates the schema in a clean database.

## Canonical Review Refresh Policy

When a later run observes an existing `(app_id, source_review_id)`, it does not
insert another canonical review. Identity and first-seen fields remain
unchanged, while the latest successful observation refreshes reviewer name,
review text, rating, helpful votes, App versions, review timestamp, developer
reply fields, `last_seen_*`, and `updated_at`. Nullable values are also
refreshed when the latest source observation no longer supplies the field.

Each run still inserts its complete input row into `raw_reviews`, so earlier
source states remain traceable. The detailed field list is in
[`schema_design.md`](schema_design.md).

## Fixed Test Input

The committed input is
[`postgres_controlled_sample.csv`](../data/sample/postgres_controlled_sample.csv).
It contains six anonymized rows:

| App | Source App ID | Rows |
|---|---|---:|
| ChatGPT | `com.openai.chatgpt` | 3 |
| Spotify | `com.spotify.music` | 3 |

The test never calls the live Google Play source. The failure-isolation case is
created in memory by changing one Spotify rating to `6`, which violates the
allowed `1–5` range.

## Transaction Behavior

The overall run and App registrations are created first. Each App then executes
in its own transaction. A successful App commits its run record, canonical
updates, quality assessments, and raw observations together. If any record is
invalid, that App's canonical and quality changes roll back completely. A
separate failure-reporting transaction records the failed App status, counts,
and every input payload as a `failed` raw observation. Successful Apps in the
same overall run remain committed.

## Commands

Create a dedicated test database in an available PostgreSQL server:

```bash
createdb feedback_ingestion_test_controlled
export TEST_DATABASE_URL="postgresql://localhost/feedback_ingestion_test_controlled"
```

Install the project and run the complete test suite:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e .
PYTHONPATH=src python -m unittest discover -s tests -v
```

The integration test refuses to reset a database unless its name starts with
`feedback_ingestion_test`. It drops and recreates only that database's `public`
schema before applying [`schema.sql`](../schema/schema.sql).

Export the database evidence after the test:

```bash
PYTHONPATH=src python scripts/export_postgres_test_results.py \
  > test_results/postgres_integration_results.json
```

For a single controlled load outside the test sequence:

```bash
DATABASE_URL="postgresql://localhost/feedback_ingestion_controlled" \
  ingest-controlled-sample --initialize-schema \
  --run-key controlled-manual-1 \
  --indicator-version quality_v1
```

## Test Sequence and Results

The controlled test ran against PostgreSQL 16.15.

| Run | Scenario | Result |
|---|---|---|
| 1 | First load of both Apps | 6 inserted canonical reviews and 6 raw rows |
| 2 | Exact replay | New run, 0 inserts, 6 existing reviews, 6 additional raw rows |
| 3 | Mutable-field refresh, `quality_v2`, and one repeated ChatGPT ID | 6 existing reviews, 1 duplicate, 7 raw rows, 6 new v2 assessments |
| 4 | Valid ChatGPT App plus Spotify record with rating `6` | Overall `partial`; ChatGPT committed, Spotify canonical changes rolled back, and three failed raw payloads were retained |

Final database totals:

| Metric | Result |
|---|---:|
| Apps | 2 |
| Ingestion runs | 4 |
| App-level run records | 8 |
| Raw observations | 25 |
| Canonical processed reviews | 6 |
| `quality_v1` assessments | 6 |
| `quality_v2` assessments | 6 |
| Count reconciliation errors | 0 |
| Orphaned foreign-key relationships | 0 |

The exact replay preserved all `first_seen` values, advanced every `last_seen`
value to the later run, kept the canonical review count at six, and retained raw
payloads from both runs. The refresh run updated helpful votes, App version, and
developer reply without changing `first_seen`. In the failure run, Spotify
reported three failed rows. The valid Spotify row processed before the invalid
row did not update its canonical review, all three Spotify payloads were
retained with a `failed` outcome, and ChatGPT stored its three successful raw
observations.

Machine-readable evidence is available in
[`postgres_integration_results.json`](../test_results/postgres_integration_results.json).

## Current Boundary

This integration deliberately uses only the fixed sample. The live Google Play
collector is not connected to PostgreSQL in this milestone.
