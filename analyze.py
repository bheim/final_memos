#!/usr/bin/env python3
"""
analyze.py — Analysis pipeline: marker words, AI propensity, career stage, regression table.

Run after collect_papers.py has populated the database.
"""

import json
import re
import sqlite3
import sys
import time

import pandas as pd
import requests

from config import (
    MARKER_WORDS,
    TIME_WINDOWS,
    OPENALEX_BASE,
    OPENALEX_PARAMS,
    DB_PATH,
    init_db,
)

SESSION = requests.Session()
SESSION.headers.update({"User-Agent": "AIResearchAnalysis/1.0"})
POLITE_DELAY = 0.12


def api_get(endpoint: str, params: dict | None = None, retries: int = 3) -> dict:
    """Make a GET request to OpenAlex with retry."""
    url = f"{OPENALEX_BASE}/{endpoint}" if not endpoint.startswith("http") else endpoint
    all_params = {**OPENALEX_PARAMS, **(params or {})}
    for attempt in range(retries):
        try:
            time.sleep(POLITE_DELAY)
            resp = SESSION.get(url, params=all_params, timeout=30)
            if resp.status_code == 429:
                time.sleep(2 ** attempt)
                continue
            resp.raise_for_status()
            return resp.json()
        except Exception as e:
            if attempt == retries - 1:
                return {}
            time.sleep(2 ** attempt)
    return {}


# ── Step 4: Marker-Word Analysis ─────────────────────────────────────────

def tokenize(text: str) -> list[str]:
    """Lowercase tokenization matching Kobak methodology."""
    return re.findall(r"[a-z]+", text.lower())


def compute_marker_words(conn: sqlite3.Connection):
    """Compute marker-word frequencies for all papers."""
    # Check how many papers already have marker word data
    done = conn.execute("SELECT COUNT(DISTINCT paper_id) FROM marker_word_counts").fetchone()[0]
    total = conn.execute("SELECT COUNT(*) FROM papers WHERE abstract IS NOT NULL AND abstract != ''").fetchone()[0]

    if done >= total:
        print(f"  Marker words already computed for all {total} papers.")
        return

    print(f"  Computing marker words for {total - done} papers...")

    papers = conn.execute(
        """SELECT p.paper_id, p.abstract FROM papers p
        WHERE p.abstract IS NOT NULL AND p.abstract != ''
        AND p.paper_id NOT IN (SELECT DISTINCT paper_id FROM marker_word_counts)"""
    ).fetchall()

    marker_set = set(MARKER_WORDS)
    batch = []
    for i, (paper_id, abstract) in enumerate(papers):
        tokens = tokenize(abstract)
        total_words = len(tokens)
        if total_words == 0:
            continue

        for word in MARKER_WORDS:
            count = tokens.count(word)
            fpm = (count / total_words) * 1_000_000 if total_words > 0 else 0
            batch.append((paper_id, word, count, total_words, fpm))

        if len(batch) >= 3000:  # ~100 papers × 30 words
            conn.executemany(
                "INSERT OR IGNORE INTO marker_word_counts (paper_id, word, count, total_words, freq_per_million) VALUES (?, ?, ?, ?, ?)",
                batch,
            )
            conn.commit()
            batch = []

        if (i + 1) % 500 == 0:
            print(f"    Processed {i + 1}/{len(papers)} papers")

    if batch:
        conn.executemany(
            "INSERT OR IGNORE INTO marker_word_counts (paper_id, word, count, total_words, freq_per_million) VALUES (?, ?, ?, ?, ?)",
            batch,
        )
        conn.commit()

    print(f"  ✓ Marker word counts computed for {len(papers)} papers")


