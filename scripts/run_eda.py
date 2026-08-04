from __future__ import annotations

import json
import re
import unicodedata
from pathlib import Path
from typing import Any

import matplotlib

matplotlib.use("Agg")

import matplotlib.dates as mdates
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
from langdetect import DetectorFactory, LangDetectException, detect


ROOT = Path(__file__).resolve().parents[1]
RAW_CSV = ROOT / "data" / "raw" / "google_play_reviews_raw.csv"
MANIFEST_PATH = ROOT / "data" / "raw" / "collection_manifest.json"
PROCESSED_DIR = ROOT / "data" / "processed"
TABLE_DIR = ROOT / "outputs" / "tables"
CHART_DIR = ROOT / "outputs" / "charts"
REPORT_PATH = ROOT / "outputs" / "google_play_eda_report.md"
TABLE_JSON_PATH = TABLE_DIR / "eda_tables.json"

DetectorFactory.seed = 0

APP_COLORS = {
    "AI & Productivity": "#2A6F97",
    "Social": "#D1495B",
    "Music": "#2A9D8F",
    "Education": "#E9C46A",
    "Shopping": "#7A5195",
}
RATING_COLORS = {
    1: "#C44536",
    2: "#E07A5F",
    3: "#F2CC8F",
    4: "#81B29A",
    5: "#3D5A80",
}


def normalize_text(value: Any) -> str:
    text = "" if pd.isna(value) else str(value)
    text = unicodedata.normalize("NFKC", text).lower().strip()
    return re.sub(r"\s+", " ", text)


def detect_language(text: str) -> str:
    letters = re.sub(r"[^A-Za-zÀ-ÖØ-öø-ÿ]", "", text)
    if len(letters) < 20:
        return "unknown_short"
    try:
        return detect(text)
    except LangDetectException:
        return "unknown"


def percentage(numerator: int | float, denominator: int | float) -> float:
    return float(numerator / denominator) if denominator else 0.0


def prepare_data(raw: pd.DataFrame) -> pd.DataFrame:
    data = raw.copy()
    data["review_text"] = data["review_text"].fillna("").astype(str)
    data["normalized_text"] = data["review_text"].map(normalize_text)
    data["review_timestamp_utc"] = pd.to_datetime(
        data["review_timestamp_utc"], utc=True, errors="coerce"
    )
    data["collected_at_utc"] = pd.to_datetime(
        data["collected_at_utc"], utc=True, errors="coerce"
    )
    data["rating"] = pd.to_numeric(data["rating"], errors="coerce").astype("Int64")
    data["thumbs_up_count"] = pd.to_numeric(
        data["thumbs_up_count"], errors="coerce"
    ).fillna(0).astype(int)

    data["text_length_chars"] = data["review_text"].str.len()
    data["text_length_words"] = data["review_text"].str.findall(r"\b\w+\b").str.len()
    data["alphabetic_chars"] = data["review_text"].str.count(r"[A-Za-z]")
    data["is_short_review"] = data["text_length_chars"] <= 20
    data["is_low_signal"] = (
        data["is_short_review"]
        | (data["text_length_words"] <= 3)
        | (data["alphabetic_chars"] < 5)
    )
    data["is_missing_app_version"] = data["app_version"].isna() | (
        data["app_version"].astype(str).str.strip() == ""
    )
    data["has_developer_reply"] = data["developer_reply"].notna() & (
        data["developer_reply"].astype(str).str.strip() != ""
    )
    data["is_duplicate_review_id"] = data.duplicated(
        subset=["app_id", "review_id"], keep=False
    )

    repeat_counts = data.groupby(
        ["app_id", "normalized_text"], dropna=False
    )["review_id"].transform("size")
    data["exact_text_repeat_count"] = repeat_counts
    data["is_repeated_text"] = (
        data["normalized_text"].str.len() > 0
    ) & (repeat_counts > 1)

    data["detected_language"] = data["review_text"].map(detect_language)
    data["is_possible_non_english"] = ~data["detected_language"].isin(
        ["en", "unknown", "unknown_short"]
    )
    return data


