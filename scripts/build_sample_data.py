from __future__ import annotations

import argparse
import csv
import hashlib
from collections import defaultdict
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
DEFAULT_INPUT = ROOT / "data" / "processed" / "google_play_reviews_clean.csv"
DEFAULT_OUTPUT = ROOT / "data" / "sample" / "google_play_reviews_sample.csv"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Build a deterministic, reviewer-anonymized sample dataset."
    )
    parser.add_argument("--input", type=Path, default=DEFAULT_INPUT)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--per-app", type=int, default=5)
    return parser.parse_args()


def anonymize_reviewer(value: str) -> str:
    if not value:
        return ""
    digest = hashlib.sha256(value.encode("utf-8")).hexdigest()[:10]
    return f"reviewer_{digest}"


def main() -> None:
    args = parse_args()
    if args.per_app < 1:
        raise ValueError("--per-app must be positive")

    selected: list[dict[str, str]] = []
    counts: defaultdict[str, int] = defaultdict(int)

    with args.input.open("r", encoding="utf-8", newline="") as source:
        reader = csv.DictReader(source)
        if reader.fieldnames is None:
            raise ValueError("input CSV has no header")
        fieldnames = reader.fieldnames

        for row in reader:
            app_id = row["app_id"]
            if counts[app_id] >= args.per_app:
                continue
            row["reviewer_name"] = anonymize_reviewer(row.get("reviewer_name", ""))
            selected.append(row)
            counts[app_id] += 1

    args.output.parent.mkdir(parents=True, exist_ok=True)
    with args.output.open("w", encoding="utf-8", newline="") as target:
        writer = csv.DictWriter(target, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(selected)

    print(f"Wrote {len(selected)} anonymized rows to {args.output}")


if __name__ == "__main__":
    main()
