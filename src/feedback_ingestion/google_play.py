from __future__ import annotations

import argparse
import csv
import json
import time
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Callable, TypeVar

from google_play_scraper import Sort, app as fetch_app_details, reviews

from .collection_metrics import BatchMetrics, process_review_batch
from .config import (
    APP_DELAY_SECONDS,
    APPS,
    BATCH_SIZE,
    COUNTRY,
    LANGUAGE,
    MAX_RETRIES,
    REQUEST_DELAY_SECONDS,
    REVIEWS_PER_APP,
    WINDOW_SIZE,
)


T = TypeVar("T")

ROOT = Path(__file__).resolve().parents[2]
RAW_DIR = ROOT / "data" / "raw"
BY_APP_DIR = RAW_DIR / "by_app"

RAW_FIELDS = [
    "source",
    "collection_run_id",
    "collected_at_utc",
    "app_name",
    "app_id",
    "category",
    "review_id",
    "reviewer_name",
    "review_text",
    "rating",
    "thumbs_up_count",
    "review_created_version",
    "app_version",
    "review_timestamp_utc",
    "developer_reply",
    "developer_replied_at_utc",
    "raw_payload_json",
]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Controlled Google Play review collection."
    )
    parser.add_argument("--reviews-per-app", type=int, default=REVIEWS_PER_APP)
    parser.add_argument("--batch-size", type=int, default=BATCH_SIZE)
    parser.add_argument("--request-delay", type=float, default=REQUEST_DELAY_SECONDS)
    parser.add_argument("--app-delay", type=float, default=APP_DELAY_SECONDS)
    parser.add_argument("--max-retries", type=int, default=MAX_RETRIES)
    return parser.parse_args()


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def to_utc_iso(value: Any) -> str | None:
    if not isinstance(value, datetime):
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc).isoformat()


def json_default(value: Any) -> Any:
    if isinstance(value, (date, datetime)):
        return value.isoformat()
    return str(value)


def call_with_retry(
    operation: Callable[[], T], label: str, max_retries: int
) -> tuple[T, int]:
    errors: list[str] = []
    for attempt in range(1, max_retries + 1):
        try:
            return operation(), attempt
        except Exception as exc:
            errors.append(f"attempt {attempt}: {type(exc).__name__}: {exc}")
            if attempt == max_retries:
                raise RuntimeError(f"{label} failed; " + " | ".join(errors)) from exc
            time.sleep(2 ** (attempt - 1))
    raise AssertionError("retry loop exited unexpectedly")


def normalize_review(
    review: dict[str, Any], app_config: dict[str, str], run_id: str
) -> dict[str, Any]:
    review_version = review.get("reviewCreatedVersion")
    return {
        "source": "google_play",
        "collection_run_id": run_id,
        "collected_at_utc": utc_now().isoformat(),
        "app_name": app_config["app_name"],
        "app_id": app_config["app_id"],
        "category": app_config["category"],
        "review_id": review.get("reviewId"),
        "reviewer_name": review.get("userName"),
        "review_text": review.get("content"),
        "rating": review.get("score"),
        "thumbs_up_count": review.get("thumbsUpCount"),
        "review_created_version": review_version,
        "app_version": review.get("appVersion") or review_version,
        "review_timestamp_utc": to_utc_iso(review.get("at")),
        "developer_reply": review.get("replyContent"),
        "developer_replied_at_utc": to_utc_iso(review.get("repliedAt")),
        "raw_payload_json": json.dumps(
            review,
            ensure_ascii=False,
            sort_keys=True,
            default=json_default,
        ),
    }


