BEGIN;

CREATE TABLE apps (
    app_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    source TEXT NOT NULL,
    source_app_id TEXT NOT NULL,
    app_name TEXT NOT NULL,
    category TEXT,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT uq_apps_source_app UNIQUE (source, source_app_id)
);

CREATE TABLE ingestion_runs (
    ingestion_run_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    run_key TEXT NOT NULL UNIQUE,
    source TEXT NOT NULL,
    status TEXT NOT NULL,
    collector_version TEXT NOT NULL,
    configuration JSONB NOT NULL DEFAULT '{}'::JSONB,
    started_at TIMESTAMPTZ NOT NULL,
    completed_at TIMESTAMPTZ,
    error_message TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT ck_ingestion_runs_status
        CHECK (status IN ('pending', 'running', 'completed', 'partial', 'failed')),
    CONSTRAINT ck_ingestion_runs_time
        CHECK (completed_at IS NULL OR completed_at >= started_at)
);

CREATE TABLE ingestion_run_apps (
    ingestion_run_app_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    ingestion_run_id BIGINT NOT NULL
        REFERENCES ingestion_runs (ingestion_run_id) ON DELETE CASCADE,
    app_id BIGINT NOT NULL
        REFERENCES apps (app_id) ON DELETE RESTRICT,
    storefront TEXT NOT NULL,
    language_code TEXT NOT NULL,
    status TEXT NOT NULL,
    requested_count INTEGER NOT NULL DEFAULT 0,
    fetched_count INTEGER NOT NULL DEFAULT 0,
    duplicate_count INTEGER NOT NULL DEFAULT 0,
    missing_identifier_count INTEGER NOT NULL DEFAULT 0,
    unique_retained_count INTEGER NOT NULL DEFAULT 0,
    target_overflow_count INTEGER NOT NULL DEFAULT 0,
    inserted_count INTEGER NOT NULL DEFAULT 0,
    existing_review_count INTEGER NOT NULL DEFAULT 0,
    failed_count INTEGER NOT NULL DEFAULT 0,
    request_failure_count INTEGER NOT NULL DEFAULT 0,
    checkpoint JSONB,
    started_at TIMESTAMPTZ,
    completed_at TIMESTAMPTZ,
    error_message TEXT,
    CONSTRAINT uq_ingestion_run_apps
        UNIQUE (ingestion_run_id, app_id, storefront, language_code),
    CONSTRAINT ck_ingestion_run_apps_status
        CHECK (status IN ('pending', 'running', 'completed', 'partial', 'failed')),
    CONSTRAINT ck_ingestion_run_apps_nonnegative
        CHECK (
            requested_count >= 0
            AND fetched_count >= 0
            AND duplicate_count >= 0
            AND missing_identifier_count >= 0
            AND unique_retained_count >= 0
            AND target_overflow_count >= 0
            AND inserted_count >= 0
            AND existing_review_count >= 0
            AND failed_count >= 0
            AND request_failure_count >= 0
        ),
    CONSTRAINT ck_ingestion_run_apps_fetched_reconciliation
        CHECK (
            duplicate_count
            + missing_identifier_count
            + unique_retained_count
            + target_overflow_count
            + failed_count
            <= fetched_count
        ),
    CONSTRAINT ck_ingestion_run_apps_retained_reconciliation
        CHECK (inserted_count + existing_review_count <= unique_retained_count),
    CONSTRAINT ck_ingestion_run_apps_time
        CHECK (
            completed_at IS NULL
            OR started_at IS NULL
            OR completed_at >= started_at
        )
);

