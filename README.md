# Data Ingestion System

Backend and data infrastructure for collecting public user feedback for
sentiment analytics. Google Play is the initial source selected after comparing
Amazon, Steam, Google Play, and the Apple App Store for accessibility, metadata,
volume, and recurring-ingestion feasibility.

The current milestone includes the controlled Google Play collection, EDA,
database schema design, and a controlled PostgreSQL integration using a fixed
two-App sample.

## Controlled Collection

The feasibility run collected 10,000 recent reviews from ten Apps in five
categories:

- AI and productivity: ChatGPT, Google Gemini
- Social: TikTok, Instagram
- Music: Spotify, YouTube Music
- Education: Duolingo, Photomath
- Shopping: Amazon Shopping, Temu

All 50 collection batches succeeded on the first attempt. The run fetched
10,000 rows, encountered no duplicate or missing review IDs, retained 10,000
unique reviews, and recorded no failed rows. The collector now reports these
outcomes separately for every App and batch.

See [collection accounting](docs/eda/collection_accounting.md) and the complete
[EDA report](docs/eda/google_play_eda_report.md).

## Schema Design

The PostgreSQL design separates immutable source observations from canonical
reviews:

- `apps` identifies external Apps.
- `ingestion_runs` records each pipeline execution.
- `ingestion_run_apps` records per-App status and accounting.
- `raw_reviews` preserves every original source payload.
- `processed_reviews` stores normalized, idempotent reviews.
- `review_quality_indicators` stores quality flags without deleting source data.

Canonical reviews are unique on `(app_id, source_review_id)`. App version and
developer reply fields are nullable based on the EDA.

Review:

- [ER diagram](docs/er_diagram.md)
- [Schema design](docs/schema_design.md)
- [SQL table definitions](schema/schema.sql)
- [Data dictionary](docs/data_dictionary.md)
- [Controlled PostgreSQL integration](docs/postgres_integration.md)

## Repository Layout

```text
src/feedback_ingestion/   Google Play collector and accounting logic
scripts/                  Collection, EDA, and sample-data commands
notebooks/                Reproducible EDA notebook
data/sample/              Small reviewer-anonymized sample
schema/                   PostgreSQL DDL
docs/                     EDA and schema documentation
dashboard/                EDA workbook, PDF, and charts
tests/                    Unit and repository-contract tests
test_results/             Controlled-run and local test summaries
```

The repository includes a deterministic 50-row sample with reviewer names
replaced by hashes.

## Setup

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -e .
```

## Collection

The default command targets 1,000 reviews per configured App in batches of 200:

```bash
collect-google-play
```

Equivalent script command:

```bash
python scripts/collect_google_play_reviews.py
```

The collector uses bounded retries, pauses between requests, continuation-based
batching, raw payload preservation, ID-based deduplication, and a repeated
newest-window check.

## EDA

Generate the full processed dataset, tables, charts, and Markdown report after a
collection:

```bash
python scripts/run_eda.py
```

Open [the EDA notebook](notebooks/google_play_eda.ipynb) for interactive
analysis. It uses `data/processed/google_play_reviews_clean.csv` when present
and falls back to the repository sample.

Rebuild the sample from a local processed dataset:

```bash
python scripts/build_sample_data.py
```

## Verification

The repository-contract tests do not require a live source or database:

```bash
PYTHONPATH=src python -m unittest discover -s tests -v
```

It verifies collection-accounting behavior, sample-data privacy and uniqueness,
notebook structure, required schema tables, foreign keys, raw payload storage,
review-level uniqueness, per-App counters, and nullable source fields.

## Controlled PostgreSQL Integration

The integration loads six fixed, anonymized reviews from ChatGPT and Spotify.
It validates clean schema creation, first load, exact replay, canonical field
refresh, versioned quality indicators, raw-history retention, count
reconciliation, foreign-key integrity, and per-App transaction isolation.

Run it only against a dedicated test database whose name starts with
`feedback_ingestion_test`:

```bash
createdb feedback_ingestion_test_controlled
export TEST_DATABASE_URL="postgresql://localhost/feedback_ingestion_test_controlled"
PYTHONPATH=src python -m unittest tests.test_postgres_integration -v
```

See the [commands and test results](docs/postgres_integration.md) for the full
controlled workflow.

## Current Boundary

The PostgreSQL path is connected only to the committed fixed sample. The live
Google Play collector remains separate until this controlled integration is
reviewed.
