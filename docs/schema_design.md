# Database Schema Design

## Design Goals

- Preserve the source payload and collection context for traceability.
- Make repeated ingestion idempotent at the review level.
- Keep per-App metrics for every ingestion run.
- Retain quality issues as indicators instead of deleting source records.
- Allow nullable source fields without losing otherwise valid reviews.

## Tables and Relationships

### `apps`

Stores one row per external App. `(source, source_app_id)` is unique so the same
Google Play App cannot be registered twice.

### `ingestion_runs`

Represents one end-to-end execution of the collector. It stores run status,
configuration, collector version, timestamps, and any run-level error.

### `ingestion_run_apps`

Joins Apps to ingestion runs and records the result for each App. This table
holds requested, fetched, duplicate, missing-ID, retained, inserted, existing,
failed, and request-failure counts. The unique key prevents the same App,
storefront, and language from being scheduled twice in one run.

At completion, the pipeline validates:

```text
fetched = duplicate + missing identifier + retained + target overflow + failed
retained = inserted + existing
```

The database constraints allow smaller partial totals while a run is active.

### `raw_reviews`

Stores every fetched source row, including duplicates and rows without an ID.
`raw_payload` contains the original JSON object, while `processing_outcome`
explains whether the row was retained, duplicated, invalid, failed, or outside
the requested target. The batch-position key makes retried writes idempotent.

### `processed_reviews`

Stores the normalized canonical review used by downstream analysis. The
`UNIQUE (app_id, source_review_id)` constraint is the review-level idempotency
boundary. Repeated runs update `last_seen_*` rather than insert another review.
App version and developer reply fields are nullable because the EDA showed they
are not consistently present.

### `review_quality_indicators`

Stores one quality assessment for each canonical review. Short, low-signal,
repeated, and possible non-English reviews remain available; the flags allow
downstream tasks to filter them explicitly.

## Ingestion Transaction Boundary

Each App is processed in its own database transaction. A successful transaction
stores raw rows, inserts or matches canonical reviews, writes quality flags, and
updates the App-level counters together. A failed App does not roll back other
Apps in the same overall run.
