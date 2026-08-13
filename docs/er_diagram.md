# Entity-Relationship Diagram

![Database ER diagram](er_diagram.svg)

The Mermaid source is also available in
[`er_diagram.mmd`](er_diagram.mmd).

```mermaid
erDiagram
    APPS ||--o{ INGESTION_RUN_APPS : collected_in
    INGESTION_RUNS ||--o{ INGESTION_RUN_APPS : contains
    INGESTION_RUN_APPS ||--o{ RAW_REVIEWS : fetches
    APPS ||--o{ PROCESSED_REVIEWS : owns
    INGESTION_RUN_APPS ||--o{ PROCESSED_REVIEWS : first_or_last_sees
    PROCESSED_REVIEWS o|--o{ RAW_REVIEWS : derived_from
    PROCESSED_REVIEWS ||--o{ REVIEW_QUALITY_INDICATORS : assessed_by

    APPS {
        bigint app_id PK
        text source
        text source_app_id
        text app_name
        text category
        boolean is_active
    }

    INGESTION_RUNS {
        bigint ingestion_run_id PK
        text run_key UK
        text source
        text status
        jsonb configuration
        timestamptz started_at
        timestamptz completed_at
    }

    INGESTION_RUN_APPS {
        bigint ingestion_run_app_id PK
        bigint ingestion_run_id FK
        bigint app_id FK
        text storefront
        text language_code
        text status
        integer fetched_count
        integer inserted_count
        integer duplicate_count
        integer failed_count
    }

    RAW_REVIEWS {
        bigint raw_review_id PK
        bigint ingestion_run_app_id FK
        bigint processed_review_id FK
        text source_review_id
        text processing_outcome
        char payload_hash
        jsonb raw_payload
    }

    PROCESSED_REVIEWS {
        bigint processed_review_id PK
        bigint app_id FK
        text source_review_id
        text review_text
        smallint rating
        text app_version
        text developer_reply
        timestamptz review_timestamp
    }

    REVIEW_QUALITY_INDICATORS {
        bigint processed_review_id PK
        text indicator_version PK
        integer text_length_chars
        boolean is_short_review
        boolean is_low_signal
        boolean is_repeated_text
        boolean is_possible_non_english
    }
```

The diagram separates source observations from canonical reviews. Every source
row is stored in `raw_reviews`, while `processed_reviews` enforces one canonical
row per App and source review ID.
