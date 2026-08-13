from __future__ import annotations

import argparse
import json
import os

import psycopg
from psycopg.rows import dict_row


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Export controlled PostgreSQL integration results as JSON."
    )
    parser.add_argument(
        "--database-url",
        default=os.getenv("TEST_DATABASE_URL"),
        help="PostgreSQL DSN; defaults to TEST_DATABASE_URL.",
    )
    return parser.parse_args()


def fetch_all(connection: psycopg.Connection, query: str) -> list[dict]:
    return list(connection.execute(query).fetchall())


def main() -> None:
    args = parse_args()
    if not args.database_url:
        raise SystemExit("--database-url or TEST_DATABASE_URL is required")

    with psycopg.connect(args.database_url, row_factory=dict_row) as connection:
        connection.execute("SET TIME ZONE 'UTC'")
        server = connection.execute(
            "SELECT current_database() AS database, version() AS version"
        ).fetchone()
        tables = fetch_all(
            connection,
            """
            SELECT table_name
            FROM information_schema.tables
            WHERE table_schema = 'public' AND table_type = 'BASE TABLE'
            ORDER BY table_name
            """,
        )
        runs = fetch_all(
            connection,
            """
            SELECT ingestion_run_id, run_key, status,
                   started_at, completed_at, error_message
            FROM ingestion_runs
            ORDER BY ingestion_run_id
            """,
        )
        app_runs = fetch_all(
            connection,
            """
            SELECT ir.run_key, a.app_name, ira.status,
                   ira.fetched_count, ira.inserted_count,
                   ira.existing_review_count, ira.duplicate_count,
                   ira.missing_identifier_count,
                   ira.unique_retained_count, ira.failed_count
            FROM ingestion_run_apps ira
            JOIN ingestion_runs ir
              ON ir.ingestion_run_id = ira.ingestion_run_id
            JOIN apps a ON a.app_id = ira.app_id
            ORDER BY ir.ingestion_run_id, a.app_name
            """,
        )
        totals = connection.execute(
            """
            SELECT
                (SELECT count(*) FROM apps) AS apps,
                (SELECT count(*) FROM ingestion_runs) AS ingestion_runs,
                (SELECT count(*) FROM ingestion_run_apps) AS ingestion_run_apps,
                (SELECT count(*) FROM raw_reviews) AS raw_reviews,
                (SELECT count(*) FROM processed_reviews) AS processed_reviews,
                (SELECT count(*) FROM review_quality_indicators)
                    AS quality_indicators
            """
        ).fetchone()
        quality_versions = fetch_all(
            connection,
            """
            SELECT indicator_version, count(*) AS assessments
            FROM review_quality_indicators
            GROUP BY indicator_version
            ORDER BY indicator_version
            """,
        )
        raw_outcomes = fetch_all(
            connection,
            """
            SELECT processing_outcome, count(*) AS observations
            FROM raw_reviews
            GROUP BY processing_outcome
            ORDER BY processing_outcome
            """,
        )
        reconciliation_errors = connection.execute(
            """
            SELECT count(*) AS count
            FROM ingestion_run_apps
            WHERE fetched_count <>
                duplicate_count + missing_identifier_count
                + unique_retained_count + target_overflow_count + failed_count
               OR unique_retained_count <>
                inserted_count + existing_review_count
            """
        ).fetchone()["count"]
        orphan_counts = connection.execute(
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
        ).fetchone()

    payload = {
        "server": server,
        "tables": [row["table_name"] for row in tables],
        "runs": runs,
        "app_runs": app_runs,
        "totals": totals,
        "quality_versions": quality_versions,
        "raw_outcomes": raw_outcomes,
        "reconciliation_errors": reconciliation_errors,
        "orphan_counts": orphan_counts,
    }
    print(json.dumps(payload, indent=2, default=str))


if __name__ == "__main__":
    main()
