# Data Dictionary

The schema targets PostgreSQL. “Required” means the column is `NOT NULL`;
database-generated identifiers and timestamps are still marked required.

## `apps`

| Field | Type | Required | Description |
|---|---|---:|---|
| `app_id` | `BIGINT` | Yes | Internal primary key. |
| `source` | `TEXT` | Yes | Source platform, initially `google_play`. |
| `source_app_id` | `TEXT` | Yes | Platform App identifier, such as Android package name. |
| `app_name` | `TEXT` | Yes | Display name observed for the App. |
| `category` | `TEXT` | No | Project category used for grouping and analysis. |
| `is_active` | `BOOLEAN` | Yes | Whether scheduled ingestion is enabled. |
| `created_at` | `TIMESTAMPTZ` | Yes | Row creation time. |
| `updated_at` | `TIMESTAMPTZ` | Yes | Last metadata update time. |

Primary key: `app_id`. Unique constraint: `(source, source_app_id)`.

## `ingestion_runs`

| Field | Type | Required | Description |
|---|---|---:|---|
| `ingestion_run_id` | `BIGINT` | Yes | Internal primary key. |
| `run_key` | `TEXT` | Yes | Unique externally visible run identifier. |
| `source` | `TEXT` | Yes | Source executed by the run. |
| `status` | `TEXT` | Yes | `pending`, `running`, `completed`, `partial`, or `failed`. |
| `collector_version` | `TEXT` | Yes | Version of the collection code. |
| `configuration` | `JSONB` | Yes | Apps, limits, locale, delays, and other run settings. |
| `started_at` | `TIMESTAMPTZ` | Yes | Run start time. |
| `completed_at` | `TIMESTAMPTZ` | No | Run completion time. |
| `error_message` | `TEXT` | No | Run-level failure summary. |
| `created_at` | `TIMESTAMPTZ` | Yes | Row creation time. |

Primary key: `ingestion_run_id`. Unique constraint: `run_key`.

## `ingestion_run_apps`

| Field | Type | Required | Description |
|---|---|---:|---|
| `ingestion_run_app_id` | `BIGINT` | Yes | Internal primary key for one App task. |
| `ingestion_run_id` | `BIGINT` | Yes | Foreign key to the parent ingestion run. |
| `app_id` | `BIGINT` | Yes | Foreign key to the App. |
| `storefront` | `TEXT` | Yes | Country/storefront requested, initially `us`. |
| `language_code` | `TEXT` | Yes | Requested review language, initially `en`. |
| `status` | `TEXT` | Yes | Status of this App within the run. |
| `requested_count` | `INTEGER` | Yes | Target number of unique reviews. |
| `fetched_count` | `INTEGER` | Yes | Source rows returned before filtering. |
| `duplicate_count` | `INTEGER` | Yes | Rows with an already encountered source review ID. |
| `missing_identifier_count` | `INTEGER` | Yes | Rows excluded because the source ID was absent. |
| `unique_retained_count` | `INTEGER` | Yes | Valid unique source rows retained for processing. |
| `target_overflow_count` | `INTEGER` | Yes | Valid rows returned after the requested target was reached. |
| `inserted_count` | `INTEGER` | Yes | New canonical reviews inserted. |
| `existing_review_count` | `INTEGER` | Yes | Canonical reviews already present and matched by ID. |
| `failed_count` | `INTEGER` | Yes | Source rows that failed normalization or persistence. |
| `request_failure_count` | `INTEGER` | Yes | Source requests that remained failed after retries. |
| `checkpoint` | `JSONB` | No | Opaque continuation state for a resumable run. |
| `started_at` | `TIMESTAMPTZ` | No | App-task start time. |
| `completed_at` | `TIMESTAMPTZ` | No | App-task completion time. |
| `error_message` | `TEXT` | No | App-specific failure summary. |

Primary key: `ingestion_run_app_id`. Foreign keys: `ingestion_run_id`,
`app_id`. Unique constraint: `(ingestion_run_id, app_id, storefront,
language_code)`.

## `raw_reviews`

