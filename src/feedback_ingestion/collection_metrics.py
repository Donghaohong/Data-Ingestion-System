from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any, Callable


@dataclass
class BatchMetrics:
    """Mutually exclusive outcomes for every row returned by the source."""

    rows_fetched: int = 0
    duplicate_ids_encountered: int = 0
    missing_identifiers_excluded: int = 0
    unique_reviews_retained: int = 0
    failed_records: int = 0
    rows_skipped_after_target: int = 0

    def as_dict(self) -> dict[str, int]:
        return asdict(self)

    @property
    def classified_rows(self) -> int:
        return (
            self.duplicate_ids_encountered
            + self.missing_identifiers_excluded
            + self.unique_reviews_retained
            + self.failed_records
            + self.rows_skipped_after_target
        )

    def __iadd__(self, other: "BatchMetrics") -> "BatchMetrics":
        for field in self.__dataclass_fields__:
            setattr(self, field, getattr(self, field) + getattr(other, field))
        return self


def process_review_batch(
    reviews: list[dict[str, Any]],
    seen_ids: set[str],
    remaining_capacity: int,
    normalize: Callable[[dict[str, Any]], dict[str, Any]],
) -> tuple[list[dict[str, Any]], BatchMetrics]:
    """Classify every fetched row and retain valid, unique reviews up to capacity."""

    retained: list[dict[str, Any]] = []
    metrics = BatchMetrics(rows_fetched=len(reviews))

    for review in reviews:
        review_id = review.get("reviewId")
        if not review_id:
            metrics.missing_identifiers_excluded += 1
            continue
        if review_id in seen_ids:
            metrics.duplicate_ids_encountered += 1
            continue

        seen_ids.add(review_id)
        if len(retained) >= remaining_capacity:
            metrics.rows_skipped_after_target += 1
            continue

        try:
            retained.append(normalize(review))
        except (KeyError, TypeError, ValueError):
            metrics.failed_records += 1
            continue
        metrics.unique_reviews_retained += 1

    if metrics.classified_rows != metrics.rows_fetched:
        raise AssertionError("every fetched row must have exactly one outcome")

    return retained, metrics
