# Controlled Google Play Collection and Exploratory Data Analysis

## 1. Collection Results

- Applications configured: 10
- Applications successfully collected: 10
- Reviews collected: 10,000
- Target number of reviews: 10,000
- Duplicate review IDs in the final dataset: 0

## 2. Review Volume by Application

| Application | Category | Reviews Collected |
|---|---|---:|
| ChatGPT | AI and Productivity | 1,000 |
| Google Gemini | AI and Productivity | 1,000 |
| TikTok | Social | 1,000 |
| Instagram | Social | 1,000 |
| Spotify | Music | 1,000 |
| YouTube Music | Music | 1,000 |
| Duolingo | Education | 1,000 |
| Photomath | Education | 1,000 |
| Amazon Shopping | Shopping | 1,000 |
| Temu | Shopping | 1,000 |

## 3. Review Text Length and Signal

- Median review text length: 25 characters
- Reviews containing 20 characters or fewer: 4,541, or 45.4%
- Reviews marked as low-signal: 4,725, or 47.2%
- Review records with identical normalized text within the same application: 1,917, or 19.2%

A review is marked as low-signal when it contains no more than 20 characters, no more than three words, or fewer than five alphabetic characters. These reviews were retained in the dataset and marked with dedicated fields so they can be filtered during later analysis or modeling.

## 4. Timestamp Coverage

| Application | Earliest Review | Latest Review |
|---|---|---|
| ChatGPT | 2026-07-06 | 2026-07-25 |
| Google Gemini | 2026-07-25 | 2026-07-25 |
| TikTok | 2026-07-24 | 2026-07-25 |
| Instagram | 2026-07-25 | 2026-07-25 |
| Spotify | 2026-07-24 | 2026-07-25 |
| YouTube Music | 2026-07-17 | 2026-07-25 |
| Duolingo | 2026-07-06 | 2026-07-25 |
| Photomath | 2025-09-23 | 2026-07-25 |
| Amazon Shopping | 2026-07-16 | 2026-07-25 |
| Temu | 2026-07-24 | 2026-07-25 |

The timestamp coverage of the 1,000 newest reviews varies considerably between applications. Applications receiving reviews frequently may cover only several hours or days, while applications receiving reviews less frequently may cover several months.

## 5. Missing Application Version

- Reviews missing an application version: 1,770, or 17.7%

Application version therefore cannot be treated as a required field for every review. The database schema should allow this field to be null.

## 6. Developer Reply Availability

- Reviews containing a developer reply: 1,004, or 10.0%

Developer reply rates vary considerably between applications, so this field should be stored as optional metadata.

## 7. Duplicate Review IDs

- Duplicate review IDs in the final dataset: 0
- Before writing the combined CSV, the collection program excludes duplicate records based on application ID and review ID.

## 8. Repeated or Low-Signal Text

A total of 332 application and normalized-text combinations occurred more than once. These repeated values mainly include short expressions such as `good`, `nice`, `best`, and `very good`.

Repeated text and low-signal reviews remain in the cleaned dataset but are marked with separate fields.

## 9. Possible Non-English Content

- Reviews initially identified as possibly non-English: 360, or 3.6%
- Reviews containing fewer than 20 alphabetic characters are marked as `unknown_short` because their language cannot be determined reliably.

## 10. Repeated Newest-Review Window Results

| Application | Initial IDs | Repeated IDs | Overlapping IDs | New IDs | Overlap Rate |
|---|---:|---:|---:|---:|---:|
| ChatGPT | 200 | 200 | 200 | 0 | 100.0% |
| Google Gemini | 200 | 200 | 200 | 0 | 100.0% |
| TikTok | 200 | 200 | 199 | 1 | 99.5% |
| Instagram | 200 | 200 | 198 | 2 | 99.0% |
| Spotify | 200 | 200 | 200 | 0 | 100.0% |
| YouTube Music | 200 | 200 | 200 | 0 | 100.0% |
| Duolingo | 200 | 200 | 200 | 0 | 100.0% |
| Photomath | 200 | 200 | 200 | 0 | 100.0% |
| Amazon Shopping | 200 | 200 | 200 | 0 | 100.0% |
| Temu | 200 | 200 | 195 | 5 | 97.5% |

During the repeated collection, the newest-review windows for TikTok, Instagram, and Temu contained 1, 2, and 5 new reviews, respectively. This shows that the newest-review set changes as new reviews are published. Recurring collection should deduplicate records by review ID and retain a lookback window to avoid missing reviews added between runs.

## 11. Limitations

- This collection uses the community-maintained `google-play-scraper` package rather than an official public Google review API.
- Application version is not available for every review.
- A large number of short reviews may not provide sufficient sentiment or product-issue information.
- Recurring collection requires review ID deduplication and a lookback window.
- Language detection is approximate, particularly for short text, online slang, and mixed-language reviews.