| Field | Type | Required | Description |
|---|---|---:|---|
| `raw_review_id` | `BIGINT` | Yes | Internal primary key for a source observation. |
| `ingestion_run_app_id` | `BIGINT` | Yes | Foreign key to the App task that fetched the row. |
| `processed_review_id` | `BIGINT` | No | Canonical review produced or matched from this row. |
| `source_review_id` | `TEXT` | No | Source identifier; nullable so malformed rows remain traceable. |
| `batch_number` | `INTEGER` | Yes | One-based source batch number. |
| `source_position` | `INTEGER` | Yes | Zero-based position within the batch. |
| `fetched_at` | `TIMESTAMPTZ` | Yes | Time the source row was received. |
| `processing_outcome` | `TEXT` | Yes | `retained`, `duplicate`, `missing_identifier`, `failed`, or `target_overflow`. |
| `processing_error` | `TEXT` | No | Record-level normalization or persistence error. |
| `payload_hash` | `CHAR(64)` | Yes | SHA-256 hash of the canonicalized source payload. |
| `raw_payload` | `JSONB` | Yes | Original review object returned by the source adapter. |
| `created_at` | `TIMESTAMPTZ` | Yes | Row creation time. |

Primary key: `raw_review_id`. Foreign keys: `ingestion_run_app_id`,
`processed_review_id`. Unique constraint: `(ingestion_run_app_id, batch_number,
source_position)`.

## `processed_reviews`

| Field | Type | Required | Description |
|---|---|---:|---|
| `processed_review_id` | `BIGINT` | Yes | Internal primary key for the canonical review. |
| `app_id` | `BIGINT` | Yes | Foreign key to the reviewed App. |
| `source_review_id` | `TEXT` | Yes | Stable review identifier from Google Play. |
| `reviewer_name` | `TEXT` | No | Public reviewer display name returned by the source. |
| `review_text` | `TEXT` | Yes | Review body; an empty source value is retained as empty text. |
| `rating` | `SMALLINT` | Yes | Star rating from 1 through 5. |
| `thumbs_up_count` | `INTEGER` | Yes | Helpful-vote count observed most recently. |
| `review_created_version` | `TEXT` | No | App version associated with the review by the source. |
| `app_version` | `TEXT` | No | Normalized App version; EDA confirmed this can be missing. |
| `review_timestamp` | `TIMESTAMPTZ` | No | Time the review was created or last updated by the source. |
| `developer_reply` | `TEXT` | No | Developer response text, when present. |
| `developer_replied_at` | `TIMESTAMPTZ` | No | Developer response time, when present. |
| `first_seen_run_app_id` | `BIGINT` | Yes | App task that first inserted the review. |
| `last_seen_run_app_id` | `BIGINT` | Yes | Most recent App task that observed the review. |
| `first_seen_at` | `TIMESTAMPTZ` | Yes | First collection time. |
| `last_seen_at` | `TIMESTAMPTZ` | Yes | Most recent collection time. |
| `created_at` | `TIMESTAMPTZ` | Yes | Row creation time. |
| `updated_at` | `TIMESTAMPTZ` | Yes | Last canonical update time. |

Primary key: `processed_review_id`. Foreign keys: `app_id`,
`first_seen_run_app_id`, `last_seen_run_app_id`. Review-level uniqueness:
`(app_id, source_review_id)`.

## `review_quality_indicators`

| Field | Type | Required | Description |
|---|---|---:|---|
| `processed_review_id` | `BIGINT` | Yes | Foreign key to the canonical review and part of the composite primary key. |
| `indicator_version` | `TEXT` | Yes | Quality-rule version and part of the composite primary key. |
| `normalized_text_hash` | `CHAR(64)` | No | Hash used to identify exact normalized-text repetition. |
| `text_length_chars` | `INTEGER` | Yes | Review length in characters. |
| `text_length_words` | `INTEGER` | Yes | Review length in words. |
| `exact_text_repeat_count` | `INTEGER` | Yes | Number of matching normalized texts for the App. |
| `detected_language` | `TEXT` | No | Best-effort language classification. |
| `is_short_review` | `BOOLEAN` | Yes | Whether text is 20 characters or fewer. |
| `is_low_signal` | `BOOLEAN` | Yes | Whether current quality rules mark the text low-signal. |
| `is_repeated_text` | `BOOLEAN` | Yes | Whether normalized text occurs more than once for the App. |
| `is_possible_non_english` | `BOOLEAN` | Yes | Whether language detection suggests non-English text. |
| `is_missing_app_version` | `BOOLEAN` | Yes | Whether the normalized App version is absent. |
| `has_developer_reply` | `BOOLEAN` | Yes | Whether developer reply text is present. |
| `evaluated_at` | `TIMESTAMPTZ` | Yes | Time the indicators were calculated. |

Composite primary key: `(processed_review_id, indicator_version)`. Foreign key:
`processed_review_id`. This preserves one reproducible assessment per review
and rule version while allowing later versions to coexist.
