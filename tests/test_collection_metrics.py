from __future__ import annotations

import unittest

from feedback_ingestion.collection_metrics import BatchMetrics, process_review_batch


class CollectionMetricsTests(unittest.TestCase):
    def test_rows_are_reported_as_distinct_outcomes(self) -> None:
        seen_ids = {"duplicate-id"}
        reviews = [
            {"reviewId": None, "content": "missing"},
            {"reviewId": "duplicate-id", "content": "duplicate"},
            {"reviewId": "bad-1", "content": "bad"},
            {"reviewId": "valid-1", "content": "valid"},
            {"reviewId": "overflow-1", "content": "overflow"},
        ]

        def normalize(review: dict[str, str]) -> dict[str, str]:
            if review["content"] == "bad":
                raise ValueError("invalid source value")
            return {"review_id": review["reviewId"]}

        retained, metrics = process_review_batch(
            reviews,
            seen_ids,
            remaining_capacity=1,
            normalize=normalize,
        )

        self.assertEqual(retained, [{"review_id": "valid-1"}])
        self.assertEqual(metrics.rows_fetched, 5)
        self.assertEqual(metrics.missing_identifiers_excluded, 1)
        self.assertEqual(metrics.duplicate_ids_encountered, 1)
        self.assertEqual(metrics.unique_reviews_retained, 1)
        self.assertEqual(metrics.failed_records, 1)
        self.assertEqual(metrics.rows_skipped_after_target, 1)
        self.assertEqual(metrics.classified_rows, metrics.rows_fetched)

    def test_metrics_can_be_aggregated_across_batches(self) -> None:
        total = BatchMetrics(rows_fetched=2, unique_reviews_retained=2)
        total += BatchMetrics(
            rows_fetched=3,
            duplicate_ids_encountered=1,
            missing_identifiers_excluded=1,
            unique_reviews_retained=1,
        )

        self.assertEqual(total.rows_fetched, 5)
        self.assertEqual(total.unique_reviews_retained, 3)
        self.assertEqual(total.duplicate_ids_encountered, 1)
        self.assertEqual(total.missing_identifiers_excluded, 1)
        self.assertEqual(total.classified_rows, 5)


if __name__ == "__main__":
    unittest.main()
