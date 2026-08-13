from __future__ import annotations

import os
import unittest
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path

import psycopg
from psycopg.conninfo import conninfo_to_dict
from psycopg.rows import dict_row

from feedback_ingestion.controlled_sample import load_controlled_sample
from feedback_ingestion.postgres_ingestion import (
    PostgresIngestionService,
    initialize_schema,
)


ROOT = Path(__file__).resolve().parents[1]
TEST_DATABASE_URL = os.getenv("TEST_DATABASE_URL")


@unittest.skipUnless(
    TEST_DATABASE_URL,
    "TEST_DATABASE_URL is required for PostgreSQL integration tests",
)
class PostgresIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        assert TEST_DATABASE_URL is not None
        database_name = conninfo_to_dict(TEST_DATABASE_URL).get("dbname", "")
        if not database_name.startswith("feedback_ingestion_test"):
            raise RuntimeError(
                "integration tests only run against a database whose name starts "
                "with 'feedback_ingestion_test'"
            )

        with psycopg.connect(TEST_DATABASE_URL, autocommit=True) as connection:
            connection.execute("DROP SCHEMA IF EXISTS public CASCADE")
            connection.execute("CREATE SCHEMA public")
        initialize_schema(TEST_DATABASE_URL, ROOT / "schema" / "schema.sql")

        cls.sample = load_controlled_sample(
            ROOT / "data" / "sample" / "postgres_controlled_sample.csv"
        )
        cls.service = PostgresIngestionService(TEST_DATABASE_URL)

    def fetch_one(self, query: str, parameters: tuple = ()) -> dict:
        assert TEST_DATABASE_URL is not None
        with psycopg.connect(TEST_DATABASE_URL, row_factory=dict_row) as connection:
            row = connection.execute(query, parameters).fetchone()
        self.assertIsNotNone(row)
        return row

    def fetch_all(self, query: str, parameters: tuple = ()) -> list[dict]:
        assert TEST_DATABASE_URL is not None
        with psycopg.connect(TEST_DATABASE_URL, row_factory=dict_row) as connection:
            return list(connection.execute(query, parameters).fetchall())

    def app_counts(self, run_id: int) -> dict[str, dict]:
        rows = self.fetch_all(
            """
            SELECT a.app_name, ira.status, ira.fetched_count,
                   ira.inserted_count, ira.existing_review_count,
                   ira.duplicate_count, ira.missing_identifier_count,
                   ira.unique_retained_count, ira.failed_count
            FROM ingestion_run_apps AS ira
            JOIN apps AS a ON a.app_id = ira.app_id
            WHERE ira.ingestion_run_id = %s
            ORDER BY a.app_name
            """,
            (run_id,),
        )
        return {row["app_name"]: row for row in rows}

    def test_controlled_postgres_workflow(self) -> None:
        run_1_time = datetime(2026, 8, 13, 12, 0, tzinfo=timezone.utc)
        run_2_time = datetime(2026, 8, 13, 13, 0, tzinfo=timezone.utc)
        run_3_time = datetime(2026, 8, 13, 14, 0, tzinfo=timezone.utc)
        run_4_time = datetime(2026, 8, 13, 15, 0, tzinfo=timezone.utc)

        tables = self.fetch_all(
            """
            SELECT table_name
            FROM information_schema.tables
            WHERE table_schema = 'public' AND table_type = 'BASE TABLE'
            ORDER BY table_name
            """
        )
        self.assertEqual(
            {row["table_name"] for row in tables},
            {
                "apps",
                "ingestion_run_apps",
                "ingestion_runs",
                "processed_reviews",
                "raw_reviews",
                "review_quality_indicators",
            },
        )

        first = self.service.ingest(
            self.sample, "controlled-run-1", "quality_v1", run_1_time
        )
        self.assertEqual(first.status, "completed")
        first_counts = self.app_counts(first.ingestion_run_id)
        self.assertEqual(set(first_counts), {"ChatGPT", "Spotify"})
        for counts in first_counts.values():
            self.assertEqual(counts["fetched_count"], 3)
            self.assertEqual(counts["inserted_count"], 3)
            self.assertEqual(counts["existing_review_count"], 0)
            self.assertEqual(counts["duplicate_count"], 0)
            self.assertEqual(counts["failed_count"], 0)
            self.assertEqual(counts["unique_retained_count"], 3)

        totals_after_first = self.fetch_one(
            """
            SELECT
                (SELECT count(*) FROM ingestion_runs) AS runs,
                (SELECT count(*) FROM ingestion_run_apps) AS run_apps,
                (SELECT count(*) FROM raw_reviews) AS raw_reviews,
                (SELECT count(*) FROM processed_reviews) AS processed_reviews,
                (SELECT count(*) FROM review_quality_indicators) AS indicators
            """
        )
        self.assertEqual(
            totals_after_first,
            {
                "runs": 1,
                "run_apps": 2,
                "raw_reviews": 6,
                "processed_reviews": 6,
                "indicators": 6,
            },
        )
        first_seen_before_replay = self.fetch_all(
            """
            SELECT source_review_id, first_seen_at, last_seen_at,
                   first_seen_run_app_id, last_seen_run_app_id
            FROM processed_reviews
            ORDER BY source_review_id
            """
        )

        second = self.service.ingest(
            self.sample, "controlled-run-2", "quality_v1", run_2_time
        )
        self.assertEqual(second.status, "completed")
        self.assertNotEqual(first.ingestion_run_id, second.ingestion_run_id)
        second_counts = self.app_counts(second.ingestion_run_id)
        for counts in second_counts.values():
            self.assertEqual(counts["fetched_count"], 3)
            self.assertEqual(counts["inserted_count"], 0)
            self.assertEqual(counts["existing_review_count"], 3)
            self.assertEqual(counts["duplicate_count"], 0)
            self.assertEqual(counts["failed_count"], 0)
            self.assertEqual(counts["unique_retained_count"], 3)

        after_replay = self.fetch_all(
            """
            SELECT source_review_id, first_seen_at, last_seen_at,
                   first_seen_run_app_id, last_seen_run_app_id
            FROM processed_reviews
            ORDER BY source_review_id
            """
        )
        before_by_id = {
            row["source_review_id"]: row for row in first_seen_before_replay
        }
        for row in after_replay:
            before = before_by_id[row["source_review_id"]]
            self.assertEqual(row["first_seen_at"], before["first_seen_at"])
            self.assertEqual(
                row["first_seen_run_app_id"], before["first_seen_run_app_id"]
            )
            self.assertEqual(row["last_seen_at"], run_2_time)
            self.assertNotEqual(
                row["last_seen_run_app_id"], before["last_seen_run_app_id"]
            )

        totals_after_replay = self.fetch_one(
            """
            SELECT
                (SELECT count(*) FROM ingestion_runs) AS runs,
                (SELECT count(*) FROM raw_reviews) AS raw_reviews,
                (SELECT count(*) FROM processed_reviews) AS processed_reviews,
                (SELECT count(*) FROM review_quality_indicators) AS indicators
            """
        )
        self.assertEqual(totals_after_replay["runs"], 2)
        self.assertEqual(totals_after_replay["raw_reviews"], 12)
        self.assertEqual(totals_after_replay["processed_reviews"], 6)
        self.assertEqual(totals_after_replay["indicators"], 6)

        sample_review = self.sample.apps[0].reviews[0]
        repeated_raw = self.fetch_all(
            """
            SELECT raw_payload
            FROM raw_reviews
            WHERE source_review_id = %s
            ORDER BY raw_review_id
            """,
            (sample_review.source_review_id,),
        )
        self.assertEqual(len(repeated_raw), 2)
        self.assertEqual(repeated_raw[0]["raw_payload"], sample_review.raw_payload)
        self.assertEqual(repeated_raw[1]["raw_payload"], sample_review.raw_payload)

        refreshed_payload = dict(sample_review.raw_payload)
        refreshed_payload.update(
            {
                "thumbs_up_count": "99",
                "app_version": "controlled-2.0",
                "developer_reply": "Controlled integration reply",
            }
        )
        refreshed_review = replace(
            sample_review,
            thumbs_up_count=99,
            app_version="controlled-2.0",
            developer_reply="Controlled integration reply",
            raw_payload=refreshed_payload,
        )
        duplicate_observation = replace(
            refreshed_review,
            source_position=3,
        )
        refreshed_first_app = replace(
            self.sample.apps[0],
            reviews=(
                refreshed_review,
                *self.sample.apps[0].reviews[1:],
                duplicate_observation,
            ),
        )
        refreshed_sample = replace(
            self.sample,
            apps=(refreshed_first_app, self.sample.apps[1]),
        )
        third = self.service.ingest(
            refreshed_sample, "controlled-run-3", "quality_v2", run_3_time
        )
        self.assertEqual(third.status, "completed")
        third_counts = self.app_counts(third.ingestion_run_id)
        self.assertEqual(third_counts["ChatGPT"]["fetched_count"], 4)
        self.assertEqual(third_counts["ChatGPT"]["duplicate_count"], 1)
        self.assertEqual(third_counts["ChatGPT"]["unique_retained_count"], 3)
        self.assertEqual(third_counts["ChatGPT"]["existing_review_count"], 3)
        refreshed_row = self.fetch_one(
            """
            SELECT thumbs_up_count, app_version, developer_reply,
                   first_seen_at, last_seen_at
            FROM processed_reviews
            WHERE source_review_id = %s
            """,
            (sample_review.source_review_id,),
        )
        self.assertEqual(refreshed_row["thumbs_up_count"], 99)
        self.assertEqual(refreshed_row["app_version"], "controlled-2.0")
        self.assertEqual(
            refreshed_row["developer_reply"], "Controlled integration reply"
        )
        self.assertEqual(refreshed_row["first_seen_at"], run_1_time)
        self.assertEqual(refreshed_row["last_seen_at"], run_3_time)
        quality_versions = self.fetch_one(
            """
            SELECT count(*) AS total,
                   count(*) FILTER (WHERE indicator_version = 'quality_v1') AS v1,
                   count(*) FILTER (WHERE indicator_version = 'quality_v2') AS v2
            FROM review_quality_indicators
            """
        )
        self.assertEqual(quality_versions, {"total": 12, "v1": 6, "v2": 6})

        spotify_before_failure = self.fetch_all(
            """
            SELECT source_review_id, last_seen_run_app_id, last_seen_at,
                   thumbs_up_count, app_version, developer_reply
            FROM processed_reviews
            WHERE app_id = (
                SELECT app_id FROM apps WHERE source_app_id = 'com.spotify.music'
            )
            ORDER BY source_review_id
            """
        )
        invalid_review = self.sample.apps[1].reviews[1]
        invalid_payload = dict(invalid_review.raw_payload)
        invalid_payload["rating"] = "6"
        invalid_review = replace(
            invalid_review,
            rating=6,
            raw_payload=invalid_payload,
        )
        failing_app = replace(
            self.sample.apps[1],
            reviews=(
                self.sample.apps[1].reviews[0],
                invalid_review,
                self.sample.apps[1].reviews[2],
            ),
        )
        failure_sample = replace(
            self.sample,
            apps=(self.sample.apps[0], failing_app),
        )
        fourth = self.service.ingest(
            failure_sample, "controlled-run-4", "quality_v2", run_4_time
        )
        self.assertEqual(fourth.status, "partial")
        fourth_counts = self.app_counts(fourth.ingestion_run_id)
        self.assertEqual(fourth_counts["ChatGPT"]["status"], "completed")
        self.assertEqual(fourth_counts["ChatGPT"]["existing_review_count"], 3)
        self.assertEqual(fourth_counts["ChatGPT"]["failed_count"], 0)
        self.assertEqual(fourth_counts["Spotify"]["status"], "failed")
        self.assertEqual(fourth_counts["Spotify"]["fetched_count"], 3)
        self.assertEqual(fourth_counts["Spotify"]["failed_count"], 3)
        self.assertEqual(fourth_counts["Spotify"]["inserted_count"], 0)
        self.assertEqual(fourth_counts["Spotify"]["existing_review_count"], 0)

        spotify_after_failure = self.fetch_all(
            """
            SELECT source_review_id, last_seen_run_app_id, last_seen_at,
                   thumbs_up_count, app_version, developer_reply
            FROM processed_reviews
            WHERE app_id = (
                SELECT app_id FROM apps WHERE source_app_id = 'com.spotify.music'
            )
            ORDER BY source_review_id
            """
        )
        self.assertEqual(spotify_after_failure, spotify_before_failure)

        failed_raw = self.fetch_all(
            """
            SELECT rr.processing_outcome, rr.processing_error,
                   rr.processed_review_id, rr.raw_payload
            FROM raw_reviews AS rr
            JOIN ingestion_run_apps AS ira
              ON ira.ingestion_run_app_id = rr.ingestion_run_app_id
            JOIN apps AS a ON a.app_id = ira.app_id
            WHERE ira.ingestion_run_id = %s AND a.app_name = 'Spotify'
            ORDER BY rr.source_position
            """,
            (fourth.ingestion_run_id,),
        )
        self.assertEqual(len(failed_raw), 3)
        self.assertTrue(
            all(row["processing_outcome"] == "failed" for row in failed_raw)
        )
        self.assertTrue(
            all(
                "rating must be between 1 and 5" in row["processing_error"]
                for row in failed_raw
            )
        )
        self.assertTrue(
            all(row["processed_review_id"] is None for row in failed_raw)
        )

        final_totals = self.fetch_one(
            """
            SELECT
                (SELECT count(*) FROM ingestion_runs) AS runs,
                (SELECT count(*) FROM ingestion_run_apps) AS run_apps,
                (SELECT count(*) FROM raw_reviews) AS raw_reviews,
                (SELECT count(*) FROM processed_reviews) AS processed_reviews,
                (SELECT count(*) FROM review_quality_indicators) AS indicators
            """
        )
        self.assertEqual(
            final_totals,
            {
                "runs": 4,
                "run_apps": 8,
                "raw_reviews": 25,
                "processed_reviews": 6,
                "indicators": 12,
            },
        )

        reconciliation_errors = self.fetch_one(
            """
            SELECT count(*) AS count
            FROM ingestion_run_apps
            WHERE fetched_count <>
                duplicate_count + missing_identifier_count
                + unique_retained_count + target_overflow_count + failed_count
               OR unique_retained_count <>
                inserted_count + existing_review_count
            """
        )
        self.assertEqual(reconciliation_errors["count"], 0)

        orphan_counts = self.fetch_one(
            """
            SELECT
                (SELECT count(*) FROM ingestion_run_apps ira
                 LEFT JOIN ingestion_runs ir
                   ON ir.ingestion_run_id = ira.ingestion_run_id
                 WHERE ir.ingestion_run_id IS NULL) AS run_app_without_run,
                (SELECT count(*) FROM raw_reviews rr
                 LEFT JOIN ingestion_run_apps ira
                   ON ira.ingestion_run_app_id = rr.ingestion_run_app_id
                 WHERE ira.ingestion_run_app_id IS NULL) AS raw_without_run_app,
                (SELECT count(*) FROM raw_reviews rr
                 LEFT JOIN processed_reviews pr
                   ON pr.processed_review_id = rr.processed_review_id
                 WHERE rr.processed_review_id IS NOT NULL
                   AND pr.processed_review_id IS NULL) AS raw_without_processed,
                (SELECT count(*) FROM processed_reviews pr
                 LEFT JOIN apps a ON a.app_id = pr.app_id
                 WHERE a.app_id IS NULL) AS processed_without_app,
                (SELECT count(*) FROM review_quality_indicators qi
                 LEFT JOIN processed_reviews pr
                   ON pr.processed_review_id = qi.processed_review_id
                 WHERE pr.processed_review_id IS NULL) AS quality_without_processed
            """
        )
        self.assertTrue(all(value == 0 for value in orphan_counts.values()))


if __name__ == "__main__":
    unittest.main()