def compute_field_ai_propensity(conn: sqlite3.Connection):
    """Aggregate marker-word frequencies to field-level AI propensity scores."""
    print("  Computing field-level AI propensity...")

    fields = conn.execute("SELECT field_id, short_name FROM fields").fetchall()
    windows = list(TIME_WINDOWS.keys())

    for fid, fname in fields:
        for window in windows:
            # Get aggregate frequency per million for each marker word in this cell
            rows = conn.execute(
                """SELECT m.word, SUM(m.count) as total_count, SUM(m.total_words) as total_words
                FROM marker_word_counts m
                JOIN papers p ON m.paper_id = p.paper_id
                WHERE p.field_id = ? AND p.time_window = ?
                GROUP BY m.word""",
                (fid, window),
            ).fetchall()

            word_freqs = {}
            for word, total_count, total_words in rows:
                fpm = (total_count / total_words) * 1_000_000 if total_words > 0 else 0
                word_freqs[word] = fpm

            conn.execute(
                "INSERT OR REPLACE INTO field_ai_propensity (field_id, time_window, total_excess, word_breakdown) VALUES (?, ?, 0, ?)",
                (fid, window, json.dumps(word_freqs)),
            )

        # Compute excess (post_gpt35 - pre_gpt35)
        pre_row = conn.execute(
            "SELECT word_breakdown FROM field_ai_propensity WHERE field_id = ? AND time_window = 'pre_gpt35'",
            (fid,),
        ).fetchone()
        post_row = conn.execute(
            "SELECT word_breakdown FROM field_ai_propensity WHERE field_id = ? AND time_window = 'post_gpt35'",
            (fid,),
        ).fetchone()

        if pre_row and post_row:
            pre_freqs = json.loads(pre_row[0])
            post_freqs = json.loads(post_row[0])

            total_excess = 0
            for word in MARKER_WORDS:
                excess = post_freqs.get(word, 0) - pre_freqs.get(word, 0)
                if excess > 0:
                    total_excess += excess

            # Update the post_gpt35 row with the excess score
            conn.execute(
                "UPDATE field_ai_propensity SET total_excess = ? WHERE field_id = ? AND time_window = 'post_gpt35'",
                (total_excess, fid),
            )

        print(f"    {fname}: excess = {total_excess:.0f} per million words")

    conn.commit()
    print("  ✓ Field AI propensity scores computed")


# ── Step 5: Author Career Stage ──────────────────────────────────────────

def compute_author_career_stage(conn: sqlite3.Connection):
    """Fetch first-publication-year for authors missing it."""
    missing = conn.execute(
        """SELECT DISTINCT a.author_id
        FROM authors a
        JOIN paper_authors pa ON a.author_id = pa.author_id
        WHERE a.first_pub_year IS NULL AND pa.position = 'first'
        LIMIT 5000"""
    ).fetchall()

    if not missing:
        print("  Author career stage data already populated.")
        return

    print(f"  Fetching career data for {len(missing)} first-authors...")

    done = 0
    for (author_id,) in missing:
        # Get author's earliest work
        data = api_get(f"authors/A{author_id}" if not author_id.startswith("A") else f"authors/{author_id}")
        if data:
            # OpenAlex author objects have works_count, cited_by_count
            # For first pub year, we query their earliest work
            wc = data.get("works_count", 0)
            conn.execute(
                "UPDATE authors SET works_count = ? WHERE author_id = ?",
                (wc, author_id),
            )

            # Get earliest work
            earliest = api_get("works", {
                "filter": f"author.id:A{author_id}" if not author_id.startswith("A") else f"author.id:{author_id}",
                "sort": "publication_date:asc",
                "per_page": 1,
                "select": "publication_date",
            })
            results = earliest.get("results", [])
            if results:
                pub_date = results[0].get("publication_date", "")
                if pub_date:
                    year = int(pub_date[:4])
                    conn.execute(
                        "UPDATE authors SET first_pub_year = ? WHERE author_id = ?",
                        (year, author_id),
                    )

        done += 1
        if done % 100 == 0:
            conn.commit()
            print(f"    Processed {done}/{len(missing)} authors")

    conn.commit()
    print(f"  ✓ Career stage data fetched for {done} authors")