def build_app_summary(data: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for (app_name, app_id, category), group in data.groupby(
        ["app_name", "app_id", "category"], sort=False
    ):
        count = len(group)
        rows.append(
            {
                "app_name": app_name,
                "app_id": app_id,
                "category": category,
                "review_count": count,
                "average_rating": group["rating"].mean(),
                "median_text_chars": group["text_length_chars"].median(),
                "short_review_count": int(group["is_short_review"].sum()),
                "short_review_rate": percentage(group["is_short_review"].sum(), count),
                "low_signal_count": int(group["is_low_signal"].sum()),
                "low_signal_rate": percentage(group["is_low_signal"].sum(), count),
                "missing_app_version_count": int(
                    group["is_missing_app_version"].sum()
                ),
                "missing_app_version_rate": percentage(
                    group["is_missing_app_version"].sum(), count
                ),
                "developer_reply_count": int(group["has_developer_reply"].sum()),
                "developer_reply_rate": percentage(
                    group["has_developer_reply"].sum(), count
                ),
                "duplicate_review_id_count": int(
                    group["is_duplicate_review_id"].sum()
                ),
                "repeated_text_record_count": int(group["is_repeated_text"].sum()),
                "repeated_text_record_rate": percentage(
                    group["is_repeated_text"].sum(), count
                ),
                "possible_non_english_count": int(
                    group["is_possible_non_english"].sum()
                ),
                "possible_non_english_rate": percentage(
                    group["is_possible_non_english"].sum(), count
                ),
                "language_unknown_short_count": int(
                    (group["detected_language"] == "unknown_short").sum()
                ),
                "earliest_review_timestamp": group["review_timestamp_utc"].min(),
                "latest_review_timestamp": group["review_timestamp_utc"].max(),
            }
        )
    return pd.DataFrame(rows)


def build_rating_distribution(data: pd.DataFrame) -> pd.DataFrame:
    app_order = list(dict.fromkeys(data["app_name"]))
    grid = (
        data.groupby(["app_name", "rating"], dropna=False)
        .size()
        .rename("review_count")
        .reset_index()
    )
    complete = pd.MultiIndex.from_product(
        [app_order, [1, 2, 3, 4, 5]], names=["app_name", "rating"]
    ).to_frame(index=False)
    grid = complete.merge(grid, on=["app_name", "rating"], how="left").fillna(
        {"review_count": 0}
    )
    grid["review_count"] = grid["review_count"].astype(int)
    totals = grid.groupby("app_name")["review_count"].transform("sum")
    grid["rating_share"] = grid["review_count"] / totals
    return grid


def build_repeated_text(data: pd.DataFrame) -> pd.DataFrame:
    repeated = (
        data.loc[data["normalized_text"].str.len() > 0]
        .groupby(["app_name", "normalized_text"], as_index=False)
        .agg(
            repeat_count=("review_id", "size"),
            example_text=("review_text", "first"),
            average_rating=("rating", "mean"),
        )
    )
    return repeated.loc[repeated["repeat_count"] > 1].sort_values(
        ["repeat_count", "app_name"], ascending=[False, True]
    )


def build_language_distribution(data: pd.DataFrame) -> pd.DataFrame:
    return (
        data.groupby(["app_name", "detected_language"])
        .size()
        .rename("review_count")
        .reset_index()
        .sort_values(["app_name", "review_count"], ascending=[True, False])
    )


def build_window_changes(manifest: dict[str, Any]) -> pd.DataFrame:
    rows = []
    for app in manifest.get("apps", []):
        window = app.get("repeated_window", {})
        rows.append(
            {
                "app_name": app["app_name"],
                "app_id": app["app_id"],
                "initial_id_count": window.get("initial_id_count"),
                "repeated_id_count": window.get("repeated_id_count"),
                "overlapping_ids": window.get("overlapping_ids"),
                "new_ids": window.get("new_ids"),
                "missing_previous_ids": window.get("missing_previous_ids"),
                "overlap_rate": window.get("overlap_rate"),
                "error": window.get("error"),
            }
        )
    return pd.DataFrame(rows)


def save_csv(frame: pd.DataFrame, path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    frame.to_csv(path, index=False)


def frame_records(frame: pd.DataFrame) -> list[dict[str, Any]]:
    return json.loads(frame.to_json(orient="records", date_format="iso"))


def save_workbook_data(
    data: pd.DataFrame,
    app_summary: pd.DataFrame,
    rating_distribution: pd.DataFrame,
    repeated_text: pd.DataFrame,
    language_distribution: pd.DataFrame,
    window_changes: pd.DataFrame,
) -> None:
    sample_columns = [
        "app_name",
        "category",
        "review_id",
        "rating",
        "review_timestamp_utc",
        "review_text",
        "text_length_chars",
        "app_version",
        "has_developer_reply",
        "detected_language",
        "is_low_signal",
    ]
    payload = {
        "app_summary": frame_records(app_summary),
        "rating_distribution": frame_records(rating_distribution),
        "window_changes": frame_records(window_changes),
        "repeated_text": frame_records(repeated_text.head(100)),
        "language_distribution": frame_records(language_distribution),
        "review_sample": frame_records(data[sample_columns].head(500)),
    }
    TABLE_JSON_PATH.parent.mkdir(parents=True, exist_ok=True)
    TABLE_JSON_PATH.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )


def apply_chart_style(ax: plt.Axes) -> None:
    ax.spines[["top", "right"]].set_visible(False)
    ax.grid(axis="y", color="#D9E1E5", linewidth=0.7, alpha=0.8)
    ax.set_axisbelow(True)


def save_charts(
    data: pd.DataFrame,
    app_summary: pd.DataFrame,
    rating_distribution: pd.DataFrame,
    window_changes: pd.DataFrame,
) -> None:
    CHART_DIR.mkdir(parents=True, exist_ok=True)
    app_order = app_summary["app_name"].tolist()
    colors_by_app = [APP_COLORS.get(category, "#5B6770") for category in app_summary["category"]]

    fig, ax = plt.subplots(figsize=(10, 5.5))
    ax.bar(app_order, app_summary["review_count"], color=colors_by_app)
    ax.set_title("Review Volume by App")
    ax.set_ylabel("Reviews collected")
    ax.tick_params(axis="x", rotation=35)
    apply_chart_style(ax)
    fig.tight_layout()
    fig.savefig(CHART_DIR / "review_volume_by_app.png", dpi=180)
    plt.close(fig)

    pivot = rating_distribution.pivot(
        index="app_name", columns="rating", values="rating_share"
    ).reindex(app_order)
    fig, ax = plt.subplots(figsize=(10, 5.8))
    left = np.zeros(len(pivot))
    for rating in [1, 2, 3, 4, 5]:
        values = pivot[rating].fillna(0).to_numpy()
        ax.barh(
            pivot.index,
            values,
            left=left,
            label=f"{rating} star",
            color=RATING_COLORS[rating],
        )
        left += values
    ax.set_title("Rating Distribution by App")
    ax.set_xlabel("Share of reviews")
    ax.xaxis.set_major_formatter(lambda value, _: f"{value:.0%}")
    ax.legend(ncol=5, loc="lower center", bbox_to_anchor=(0.5, -0.24), frameon=False)
    ax.spines[["top", "right", "left"]].set_visible(False)
    ax.grid(axis="x", color="#D9E1E5", linewidth=0.7)
    fig.tight_layout()
    fig.savefig(CHART_DIR / "rating_distribution.png", dpi=180)
    plt.close(fig)

    fig, ax = plt.subplots(figsize=(10, 5.5))
    bars = ax.bar(app_order, app_summary["median_text_chars"], color=colors_by_app)
    ax.set_title("Median Review Text Length")
    ax.set_ylabel("Characters")
    ax.tick_params(axis="x", rotation=35)
    ax.bar_label(bars, fmt="%.0f", padding=3, fontsize=8)
    apply_chart_style(ax)
    fig.tight_layout()
    fig.savefig(CHART_DIR / "median_text_length.png", dpi=180)
    plt.close(fig)

    quality = app_summary.set_index("app_name").loc[app_order]
    metrics = {
        "Short review": quality["short_review_rate"],
        "Missing version": quality["missing_app_version_rate"],
        "Developer reply": quality["developer_reply_rate"],
        "Possible non-English": quality["possible_non_english_rate"],
    }
    x = np.arange(len(app_order))
    width = 0.19
    fig, ax = plt.subplots(figsize=(11, 5.8))
    palette = ["#D1495B", "#F4A261", "#2A9D8F", "#7A5195"]
    for index, (label, values) in enumerate(metrics.items()):
        ax.bar(x + (index - 1.5) * width, values, width, label=label, color=palette[index])
    ax.set_title("Selected Data Quality Rates by App")
    ax.set_ylabel("Share of reviews")
    ax.set_xticks(x, app_order, rotation=35, ha="right")
    ax.yaxis.set_major_formatter(lambda value, _: f"{value:.0%}")
    ax.legend(ncol=2, frameon=False)
    apply_chart_style(ax)
    fig.tight_layout()
    fig.savefig(CHART_DIR / "data_quality_rates.png", dpi=180)
    plt.close(fig)

    fig, ax = plt.subplots(figsize=(10, 5.5))
    for index, row in app_summary.reset_index(drop=True).iterrows():
        start = pd.Timestamp(row["earliest_review_timestamp"]).to_pydatetime()
        end = pd.Timestamp(row["latest_review_timestamp"]).to_pydatetime()
        ax.plot([start, end], [index, index], color=colors_by_app[index], linewidth=5, solid_capstyle="round")
        ax.scatter([start, end], [index, index], color=colors_by_app[index], s=24)
    ax.set_yticks(range(len(app_order)), app_order)
    ax.set_title("Timestamp Coverage by App")
    ax.xaxis.set_major_formatter(mdates.DateFormatter("%Y-%m-%d"))
    ax.tick_params(axis="x", rotation=30)
    ax.spines[["top", "right", "left"]].set_visible(False)
    ax.grid(axis="x", color="#D9E1E5", linewidth=0.7)
    fig.tight_layout()
    fig.savefig(CHART_DIR / "timestamp_coverage.png", dpi=180)
    plt.close(fig)

    if not window_changes.empty:
        ordered_window = window_changes.set_index("app_name").reindex(app_order)
        fig, ax = plt.subplots(figsize=(10, 5.5))
        bars = ax.bar(
            app_order,
            ordered_window["overlap_rate"].fillna(0),
            color=colors_by_app,
        )
        ax.set_title("Newest-Review Window ID Overlap")
        ax.set_ylabel("Overlap with initial window")
        ax.set_ylim(0, 1.05)
        ax.yaxis.set_major_formatter(lambda value, _: f"{value:.0%}")
        ax.tick_params(axis="x", rotation=35)
        ax.bar_label(
            bars,
            labels=[
                f"{value:.1%}"
                for value in ordered_window["overlap_rate"].fillna(0)
            ],
            padding=3,
            fontsize=8,
        )
        apply_chart_style(ax)
        fig.tight_layout()
        fig.savefig(CHART_DIR / "newest_window_overlap.png", dpi=180)
        plt.close(fig)


def markdown_table(frame: pd.DataFrame, columns: list[str]) -> str:
    display = frame[columns].copy()
    headers = "| " + " | ".join(columns) + " |"
    separator = "|" + "|".join(["---"] * len(columns)) + "|"
    rows = []
    for _, row in display.iterrows():
        values = []
        for column in columns:
            value = row[column]
            if isinstance(value, float):
                if column.endswith("_rate"):
                    values.append(f"{value:.1%}")
                else:
                    values.append(f"{value:.2f}")
            elif pd.isna(value):
                values.append("")
            else:
                values.append(str(value).replace("|", "\\|"))
        rows.append("| " + " | ".join(values) + " |")
    return "\n".join([headers, separator, *rows])


def write_report(
    data: pd.DataFrame,
    app_summary: pd.DataFrame,
    rating_distribution: pd.DataFrame,
    repeated_text: pd.DataFrame,
    window_changes: pd.DataFrame,
    manifest: dict[str, Any],
) -> None:
    total = len(data)
    duplicate_ids = int(data["is_duplicate_review_id"].sum())
    short_count = int(data["is_short_review"].sum())
    low_signal_count = int(data["is_low_signal"].sum())
    missing_version_count = int(data["is_missing_app_version"].sum())
    reply_count = int(data["has_developer_reply"].sum())
    repeated_records = int(data["is_repeated_text"].sum())
    non_english_count = int(data["is_possible_non_english"].sum())

    summary_table = app_summary.copy()
    for column in [
        "short_review_rate",
        "missing_app_version_rate",
        "developer_reply_rate",
        "possible_non_english_rate",
    ]:
        summary_table[column] = summary_table[column].map(lambda value: f"{value:.1%}")

    report = f"""# Controlled Google Play Collection and EDA

## Collection Result

- Apps configured: {manifest['summary']['apps_configured']}
- Apps successfully collected: {manifest['summary']['apps_successful']}
- Reviews collected: {total:,}
- Target reviews: {manifest['summary']['target_total_records']:,}
- Duplicate review IDs in the final dataset: {duplicate_ids:,}

## Review Volume by App

{markdown_table(summary_table, ['app_name', 'category', 'review_count'])}

## Rating Distribution

The complete rating count and share table is available in `outputs/tables/rating_distribution.csv`. The overall average rating was {data['rating'].mean():.2f}.

## Review Text Length and Signal

- Median review length: {data['text_length_chars'].median():.0f} characters
- Reviews with 20 characters or fewer: {short_count:,} ({percentage(short_count, total):.1%})
- Reviews marked as low-signal: {low_signal_count:,} ({percentage(low_signal_count, total):.1%})
- Records whose normalized text is repeated within the same app: {repeated_records:,} ({percentage(repeated_records, total):.1%})

## Timestamp Coverage

{markdown_table(app_summary.assign(
    earliest_review_timestamp=app_summary['earliest_review_timestamp'].dt.strftime('%Y-%m-%d'),
    latest_review_timestamp=app_summary['latest_review_timestamp'].dt.strftime('%Y-%m-%d'),
), ['app_name', 'earliest_review_timestamp', 'latest_review_timestamp'])}

## Missing App Version

- Reviews missing app version: {missing_version_count:,} ({percentage(missing_version_count, total):.1%})

## Developer Reply Availability

- Reviews with a developer reply: {reply_count:,} ({percentage(reply_count, total):.1%})

## Duplicate Review IDs

- Duplicate review ID records in the final dataset: {duplicate_ids:,}
- Duplicate IDs detected during collection were excluded before the combined CSV was written.

## Repeated or Low-Signal Text

The repeated-text table contains {len(repeated_text):,} app/text combinations that appeared more than once. Short and low-signal reviews are retained in the clean dataset but explicitly flagged.

## Possible Non-English Content

- Reviews detected as possibly non-English: {non_english_count:,} ({percentage(non_english_count, total):.1%})
- Language detection is marked `unknown_short` when there are fewer than 20 alphabetic characters because very short reviews cannot be classified reliably.

## Newest-Review Window Changes

{markdown_table(window_changes, ['app_name', 'initial_id_count', 'repeated_id_count', 'overlapping_ids', 'new_ids', 'overlap_rate'])}

## Limitations

- The collection uses the community-maintained `google-play-scraper` package rather than an official public Google Play review API.
- App version is not present for every review.
- High-volume short reviews may carry weak sentiment or product-detail signals.
- Review ID deduplication and a lookback window are needed for recurring ingestion.
- Language detection is approximate, especially for short text, names, slang, and mixed-language reviews.
- This controlled run does not prove long-term rate-limit behavior or permanent interface stability.
"""
    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.write_text(report, encoding="utf-8")


def main() -> None:
    if not RAW_CSV.exists() or not MANIFEST_PATH.exists():
        raise FileNotFoundError(
            "Run collect_google_play_reviews.py before running the EDA."
        )

    raw = pd.read_csv(RAW_CSV)
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    data = prepare_data(raw)
    app_summary = build_app_summary(data)
    rating_distribution = build_rating_distribution(data)
    repeated_text = build_repeated_text(data)
    language_distribution = build_language_distribution(data)
    window_changes = build_window_changes(manifest)

    PROCESSED_DIR.mkdir(parents=True, exist_ok=True)
    save_csv(data, PROCESSED_DIR / "google_play_reviews_clean.csv")
    save_csv(app_summary, TABLE_DIR / "app_summary.csv")
    save_csv(rating_distribution, TABLE_DIR / "rating_distribution.csv")
    save_csv(repeated_text.head(200), TABLE_DIR / "top_repeated_text.csv")
    save_csv(language_distribution, TABLE_DIR / "language_distribution.csv")
    save_csv(window_changes, TABLE_DIR / "newest_window_changes.csv")
    save_workbook_data(
        data,
        app_summary,
        rating_distribution,
        repeated_text,
        language_distribution,
        window_changes,
    )

    save_charts(data, app_summary, rating_distribution, window_changes)
    write_report(
        data,
        app_summary,
        rating_distribution,
        repeated_text,
        window_changes,
        manifest,
    )

    print("Google Play EDA completed")
    print(f"Reviews analyzed: {len(data):,}")
    print(f"Clean CSV: {PROCESSED_DIR / 'google_play_reviews_clean.csv'}")
    print(f"Tables: {TABLE_DIR}")
    print(f"Charts: {CHART_DIR}")
    print(f"Report: {REPORT_PATH}")


if __name__ == "__main__":
    main()
