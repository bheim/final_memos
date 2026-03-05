#!/usr/bin/env python3
"""
verify.py — Validation and summary statistics for the research database.

Run after analyze.py to check data quality and produce summary stats.
"""

import sqlite3
import sys

import pandas as pd
import numpy as np

from config import DB_PATH, MARKER_WORDS, TIME_WINDOWS, init_db


def check_sample_sizes(conn: sqlite3.Connection):
    """Check paper counts per field × time window."""
    print("\n── Sample Sizes (Field × Time Window) ──\n")
    df = pd.read_sql_query(
        """SELECT f.short_name as field, p.time_window, COUNT(*) as n
        FROM papers p JOIN fields f ON p.field_id = f.field_id
        GROUP BY f.short_name, p.time_window
        ORDER BY f.short_name, p.time_window""",
        conn,
    )
    pivot = df.pivot(index="field", columns="time_window", values="n").fillna(0).astype(int)
    # Reorder columns
    col_order = [c for c in ["pre_gpt35", "post_gpt35", "post_gpt4"] if c in pivot.columns]
    pivot = pivot[col_order]
    print(pivot.to_string())
    print(f"\nTotal papers: {df['n'].sum()}")
    return pivot


def check_disruption_index(conn: sqlite3.Connection):
    """Validate disruption index distributions."""
    print("\n── Disruption Index Validation ──\n")

    df = pd.read_sql_query(
        """SELECT f.short_name as field, p.time_window,
            d.disruption_index, d.cb_count, d.c_count, d.union_count
        FROM disruption_scores d
        JOIN papers p ON d.paper_id = p.paper_id
        JOIN fields f ON p.field_id = f.field_id""",
        conn,
    )

    total = len(df)
    non_null = df["disruption_index"].notna().sum()
    null = df["disruption_index"].isna().sum()
    print(f"Total scores: {total}")
    print(f"  Computed:    {non_null} ({non_null/total*100:.1f}%)")
    print(f"  NULL (0 cit):{null} ({null/total*100:.1f}%)")

    valid = df[df["disruption_index"].notna()]
    if len(valid) > 0:
        di = valid["disruption_index"]
        print(f"\nDistribution (non-NULL):")
        print(f"  Min:    {di.min():.4f}")
        print(f"  25th:   {di.quantile(0.25):.4f}")
        print(f"  Median: {di.median():.4f}")
        print(f"  75th:   {di.quantile(0.75):.4f}")
        print(f"  Max:    {di.max():.4f}")
        print(f"  Mean:   {di.mean():.4f}")
        print(f"  Std:    {di.std():.4f}")

        # Check bounds
        out_of_bounds = ((di < -1) | (di > 1)).sum()
        if out_of_bounds > 0:
            print(f"\n  ⚠ WARNING: {out_of_bounds} values outside [-1, 1] range!")
        else:
            print(f"\n  ✓ All values in [-1, 1] range")

        # By field
        print(f"\nMean Disruption Index by Field:")
        field_means = valid.groupby("field")["disruption_index"].agg(["mean", "median", "count"])
        field_means = field_means.sort_values("mean", ascending=False)
        print(field_means.to_string())

        # By time window
        print(f"\nMean Disruption Index by Time Window:")
        window_means = valid.groupby("time_window")["disruption_index"].agg(["mean", "median", "count"])
        print(window_means.to_string())

    return df


def check_ai_propensity(conn: sqlite3.Connection):
    """Check AI propensity scores and compare to methodology.md benchmarks."""
    print("\n── AI Propensity Scores ──\n")

    df = pd.read_sql_query(
        """SELECT f.short_name as field, fap.time_window, fap.total_excess
        FROM field_ai_propensity fap
        JOIN fields f ON fap.field_id = f.field_id
        ORDER BY fap.total_excess DESC""",
        conn,
    )

    # Show the post_gpt35 scores (the main propensity measure)
    post = df[df["time_window"] == "post_gpt35"].sort_values("total_excess", ascending=False)
    print("Field AI Propensity (post_gpt35 excess over pre_gpt35):")
    for _, row in post.iterrows():
        print(f"  {row['field']:25s} {row['total_excess']:8.0f}")

    # Compare to methodology.md benchmarks
    benchmarks = {
        "Computer Science": 2427,
        "Business & Management": 2378,
        "Psychology": 1576,
        "Biology": 1232,
        "Chemistry": 1098,
        "Arts & Humanities": 964,
        "Physics": 783,
        "Mathematics": 746,
    }

    print("\nComparison to existing Kobak analysis (methodology.md):")
    print(f"  {'Field':25s} {'Our Score':>10s} {'Benchmark':>10s} {'Diff':>8s}")
    for _, row in post.iterrows():
        bench = benchmarks.get(row["field"], None)
        if bench:
            diff = row["total_excess"] - bench
            print(f"  {row['field']:25s} {row['total_excess']:10.0f} {bench:10d} {diff:+8.0f}")

    return df