def write_records(path: Path, records: list[dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=RAW_FIELDS)
        writer.writeheader()
        writer.writerows(records)


def fetch_first_window(
    app_id: str, batch_size: int, max_retries: int
) -> tuple[list[dict[str, Any]], int]:
    return call_with_retry(
        lambda: reviews(
            app_id,
            lang=LANGUAGE,
            country=COUNTRY,
            sort=Sort.NEWEST,
            count=min(batch_size, WINDOW_SIZE),
        )[0],
        f"newest-window request for {app_id}",
        max_retries,
    )


def collect_app(
    app_config: dict[str, str],
    run_id: str,
    target: int,
    batch_size: int,
    request_delay: float,
    max_retries: int,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    app_name = app_config["app_name"]
    app_id = app_config["app_id"]
    print(f"\n{app_name} ({app_id})")

    details, detail_attempts = call_with_retry(
        lambda: fetch_app_details(app_id, lang=LANGUAGE, country=COUNTRY),
        f"app details for {app_name}",
        max_retries,
    )

    records: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    collection_metrics = BatchMetrics()
    continuation_token = None
    batches: list[dict[str, Any]] = []
    initial_window_ids: list[str] = []
    max_batches = max(10, (target // max(batch_size, 1)) + 10)

    for batch_number in range(1, max_batches + 1):
        if continuation_token is None:
            operation = lambda: reviews(
                app_id,
                lang=LANGUAGE,
                country=COUNTRY,
                sort=Sort.NEWEST,
                count=batch_size,
            )
        else:
            token = continuation_token
            operation = lambda token=token: reviews(
                app_id, continuation_token=token
            )

        (batch_reviews, continuation_token), attempts = call_with_retry(
            operation,
            f"batch {batch_number} for {app_name}",
            max_retries,
        )

        if batch_number == 1:
            initial_window_ids = [
                review.get("reviewId")
                for review in batch_reviews[:WINDOW_SIZE]
                if review.get("reviewId")
            ]

        retained, batch_metrics = process_review_batch(
            batch_reviews,
            seen_ids,
            remaining_capacity=max(target - len(records), 0),
            normalize=lambda review: normalize_review(review, app_config, run_id),
        )
        records.extend(retained)
        collection_metrics += batch_metrics

        batches.append(
            {
                "batch_number": batch_number,
                **batch_metrics.as_dict(),
                "request_attempts": attempts,
                "continuation_token_returned": continuation_token is not None,
            }
        )
        print(
            f"  batch {batch_number}: fetched={batch_metrics.rows_fetched}, "
            f"retained={batch_metrics.unique_reviews_retained}, "
            f"duplicates={batch_metrics.duplicate_ids_encountered}, "
            f"missing_id={batch_metrics.missing_identifiers_excluded}, "
            f"failed={batch_metrics.failed_records}, total={len(records)}, "
            f"attempts={attempts}"
        )

        if len(records) >= target or not batch_reviews or continuation_token is None:
            break
        time.sleep(request_delay)

    listing = {
        "title": details.get("title"),
        "score": details.get("score"),
        "ratings": details.get("ratings"),
        "reviews": details.get("reviews"),
        "installs": details.get("installs"),
        "version": details.get("version"),
        "genre": details.get("genre"),
    }
    app_manifest = {
        "app_name": app_name,
        "app_id": app_id,
        "category": app_config["category"],
        "status": "completed",
        "target_reviews": target,
        **collection_metrics.as_dict(),
        "request_failure_count": 0,
        "detail_request_attempts": detail_attempts,
        "store_listing": listing,
        "batches": batches,
        "initial_window_ids": initial_window_ids,
    }
    return records, app_manifest


def main() -> None:
    args = parse_args()
    if not 1 <= args.batch_size <= 200:
        raise ValueError("--batch-size must be between 1 and 200")
    if args.reviews_per_app < 1:
        raise ValueError("--reviews-per-app must be positive")

    RAW_DIR.mkdir(parents=True, exist_ok=True)
    BY_APP_DIR.mkdir(parents=True, exist_ok=True)
    run_id = utc_now().strftime("google_play_%Y%m%dT%H%M%SZ")
    started_at = utc_now()

    print("Controlled Google Play review collection")
    print(
        f"apps={len(APPS)}, target_per_app={args.reviews_per_app}, "
        f"batch_size={args.batch_size}, country={COUNTRY}, language={LANGUAGE}"
    )

    all_records: list[dict[str, Any]] = []
    app_manifests: list[dict[str, Any]] = []
    errors: list[dict[str, str]] = []

    for index, app_config in enumerate(APPS):
        try:
            records, app_manifest = collect_app(
                app_config,
                run_id,
                args.reviews_per_app,
                args.batch_size,
                args.request_delay,
                args.max_retries,
            )
            all_records.extend(records)
            app_manifests.append(app_manifest)
            safe_name = app_config["app_id"].replace(".", "_")
            write_records(BY_APP_DIR / f"{safe_name}.csv", records)
        except Exception as exc:
            error = f"{type(exc).__name__}: {exc}"
            failed_app = {
                "app_name": app_config["app_name"],
                "app_id": app_config["app_id"],
                "category": app_config["category"],
                "status": "failed",
                "target_reviews": args.reviews_per_app,
                **BatchMetrics().as_dict(),
                "request_failure_count": 1,
                "batches": [],
                "error": error,
            }
            app_manifests.append(failed_app)
            errors.append(
                {
                    "app_name": app_config["app_name"],
                    "app_id": app_config["app_id"],
                    "error": error,
                }
            )
            print(f"  ERROR: {error}")

        if index < len(APPS) - 1:
            time.sleep(args.app_delay)

    print("\nRepeating newest-review windows after the controlled collection...")
    manifest_by_app = {item["app_id"]: item for item in app_manifests}
    for app_config in APPS:
        app_id = app_config["app_id"]
        if (
            app_id not in manifest_by_app
            or manifest_by_app[app_id]["status"] != "completed"
        ):
            continue
        try:
            repeated_reviews, attempts = fetch_first_window(
                app_id, args.batch_size, args.max_retries
            )
            initial_ids = set(manifest_by_app[app_id]["initial_window_ids"])
            repeated_ids = {
                review.get("reviewId")
                for review in repeated_reviews[:WINDOW_SIZE]
                if review.get("reviewId")
            }
            manifest_by_app[app_id]["repeated_window"] = {
                "window_size_requested": min(args.batch_size, WINDOW_SIZE),
                "initial_id_count": len(initial_ids),
                "repeated_id_count": len(repeated_ids),
                "overlapping_ids": len(initial_ids & repeated_ids),
                "new_ids": len(repeated_ids - initial_ids),
                "missing_previous_ids": len(initial_ids - repeated_ids),
                "overlap_rate": (
                    len(initial_ids & repeated_ids) / len(initial_ids)
                    if initial_ids
                    else None
                ),
                "request_attempts": attempts,
            }
            print(
                f"  {app_config['app_name']}: overlap="
                f"{len(initial_ids & repeated_ids)}/{len(initial_ids)}, "
                f"new={len(repeated_ids - initial_ids)}"
            )
        except Exception as exc:
            manifest_by_app[app_id]["repeated_window"] = {
                "error": f"{type(exc).__name__}: {exc}"
            }
        time.sleep(args.request_delay)

    combined_csv = RAW_DIR / "google_play_reviews_raw.csv"
    write_records(combined_csv, all_records)

    manifest = {
        "run_id": run_id,
        "started_at_utc": started_at.isoformat(),
        "completed_at_utc": utc_now().isoformat(),
        "configuration": {
            "country": COUNTRY,
            "language": LANGUAGE,
            "apps": len(APPS),
            "reviews_per_app": args.reviews_per_app,
            "batch_size": args.batch_size,
            "request_delay_seconds": args.request_delay,
            "app_delay_seconds": args.app_delay,
            "max_retries": args.max_retries,
            "window_size": min(args.batch_size, WINDOW_SIZE),
        },
        "summary": {
            "apps_configured": len(APPS),
            "apps_successful": sum(
                item["status"] == "completed" for item in app_manifests
            ),
            "rows_fetched": sum(
                item["rows_fetched"] for item in app_manifests
            ),
            "duplicate_ids_encountered": sum(
                item["duplicate_ids_encountered"] for item in app_manifests
            ),
            "missing_identifiers_excluded": sum(
                item["missing_identifiers_excluded"] for item in app_manifests
            ),
            "unique_reviews_retained": len(all_records),
            "failed_records": sum(
                item["failed_records"] for item in app_manifests
            ),
            "rows_skipped_after_target": sum(
                item["rows_skipped_after_target"] for item in app_manifests
            ),
            "target_total_records": len(APPS) * args.reviews_per_app,
            "errors": errors,
        },
        "apps": app_manifests,
    }
    manifest_path = RAW_DIR / "collection_manifest.json"
    manifest_path.write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False, default=json_default),
        encoding="utf-8",
    )

    print("\n" + "=" * 72)
    apps_successful = sum(
        item["status"] == "completed" for item in app_manifests
    )
    print(f"Apps successful: {apps_successful}/{len(APPS)}")
    print(f"Unique reviews retained: {len(all_records):,}")
    print(f"Raw CSV: {combined_csv}")
    print(f"Manifest: {manifest_path}")


if __name__ == "__main__":
    main()
