from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import psycopg
from psycopg import Connection
from psycopg.types.json import Jsonb

from .controlled_sample import AppSample, ControlledSample, ReviewObservation


COLLECTOR_VERSION = "controlled-postgres-v1"


@dataclass(frozen=True)
class AppRunResult:
    app_name: str
    status: str
    fetched_count: int
    inserted_count: int
    existing_review_count: int
    duplicate_count: int
    missing_identifier_count: int
    unique_retained_count: int
    failed_count: int
    error_message: str | None = None


@dataclass(frozen=True)
class IngestionResult:
    ingestion_run_id: int
    run_key: str
    status: str
    apps: tuple[AppRunResult, ...]

    def as_dict(self) -> dict[str, Any]:
        return {
            "ingestion_run_id": self.ingestion_run_id,
            "run_key": self.run_key,
            "status": self.status,
            "apps": [asdict(app) for app in self.apps],
        }


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def initialize_schema(database_url: str, schema_path: Path) -> None:
    schema = schema_path.read_text(encoding="utf-8")
    with psycopg.connect(database_url, autocommit=True) as connection:
        connection.execute(schema, prepare=False)


class PostgresIngestionService:
    def __init__(self, database_url: str) -> None:
        self.database_url = database_url

    def ingest(
        self,
        sample: ControlledSample,
        run_key: str,
        indicator_version: str,
        observed_at: datetime | None = None,
    ) -> IngestionResult:
        run_time = observed_at or utc_now()
        if run_time.tzinfo is None:
            raise ValueError("observed_at must include a timezone")
        if not indicator_version.strip():
            raise ValueError("indicator_version must not be empty")

        ingestion_run_id, app_ids = self._create_run(sample, run_key, run_time)
        results: list[AppRunResult] = []

        for app in sample.apps:
            app_id = app_ids[app.source_app_id]
            started_at = utc_now()
            try:
                result = self._ingest_app(
                    ingestion_run_id,
                    app_id,
                    app,
                    sample,
                    indicator_version,
                    run_time,
                    started_at,
                )
            except Exception as exc:
                result = self._record_failed_app(
                    ingestion_run_id,
                    app_id,
                    app,
                    sample,
                    started_at,
                    exc,
                )
            results.append(result)

        run_status = self._complete_run(ingestion_run_id, results)
        return IngestionResult(
            ingestion_run_id=ingestion_run_id,
            run_key=run_key,
            status=run_status,
            apps=tuple(results),
        )

    def _create_run(
        self,
        sample: ControlledSample,
        run_key: str,
        started_at: datetime,
    ) -> tuple[int, dict[str, int]]:
        configuration = {
            "mode": "controlled_sample",
            "storefront": sample.storefront,
            "language_code": sample.language_code,
            "apps": [app.source_app_id for app in sample.apps],
        }
        app_ids: dict[str, int] = {}

        with psycopg.connect(self.database_url) as connection:
            ingestion_run_id = connection.execute(
                """
                INSERT INTO ingestion_runs (
                    run_key, source, status, collector_version,
                    configuration, started_at
                )
                VALUES (%s, %s, 'running', %s, %s, %s)
                RETURNING ingestion_run_id
                """,
                (
                    run_key,
                    sample.source,
                    COLLECTOR_VERSION,
                    Jsonb(configuration),
                    started_at,
                ),
            ).fetchone()[0]

            for app in sample.apps:
                app_id = connection.execute(
                    """
                    INSERT INTO apps (
                        source, source_app_id, app_name, category
                    )
                    VALUES (%s, %s, %s, %s)
                    ON CONFLICT (source, source_app_id) DO UPDATE SET
                        app_name = EXCLUDED.app_name,
                        category = EXCLUDED.category,
                        updated_at = CURRENT_TIMESTAMP
                    RETURNING app_id
                    """,
                    (
                        sample.source,
                        app.source_app_id,
                        app.app_name,
                        app.category,
                    ),
                ).fetchone()[0]
                app_ids[app.source_app_id] = app_id

        return ingestion_run_id, app_ids

    def _ingest_app(
        self,
        ingestion_run_id: int,
        app_id: int,
        app: AppSample,
        sample: ControlledSample,
        indicator_version: str,
        observed_at: datetime,
        started_at: datetime,
    ) -> AppRunResult:
        counters = {
            "fetched": len(app.reviews),
            "inserted": 0,
            "existing": 0,
            "duplicate": 0,
            "missing": 0,
            "retained": 0,
            "failed": 0,
        }
        seen_ids: set[str] = set()
        canonical_ids: dict[str, int] = {}

        with psycopg.connect(self.database_url) as connection:
            run_app_id = connection.execute(
                """
                INSERT INTO ingestion_run_apps (
                    ingestion_run_id, app_id, storefront, language_code,
                    status, requested_count, started_at
                )
                VALUES (%s, %s, %s, %s, 'running', %s, %s)
                RETURNING ingestion_run_app_id
                """,
                (
                    ingestion_run_id,
                    app_id,
                    sample.storefront,
                    sample.language_code,
                    len(app.reviews),
                    started_at,
                ),
            ).fetchone()[0]

            for observation in app.reviews:
                review_id = observation.source_review_id
                if not review_id:
                    counters["missing"] += 1
                    self._insert_raw(
                        connection,
                        run_app_id,
                        observation,
                        None,
                        "missing_identifier",
                    )
                    continue

                if review_id in seen_ids:
                    counters["duplicate"] += 1
                    self._insert_raw(
                        connection,
                        run_app_id,
                        observation,
                        canonical_ids[review_id],
                        "duplicate",
                    )
                    continue

                self._validate_observation(observation)
                seen_ids.add(review_id)
                processed_review_id, inserted = self._upsert_processed_review(
                    connection,
                    app_id,
                    run_app_id,
                    observation,
                    observed_at,
                )
                canonical_ids[review_id] = processed_review_id
                counters["retained"] += 1
                counters["inserted" if inserted else "existing"] += 1

                self._insert_quality_assessment(
                    connection,
                    processed_review_id,
                    indicator_version,
                    observation,
                    observed_at,
                )
                self._insert_raw(
                    connection,
                    run_app_id,
                    observation,
                    processed_review_id,
                    "retained",
                )

            completed_at = utc_now()
            connection.execute(
                """
                UPDATE ingestion_run_apps
                SET status = 'completed',
                    fetched_count = %s,
                    duplicate_count = %s,
                    missing_identifier_count = %s,
                    unique_retained_count = %s,
                    inserted_count = %s,
                    existing_review_count = %s,
                    failed_count = %s,
                    completed_at = %s
                WHERE ingestion_run_app_id = %s
                """,
                (
                    counters["fetched"],
                    counters["duplicate"],
                    counters["missing"],
                    counters["retained"],
                    counters["inserted"],
                    counters["existing"],
                    counters["failed"],
                    completed_at,
                    run_app_id,
                ),
            )

        return AppRunResult(
            app_name=app.app_name,
            status="completed",
            fetched_count=counters["fetched"],
            inserted_count=counters["inserted"],
            existing_review_count=counters["existing"],
            duplicate_count=counters["duplicate"],
            missing_identifier_count=counters["missing"],
            unique_retained_count=counters["retained"],
            failed_count=counters["failed"],
        )

    def _record_failed_app(
        self,
        ingestion_run_id: int,
        app_id: int,
        app: AppSample,
        sample: ControlledSample,
        started_at: datetime,
        error: Exception,
    ) -> AppRunResult:
        error_message = f"{type(error).__name__}: {error}"[:2000]
        fetched_count = len(app.reviews)
        with psycopg.connect(self.database_url) as connection:
            run_app_id = connection.execute(
                """
                INSERT INTO ingestion_run_apps (
                    ingestion_run_id, app_id, storefront, language_code,
                    status, requested_count, fetched_count, failed_count,
                    started_at, completed_at, error_message
                )
                VALUES (
                    %s, %s, %s, %s, 'failed', %s, %s, %s, %s, %s, %s
                )
                RETURNING ingestion_run_app_id
                """,
                (
                    ingestion_run_id,
                    app_id,
                    sample.storefront,
                    sample.language_code,
                    fetched_count,
                    fetched_count,
                    fetched_count,
                    started_at,
                    utc_now(),
                    error_message,
                ),
            ).fetchone()[0]

            for observation in app.reviews:
                self._insert_raw(
                    connection,
                    run_app_id,
                    observation,
                    None,
                    "failed",
                    error_message,
                )

        return AppRunResult(
            app_name=app.app_name,
            status="failed",
            fetched_count=fetched_count,
            inserted_count=0,
            existing_review_count=0,
            duplicate_count=0,
            missing_identifier_count=0,
            unique_retained_count=0,
            failed_count=fetched_count,
            error_message=error_message,
        )

    def _complete_run(
        self, ingestion_run_id: int, results: list[AppRunResult]
    ) -> str:
        completed = sum(result.status == "completed" for result in results)
        if completed == len(results):
            status = "completed"
        elif completed:
            status = "partial"
        else:
            status = "failed"

        errors = "; ".join(
            f"{result.app_name}: {result.error_message}"
            for result in results
            if result.error_message
        )
        with psycopg.connect(self.database_url) as connection:
            connection.execute(
                """
                UPDATE ingestion_runs
                SET status = %s, completed_at = %s, error_message = %s
                WHERE ingestion_run_id = %s
                """,
                (status, utc_now(), errors or None, ingestion_run_id),
            )
        return status

    @staticmethod
    def _validate_observation(observation: ReviewObservation) -> None:
        if not 1 <= observation.rating <= 5:
            raise ValueError(
                f"rating must be between 1 and 5 for review "
                f"{observation.source_review_id}"
            )
        if observation.thumbs_up_count < 0:
            raise ValueError("thumbs_up_count must not be negative")
        if observation.quality.text_length_chars < 0:
            raise ValueError("text_length_chars must not be negative")
        if observation.quality.text_length_words < 0:
            raise ValueError("text_length_words must not be negative")
        if observation.quality.exact_text_repeat_count < 1:
            raise ValueError("exact_text_repeat_count must be positive")

    @staticmethod
    def _upsert_processed_review(
        connection: Connection[Any],
        app_id: int,
        run_app_id: int,
        observation: ReviewObservation,
        observed_at: datetime,
    ) -> tuple[int, bool]:
        values = (
            app_id,
            observation.source_review_id,
            observation.reviewer_name,
            observation.review_text,
            observation.rating,
            observation.thumbs_up_count,
            observation.review_created_version,
            observation.app_version,
            observation.review_timestamp,
            observation.developer_reply,
            observation.developer_replied_at,
            run_app_id,
            run_app_id,
            observed_at,
            observed_at,
        )
        inserted = connection.execute(
            """
            INSERT INTO processed_reviews (
                app_id, source_review_id, reviewer_name, review_text, rating,
                thumbs_up_count, review_created_version, app_version,
                review_timestamp, developer_reply, developer_replied_at,
                first_seen_run_app_id, last_seen_run_app_id,
                first_seen_at, last_seen_at
            )
            VALUES (
                %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s,
                %s, %s, %s, %s
            )
            ON CONFLICT (app_id, source_review_id) DO NOTHING
            RETURNING processed_review_id
            """,
            values,
        ).fetchone()
        if inserted:
            return inserted[0], True

        updated = connection.execute(
            """
            UPDATE processed_reviews
            SET reviewer_name = %s,
                review_text = %s,
                rating = %s,
                thumbs_up_count = %s,
                review_created_version = %s,
                app_version = %s,
                review_timestamp = %s,
                developer_reply = %s,
                developer_replied_at = %s,
                last_seen_run_app_id = %s,
                last_seen_at = %s,
                updated_at = CURRENT_TIMESTAMP
            WHERE app_id = %s AND source_review_id = %s
            RETURNING processed_review_id
            """,
            (
                observation.reviewer_name,
                observation.review_text,
                observation.rating,
                observation.thumbs_up_count,
                observation.review_created_version,
                observation.app_version,
                observation.review_timestamp,
                observation.developer_reply,
                observation.developer_replied_at,
                run_app_id,
                observed_at,
                app_id,
                observation.source_review_id,
            ),
        ).fetchone()
        if not updated:
            raise RuntimeError("canonical review disappeared during upsert")
        return updated[0], False

    @staticmethod
    def _insert_quality_assessment(
        connection: Connection[Any],
        processed_review_id: int,
        indicator_version: str,
        observation: ReviewObservation,
        evaluated_at: datetime,
    ) -> None:
        quality = observation.quality
        connection.execute(
            """
            INSERT INTO review_quality_indicators (
                processed_review_id, indicator_version, normalized_text_hash,
                text_length_chars, text_length_words,
                exact_text_repeat_count, detected_language, is_short_review,
                is_low_signal, is_repeated_text, is_possible_non_english,
                is_missing_app_version, has_developer_reply, evaluated_at
            )
            VALUES (
                %s, %s, %s, %s, %s, %s, %s,
                %s, %s, %s, %s, %s, %s, %s
            )
            ON CONFLICT (processed_review_id, indicator_version) DO NOTHING
            """,
            (
                processed_review_id,
                indicator_version,
                quality.normalized_text_hash,
                quality.text_length_chars,
                quality.text_length_words,
                quality.exact_text_repeat_count,
                quality.detected_language,
                quality.is_short_review,
                quality.is_low_signal,
                quality.is_repeated_text,
                quality.is_possible_non_english,
                quality.is_missing_app_version,
                quality.has_developer_reply,
                evaluated_at,
            ),
        )

    @staticmethod
    def _insert_raw(
        connection: Connection[Any],
        run_app_id: int,
        observation: ReviewObservation,
        processed_review_id: int | None,
        outcome: str,
        processing_error: str | None = None,
    ) -> None:
        canonical_json = json.dumps(
            observation.raw_payload,
            ensure_ascii=False,
            sort_keys=True,
            separators=(",", ":"),
        )
        payload_hash = hashlib.sha256(canonical_json.encode("utf-8")).hexdigest()
        connection.execute(
            """
            INSERT INTO raw_reviews (
                ingestion_run_app_id, processed_review_id, source_review_id,
                batch_number, source_position, fetched_at,
                processing_outcome, processing_error, payload_hash, raw_payload
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
            """,
            (
                run_app_id,
                processed_review_id,
                observation.source_review_id,
                observation.batch_number,
                observation.source_position,
                utc_now(),
                outcome,
                processing_error,
                payload_hash,
                Jsonb(observation.raw_payload),
            ),
        )