CREATE TABLE processed_reviews (
    processed_review_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    app_id BIGINT NOT NULL
        REFERENCES apps (app_id) ON DELETE RESTRICT,
    source_review_id TEXT NOT NULL,
    reviewer_name TEXT,
    review_text TEXT NOT NULL DEFAULT '',
    rating SMALLINT NOT NULL,
    thumbs_up_count INTEGER NOT NULL DEFAULT 0,
    review_created_version TEXT,
    app_version TEXT,
    review_timestamp TIMESTAMPTZ,
    developer_reply TEXT,
    developer_replied_at TIMESTAMPTZ,
    first_seen_run_app_id BIGINT NOT NULL
        REFERENCES ingestion_run_apps (ingestion_run_app_id) ON DELETE RESTRICT,
    last_seen_run_app_id BIGINT NOT NULL
        REFERENCES ingestion_run_apps (ingestion_run_app_id) ON DELETE RESTRICT,
    first_seen_at TIMESTAMPTZ NOT NULL,
    last_seen_at TIMESTAMPTZ NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT uq_processed_reviews_source_id
        UNIQUE (app_id, source_review_id),
    CONSTRAINT ck_processed_reviews_rating CHECK (rating BETWEEN 1 AND 5),
    CONSTRAINT ck_processed_reviews_thumbs_up CHECK (thumbs_up_count >= 0),
    CONSTRAINT ck_processed_reviews_seen_time CHECK (last_seen_at >= first_seen_at)
);

CREATE TABLE raw_reviews (
    raw_review_id BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    ingestion_run_app_id BIGINT NOT NULL
        REFERENCES ingestion_run_apps (ingestion_run_app_id) ON DELETE CASCADE,
    processed_review_id BIGINT
        REFERENCES processed_reviews (processed_review_id) ON DELETE SET NULL,
    source_review_id TEXT,
    batch_number INTEGER NOT NULL,
    source_position INTEGER NOT NULL,
    fetched_at TIMESTAMPTZ NOT NULL,
    processing_outcome TEXT NOT NULL,
    processing_error TEXT,
    payload_hash CHAR(64) NOT NULL,
    raw_payload JSONB NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT CURRENT_TIMESTAMP,
    CONSTRAINT uq_raw_reviews_batch_position
        UNIQUE (ingestion_run_app_id, batch_number, source_position),
    CONSTRAINT ck_raw_reviews_position
        CHECK (batch_number > 0 AND source_position >= 0),
    CONSTRAINT ck_raw_reviews_outcome
        CHECK (
            processing_outcome IN (
                'retained',
                'duplicate',
                'missing_identifier',
                'failed',
                'target_overflow'
            )
        )
);

CREATE TABLE review_quality_indicators (
    processed_review_id BIGINT NOT NULL
        REFERENCES processed_reviews (processed_review_id) ON DELETE CASCADE,
    indicator_version TEXT NOT NULL,
    normalized_text_hash CHAR(64),
    text_length_chars INTEGER NOT NULL,
    text_length_words INTEGER NOT NULL,
    exact_text_repeat_count INTEGER NOT NULL DEFAULT 1,
    detected_language TEXT,
    is_short_review BOOLEAN NOT NULL DEFAULT FALSE,
    is_low_signal BOOLEAN NOT NULL DEFAULT FALSE,
    is_repeated_text BOOLEAN NOT NULL DEFAULT FALSE,
    is_possible_non_english BOOLEAN NOT NULL DEFAULT FALSE,
    is_missing_app_version BOOLEAN NOT NULL DEFAULT FALSE,
    has_developer_reply BOOLEAN NOT NULL DEFAULT FALSE,
    evaluated_at TIMESTAMPTZ NOT NULL,
    CONSTRAINT pk_review_quality_indicators
        PRIMARY KEY (processed_review_id, indicator_version),
    CONSTRAINT ck_quality_lengths
        CHECK (
            text_length_chars >= 0
            AND text_length_words >= 0
            AND exact_text_repeat_count >= 1
        )
);

CREATE INDEX ix_ingestion_run_apps_app_started
    ON ingestion_run_apps (app_id, started_at DESC);

CREATE INDEX ix_raw_reviews_source_review
    ON raw_reviews (source_review_id)
    WHERE source_review_id IS NOT NULL;

CREATE INDEX ix_raw_reviews_run_outcome
    ON raw_reviews (ingestion_run_app_id, processing_outcome);

CREATE INDEX ix_processed_reviews_app_timestamp
    ON processed_reviews (app_id, review_timestamp DESC);

CREATE INDEX ix_processed_reviews_last_seen
    ON processed_reviews (last_seen_at DESC);

CREATE INDEX ix_quality_low_signal
    ON review_quality_indicators (is_low_signal)
    WHERE is_low_signal = TRUE;

COMMIT;