def check_controls(conn: sqlite3.Connection):
    """Validate control variables."""
    print("\n── Control Variables ──\n")

    # Number of authors
    print("Number of Authors:")
    df = pd.read_sql_query("SELECT num_authors FROM papers", conn)
    print(f"  Mean: {df['num_authors'].mean():.1f}, Median: {df['num_authors'].median():.0f}, "
          f"Min: {df['num_authors'].min()}, Max: {df['num_authors'].max()}")

    # Open access
    oa = pd.read_sql_query("SELECT open_access, COUNT(*) as n FROM papers GROUP BY open_access", conn)
    print(f"\nOpen Access: {oa.to_dict('records')}")

    # Journal metrics
    print("\nJournal Citation Counts (proxy for JIF):")
    jdf = pd.read_sql_query(
        "SELECT cited_by_count, works_count FROM sources WHERE cited_by_count > 0",
        conn,
    )
    if len(jdf) > 0:
        print(f"  Journals with data: {len(jdf)}")
        print(f"  Cited-by mean: {jdf['cited_by_count'].mean():.0f}, median: {jdf['cited_by_count'].median():.0f}")

    # Author career stage
    print("\nFirst-Author Career Stage:")
    adf = pd.read_sql_query(
        """SELECT a.works_count, a.first_pub_year
        FROM authors a
        JOIN paper_authors pa ON a.author_id = pa.author_id
        WHERE pa.position = 'first'""",
        conn,
    )
    print(f"  First authors: {len(adf)}")
    print(f"  Works count — mean: {adf['works_count'].mean():.1f}, median: {adf['works_count'].median():.0f}")
    has_year = adf["first_pub_year"].notna().sum()
    print(f"  First pub year available: {has_year}/{len(adf)} ({has_year/len(adf)*100:.1f}%)")


def spot_check_disruption(conn: sqlite3.Connection, n: int = 5):
    """Spot-check a few disruption index calculations."""
    print(f"\n── Spot Check: {n} Random Papers ──\n")

    papers = pd.read_sql_query(
        f"""SELECT p.paper_id, p.title, p.cited_by_count, f.short_name as field,
            d.disruption_index, d.cb_count, d.c_count, d.union_count
        FROM papers p
        JOIN fields f ON p.field_id = f.field_id
        JOIN disruption_scores d ON p.paper_id = d.paper_id
        WHERE d.disruption_index IS NOT NULL
        ORDER BY RANDOM()
        LIMIT {n}""",
        conn,
    )

    for _, row in papers.iterrows():
        title = (row["title"] or "")[:60]
        print(f"  Paper: {title}...")
        print(f"    Field: {row['field']}, Cited-by: {row['cited_by_count']}")
        print(f"    |CB|={row['cb_count']}, |C|={row['c_count']}, |CB∪C|={row['union_count']}")
        print(f"    DI = ({row['cb_count']} - {row['c_count']}) / {row['union_count']} = {row['disruption_index']:.4f}")
        # Verify math
        if row["union_count"] > 0:
            expected = (row["cb_count"] - row["c_count"]) / row["union_count"]
            match = abs(expected - row["disruption_index"]) < 0.0001
            print(f"    Math check: {'✓' if match else '✗ MISMATCH'}")
        print()


def main():
    print("=" * 60)
    print("AI Impact on Research — Verification & Summary")
    print("=" * 60)

    if not DB_PATH.exists():
        print("ERROR: Database not found. Run collect_papers.py and analyze.py first.")
        sys.exit(1)

    conn = init_db()

    check_sample_sizes(conn)
    check_disruption_index(conn)
    check_ai_propensity(conn)
    check_controls(conn)
    spot_check_disruption(conn)

    conn.close()
    print("\n✓ Verification complete!")


if __name__ == "__main__":
    main()
