from __future__ import annotations

import csv
import json
import re
import unittest
from collections import Counter
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


class SampleDataTests(unittest.TestCase):
    def test_sample_is_balanced_anonymized_and_unique(self) -> None:
        sample_path = ROOT / "data" / "sample" / "google_play_reviews_sample.csv"
        with sample_path.open("r", encoding="utf-8", newline="") as handle:
            rows = list(csv.DictReader(handle))

        self.assertEqual(len(rows), 50)
        self.assertEqual(set(Counter(row["app_id"] for row in rows).values()), {5})
        self.assertTrue(all(row["review_id"].strip() for row in rows))
        self.assertEqual(
            len({(row["app_id"], row["review_id"]) for row in rows}),
            len(rows),
        )
        self.assertTrue(
            all(
                not row["reviewer_name"]
                or row["reviewer_name"].startswith("reviewer_")
                for row in rows
            )
        )

    def test_notebook_is_valid_and_uses_sample_fallback(self) -> None:
        notebook_path = ROOT / "notebooks" / "google_play_eda.ipynb"
        notebook = json.loads(notebook_path.read_text(encoding="utf-8"))
        self.assertEqual(notebook["nbformat"], 4)
        self.assertGreaterEqual(len(notebook["cells"]), 6)
        source = "\n".join(
            line
            for cell in notebook["cells"]
            for line in cell.get("source", [])
        )
        self.assertIn("google_play_reviews_sample.csv", source)
        self.assertIn("duplicate_review_id_rows", source)

    def test_controlled_postgres_sample_contains_two_apps(self) -> None:
        sample_path = ROOT / "data" / "sample" / "postgres_controlled_sample.csv"
        with sample_path.open("r", encoding="utf-8", newline="") as handle:
            rows = list(csv.DictReader(handle))
        counts = Counter(row["app_name"] for row in rows)
        self.assertEqual(counts, {"ChatGPT": 3, "Spotify": 3})


class SchemaContractTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.schema = (ROOT / "schema" / "schema.sql").read_text(encoding="utf-8")
        cls.compact_schema = re.sub(r"\s+", " ", cls.schema.lower())

    def test_required_tables_are_defined(self) -> None:
        required_tables = {
            "apps",
            "ingestion_runs",
            "ingestion_run_apps",
            "raw_reviews",
            "processed_reviews",
            "review_quality_indicators",
        }
        found_tables = set(
            re.findall(r"create table\s+([a-z_]+)", self.compact_schema)
        )
        self.assertTrue(required_tables.issubset(found_tables))

    def test_review_level_uniqueness_is_enforced(self) -> None:
        self.assertIn(
            "unique (app_id, source_review_id)",
            self.compact_schema,
        )

    def test_quality_assessments_are_versioned(self) -> None:
        self.assertIn(
            "primary key (processed_review_id, indicator_version)",
            self.compact_schema,
        )

    def test_raw_payload_and_traceability_fields_exist(self) -> None:
        self.assertIn("raw_payload jsonb not null", self.compact_schema)
        self.assertIn("payload_hash char(64) not null", self.compact_schema)
        self.assertIn(
            "ingestion_run_app_id bigint not null references ingestion_run_apps",
            self.compact_schema,
        )

    def test_app_level_run_counts_are_separate(self) -> None:
        for field in (
            "fetched_count",
            "duplicate_count",
            "missing_identifier_count",
            "unique_retained_count",
            "inserted_count",
            "existing_review_count",
            "failed_count",
            "request_failure_count",
        ):
            self.assertRegex(self.compact_schema, rf"\b{field}\b")

    def test_optional_source_fields_remain_nullable(self) -> None:
        processed_table = self.compact_schema.split(
            "create table processed_reviews", maxsplit=1
        )[1].split("create table raw_reviews", maxsplit=1)[0]
        self.assertIn("app_version text,", processed_table)
        self.assertIn("developer_reply text,", processed_table)
        self.assertNotIn("app_version text not null", processed_table)
        self.assertNotIn("developer_reply text not null", processed_table)

    def test_all_foreign_key_targets_are_present(self) -> None:
        table_names = set(
            re.findall(r"create table\s+([a-z_]+)", self.compact_schema)
        )
        references = set(
            re.findall(r"references\s+([a-z_]+)", self.compact_schema)
        )
        self.assertTrue(references.issubset(table_names))


if __name__ == "__main__":
    unittest.main()