# ── Step 6: Regression-Ready Table ───────────────────────────────────────

def build_regression_table(conn: sqlite3.Connection):
    """Export a flat regression-ready table."""
    print("  Building regression-ready table...")

    query = """
    SELECT
        p.paper_id,
        p.title,
        p.pub_date,
        f.short_name as field,
        p.time_window,
        CASE WHEN p.time_window IN ('post_gpt35', 'post_gpt4') THEN 1 ELSE 0 END as post_t,
        COALESCE(fap.total_excess, 0) as ai_propensity_f,
        d.disruption_index,
        d.cb_count,
        d.c_count,
        d.union_count,
        p.num_authors,
        COALESCE(s.cited_by_count, 0) as journal_citations,
        COALESCE(s.works_count, 0) as journal_works,
        p.open_access,
        p.cited_by_count as paper_citations,
        fa.works_count as first_author_works,
        fa.first_pub_year as first_author_first_pub,
        CASE
            WHEN fa.first_pub_year IS NOT NULL AND p.pub_date IS NOT NULL
            THEN CAST(SUBSTR(p.pub_date, 1, 4) AS INTEGER) - fa.first_pub_year
            ELSE NULL
        END as first_author_years_active
    FROM papers p
    JOIN fields f ON p.field_id = f.field_id
    LEFT JOIN disruption_scores d ON p.paper_id = d.paper_id
    LEFT JOIN sources s ON p.source_id = s.source_id
    LEFT JOIN field_ai_propensity fap ON p.field_id = fap.field_id AND fap.time_window = 'post_gpt35'
    LEFT JOIN paper_authors pa ON p.paper_id = pa.paper_id AND pa.position = 'first'
    LEFT JOIN authors fa ON pa.author_id = fa.author_id
    ORDER BY f.short_name, p.time_window, p.pub_date
    """

    df = pd.read_sql_query(query, conn)

    # Add interaction term
    df["post_x_propensity"] = df["post_t"] * df["ai_propensity_f"]

    # Export
    csv_path = DB_PATH.parent / "regression_table.csv"
    df.to_csv(csv_path, index=False)
    print(f"  ✓ Regression table exported: {csv_path}")
    print(f"    Rows: {len(df)}")
    print(f"    Columns: {list(df.columns)}")

    # Summary stats
    print("\n  Summary Statistics:")
    print(f"    Papers with disruption index: {df['disruption_index'].notna().sum()}")
    print(f"    Papers without (0 citations):  {df['disruption_index'].isna().sum()}")
    if df["disruption_index"].notna().any():
        print(f"    Disruption index range: [{df['disruption_index'].min():.4f}, {df['disruption_index'].max():.4f}]")
        print(f"    Disruption index mean:  {df['disruption_index'].mean():.4f}")
        print(f"    Disruption index std:   {df['disruption_index'].std():.4f}")

    # By field
    print("\n  AI Propensity by Field:")
    propensity = df.groupby("field")["ai_propensity_f"].first().sort_values(ascending=False)
    for field, score in propensity.items():
        print(f"    {field:25s} {score:.0f}")

    return df


# ── Main ─────────────────────────────────────────────────────────────────

def main():
    print("=" * 60)
    print("AI Impact on Research — Analysis Pipeline")
    print("=" * 60)

    if not DB_PATH.exists():
        print("ERROR: Database not found. Run collect_papers.py first.")
        sys.exit(1)

    conn = init_db()

    # Step 4: Marker words
    print("\n── Step 4: Marker-Word Analysis ──")
    compute_marker_words(conn)
    compute_field_ai_propensity(conn)

    # Step 5: Author career stage
    print("\n── Step 5: Author Career Stage ──")
    compute_author_career_stage(conn)

    # Step 6: Regression table
    print("\n── Step 6: Building Regression Table ──")
    df = build_regression_table(conn)

    conn.close()
    print("\n✓ Analysis complete!")


if __name__ == "__main__":
    main()
