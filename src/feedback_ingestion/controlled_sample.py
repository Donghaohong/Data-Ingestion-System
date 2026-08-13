from __future__ import annotations

import csv
import hashlib
import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any


@dataclass(frozen=True)
class QualityAssessment:
    normalized_text_hash: str | None
    text_length_chars: int
    text_length_words: int
    exact_text_repeat_count: int
    detected_language: str | None
    is_short_review: bool
    is_low_signal: bool
    is_repeated_text: bool
    is_possible_non_english: bool
    is_missing_app_version: bool
    has_developer_reply: bool


@dataclass(frozen=True)
class ReviewObservation:
    source_review_id: str | None
    reviewer_name: str | None
    review_text: str
    rating: int
    thumbs_up_count: int
    review_created_version: str | None
    app_version: str | None
    review_timestamp: datetime | None
    developer_reply: str | None
    developer_replied_at: datetime | None
    batch_number: int
    source_position: int
    quality: QualityAssessment
    raw_payload: dict[str, Any]


@dataclass(frozen=True)
class AppSample:
    source_app_id: str
    app_name: str
    category: str | None
    reviews: tuple[ReviewObservation, ...]


@dataclass(frozen=True)
class ControlledSample:
    source: str
    storefront: str
    language_code: str
    apps: tuple[AppSample, ...]


def _optional(value: str | None) -> str | None:
    if value is None or not value.strip():
        return None
    return value


def _integer(value: str | None, default: int = 0) -> int:
    if value is None or not value.strip():
        return default
    return int(value)


def _boolean(value: str | None) -> bool:
    return str(value).strip().lower() in {"true", "1", "yes"}


def _timestamp(value: str | None) -> datetime | None:
    normalized = _optional(value)
    return datetime.fromisoformat(normalized) if normalized else None


def _quality_from_row(row: dict[str, str]) -> QualityAssessment:
    normalized_text = row.get("normalized_text", "")
    normalized_hash = (
        hashlib.sha256(normalized_text.encode("utf-8")).hexdigest()
        if normalized_text
        else None
    )
    return QualityAssessment(
        normalized_text_hash=normalized_hash,
        text_length_chars=_integer(row.get("text_length_chars")),
        text_length_words=_integer(row.get("text_length_words")),
        exact_text_repeat_count=_integer(
            row.get("exact_text_repeat_count"), default=1
        ),
        detected_language=_optional(row.get("detected_language")),
        is_short_review=_boolean(row.get("is_short_review")),
        is_low_signal=_boolean(row.get("is_low_signal")),
        is_repeated_text=_boolean(row.get("is_repeated_text")),
        is_possible_non_english=_boolean(row.get("is_possible_non_english")),
        is_missing_app_version=_boolean(row.get("is_missing_app_version")),
        has_developer_reply=_boolean(row.get("has_developer_reply")),
    )


def _observation_from_row(
    row: dict[str, str], source_position: int
) -> ReviewObservation:
    raw_payload = json.loads(json.dumps(row, ensure_ascii=False))
    return ReviewObservation(
        source_review_id=_optional(row.get("review_id")),
        reviewer_name=_optional(row.get("reviewer_name")),
        review_text=row.get("review_text", ""),
        rating=_integer(row.get("rating")),
        thumbs_up_count=_integer(row.get("thumbs_up_count")),
        review_created_version=_optional(row.get("review_created_version")),
        app_version=_optional(row.get("app_version")),
        review_timestamp=_timestamp(row.get("review_timestamp_utc")),
        developer_reply=_optional(row.get("developer_reply")),
        developer_replied_at=_timestamp(row.get("developer_replied_at_utc")),
        batch_number=1,
        source_position=source_position,
        quality=_quality_from_row(row),
        raw_payload=raw_payload,
    )


def load_controlled_sample(path: Path) -> ControlledSample:
    grouped: dict[str, dict[str, Any]] = {}

    with path.open("r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames is None:
            raise ValueError("controlled sample CSV has no header")

        for row in reader:
            source_app_id = row["app_id"]
            app = grouped.setdefault(
                source_app_id,
                {
                    "app_name": row["app_name"],
                    "category": _optional(row.get("category")),
                    "reviews": [],
                },
            )
            position = len(app["reviews"])
            app["reviews"].append(_observation_from_row(row, position))

    if len(grouped) != 2:
        raise ValueError(
            f"controlled PostgreSQL sample must contain exactly two Apps; "
            f"found {len(grouped)}"
        )

    apps = tuple(
        AppSample(
            source_app_id=source_app_id,
            app_name=value["app_name"],
            category=value["category"],
            reviews=tuple(value["reviews"]),
        )
        for source_app_id, value in grouped.items()
    )
    return ControlledSample(
        source="google_play",
        storefront="us",
        language_code="en",
        apps=apps,
    )
