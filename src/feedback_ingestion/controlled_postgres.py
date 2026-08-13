from __future__ import annotations

import argparse
import json
import os
from datetime import datetime, timezone
from pathlib import Path

from .controlled_sample import load_controlled_sample
from .postgres_ingestion import PostgresIngestionService, initialize_schema


ROOT = Path(__file__).resolve().parents[2]
DEFAULT_SAMPLE = ROOT / "data" / "sample" / "postgres_controlled_sample.csv"
DEFAULT_SCHEMA = ROOT / "schema" / "schema.sql"


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Load the fixed two-App sample into PostgreSQL."
    )
    parser.add_argument(
        "--database-url",
        default=os.getenv("DATABASE_URL"),
        help="PostgreSQL DSN; defaults to DATABASE_URL.",
    )
    parser.add_argument("--sample", type=Path, default=DEFAULT_SAMPLE)
    parser.add_argument("--schema", type=Path, default=DEFAULT_SCHEMA)
    parser.add_argument("--initialize-schema", action="store_true")
    parser.add_argument(
        "--run-key",
        default=datetime.now(timezone.utc).strftime("controlled_%Y%m%dT%H%M%SZ"),
    )
    parser.add_argument("--indicator-version", default="quality_v1")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    if not args.database_url:
        raise SystemExit("--database-url or DATABASE_URL is required")
    if args.initialize_schema:
        initialize_schema(args.database_url, args.schema)

    sample = load_controlled_sample(args.sample)
    result = PostgresIngestionService(args.database_url).ingest(
        sample,
        run_key=args.run_key,
        indicator_version=args.indicator_version,
    )
    print(json.dumps(result.as_dict(), indent=2))


if __name__ == "__main__":
    main()
