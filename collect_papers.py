#!/usr/bin/env python3
"""
collect_papers.py — Data collection pipeline for AI-impact-on-research analysis.

Steps:
  1. Discover OpenAlex field IDs
  2. Sample papers (8 fields × 3 time windows)
  3. Collect citation graphs for disruption index
"""

import json
import re
import sqlite3
import sys
import time
from typing import Any

import requests

from config import (
    OPENALEX_BASE,
    OPENALEX_PARAMS,
    TARGET_FIELDS,
    FIELD_SHORT_NAMES,
    TIME_WINDOWS,
    PAPERS_PER_CELL,
    MAX_SEEDS,
    DATA_DIR,
    init_db,
)

SESSION = requests.Session()
SESSION.headers.update({"User-Agent": "AIResearchAnalysis/1.0"})

# Rate limiting
POLITE_DELAY = 0.12   # ~8 req/sec for polite pool
FREE_DELAY = 1.1      # ~1 req/sec fallback
REQ_DELAY = POLITE_DELAY if OPENALEX_PARAMS else FREE_DELAY


def api_get(endpoint: str, params: dict | None = None, retries: int = 5) -> dict:
    """Make a GET request to OpenAlex with retry + backoff."""
    url = f"{OPENALEX_BASE}/{endpoint}" if not endpoint.startswith("http") else endpoint
    all_params = {**OPENALEX_PARAMS, **(params or {})}

    for attempt in range(retries):
        try:
            time.sleep(REQ_DELAY)
            resp = SESSION.get(url, params=all_params, timeout=30)
            if resp.status_code == 429:
                wait = 2 ** attempt
                print(f"  Rate limited, waiting {wait}s...")
                time.sleep(wait)
                continue
            resp.raise_for_status()
            return resp.json()
        except requests.exceptions.RequestException as e:
            if attempt == retries - 1:
                print(f"  FAILED after {retries} attempts: {e}")
                return {}
            wait = 2 ** attempt
            print(f"  Request error ({e}), retrying in {wait}s...")
            time.sleep(wait)
    return {}


def reconstruct_abstract(inverted_index: dict) -> str:
    """Convert OpenAlex inverted abstract index to plain text."""
    if not inverted_index:
        return ""
    word_positions = []
    for word, positions in inverted_index.items():
        for pos in positions:
            word_positions.append((pos, word))
    word_positions.sort()
    return " ".join(w for _, w in word_positions)


# ── Step 1: Discover Field IDs ────────────────────────────────────────────

def discover_field_ids(conn: sqlite3.Connection) -> dict[str, dict]:
    """Fetch OpenAlex field IDs and cache them."""
    # Check if already cached
    cached = conn.execute("SELECT COUNT(*) FROM fields").fetchone()[0]
    if cached >= len(TARGET_FIELDS):
        rows = conn.execute("SELECT display_name, field_id, openalex_id FROM fields").fetchall()
        return {r[0]: {"field_id": r[1], "openalex_id": r[2]} for r in rows}

    cache_file = DATA_DIR / "field_ids.json"
    if cache_file.exists():
        with open(cache_file) as f:
            field_map = json.load(f)
    else:
        print("Discovering OpenAlex field IDs...")
        # OpenAlex doesn't have a /fields endpoint per se; use /concepts or topics
        # Fields are available at: https://api.openalex.org/fields
        # But let's use the topics/fields endpoint
        data = api_get("fields", {"per_page": 50})
        all_fields = data.get("results", [])

        field_map = {}
        for f in all_fields:
            name = f.get("display_name", "")
            oa_id = f.get("id", "")
            # Extract numeric ID from URL like "https://openalex.org/fields/17"
            numeric_id = oa_id.split("/")[-1] if "/" in oa_id else oa_id
            field_map[name] = {
                "openalex_id": oa_id,
                "numeric_id": numeric_id,
            }

        with open(cache_file, "w") as f:
            json.dump(field_map, f, indent=2)
        print(f"  Found {len(field_map)} fields, cached to {cache_file}")

    # Store target fields in DB
    result = {}
    for target in TARGET_FIELDS:
        matched = None
        for name, info in field_map.items():
            if name.lower() == target.lower() or target.lower() in name.lower():
                matched = (name, info)
                break

        if matched:
            name, info = matched
            numeric_id = info.get("numeric_id", info.get("openalex_id", "").split("/")[-1])
            short = FIELD_SHORT_NAMES.get(target, target)
            conn.execute(
                "INSERT OR REPLACE INTO fields (field_id, display_name, short_name, openalex_id) VALUES (?, ?, ?, ?)",
                (numeric_id, name, short, info.get("openalex_id", "")),
            )
            result[name] = {"field_id": numeric_id, "openalex_id": info.get("openalex_id", "")}
            print(f"  ✓ {short} → field ID {numeric_id}")
        else:
            print(f"  ✗ Could not match field: {target}")

    conn.commit()
    return result


# ── Step 2: Sample Papers ────────────────────────────────────────────────

def extract_paper_data(work: dict) -> dict[str, Any] | None:
    """Extract structured data from an OpenAlex work object."""
    paper_id = work.get("id", "")
    if not paper_id:
        return None

    # Reconstruct abstract
    abstract_inv = work.get("abstract_inverted_index")
    abstract = reconstruct_abstract(abstract_inv) if abstract_inv else ""
    if not abstract:
        return None  # Skip papers without abstracts

    # Source (journal) info
    source_info = {}
    primary_loc = work.get("primary_location") or {}
    source = primary_loc.get("source") or {}
    if source:
        source_info = {
            "source_id": (source.get("id") or "").split("/")[-1],
            "source_name": source.get("display_name", ""),
            "source_cited_by": source.get("cited_by_count", 0),
            "source_works": source.get("works_count", 0),
        }

    # Author info
    authorships = work.get("authorships", [])
    authors = []
    for i, a in enumerate(authorships):
        author = a.get("author") or {}
        aid = (author.get("id") or "").split("/")[-1]
        if not aid:
            continue
        pos = "first" if i == 0 else ("last" if i == len(authorships) - 1 else "middle")
        authors.append({
            "author_id": aid,
            "display_name": author.get("display_name", ""),
            "works_count": author.get("works_count", 0),
            "position": pos,
        })

    # Open access
    oa = work.get("open_access") or {}
    is_oa = 1 if oa.get("is_oa") else 0

    # Referenced works (what this paper cites)
    refs = work.get("referenced_works", [])
    ref_ids = [(r.split("/")[-1]) for r in refs if r]

    return {
        "paper_id": paper_id.split("/")[-1],
        "title": work.get("title", ""),
        "abstract": abstract,
        "pub_date": work.get("publication_date", ""),
        "doi": work.get("doi", ""),
        "open_access": is_oa,
        "cited_by_count": work.get("cited_by_count", 0),
        "num_authors": len(authorships),
        "source": source_info,
        "authors": authors,
        "referenced_work_ids": ref_ids,
    }


def store_paper(conn: sqlite3.Connection, data: dict, field_id: str, window: str):
    """Insert a paper and its related data into the database."""
    # Insert source
    src = data.get("source", {})
    if src.get("source_id"):
        conn.execute(
            "INSERT OR IGNORE INTO sources (source_id, display_name, cited_by_count, works_count) VALUES (?, ?, ?, ?)",
            (src["source_id"], src.get("source_name", ""), src.get("source_cited_by", 0), src.get("source_works", 0)),
        )

    # Insert paper
    conn.execute(
        """INSERT OR IGNORE INTO papers
        (paper_id, title, abstract, pub_date, field_id, time_window, doi, open_access, cited_by_count, source_id, num_authors)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        (
            data["paper_id"], data["title"], data["abstract"], data["pub_date"],
            field_id, window, data["doi"], data["open_access"],
            data["cited_by_count"], src.get("source_id"), data["num_authors"],
        ),
    )

    # Insert authors
    for a in data.get("authors", []):
        conn.execute(
            "INSERT OR IGNORE INTO authors (author_id, display_name, works_count) VALUES (?, ?, ?)",
            (a["author_id"], a["display_name"], a["works_count"]),
        )
        conn.execute(
            "INSERT OR IGNORE INTO paper_authors (paper_id, author_id, position) VALUES (?, ?, ?)",
            (data["paper_id"], a["author_id"], a["position"]),
        )

    # Insert references (what this paper cites)
    for ref_id in data.get("referenced_work_ids", []):
        conn.execute(
            "INSERT OR IGNORE INTO paper_references (paper_id, referenced_paper_id) VALUES (?, ?)",
            (data["paper_id"], ref_id),
        )


def sample_papers(conn: sqlite3.Connection, field_name: str, field_id: str, window_name: str, date_from: str, date_to: str):
    """Sample papers for one field × time window combination."""
    # Check existing count
    existing = conn.execute(
        "SELECT COUNT(*) FROM papers WHERE field_id = ? AND time_window = ?",
        (field_id, window_name),
    ).fetchone()[0]

    if existing >= PAPERS_PER_CELL:
        short = FIELD_SHORT_NAMES.get(field_name, field_name)
        print(f"  ✓ {short} / {window_name}: already have {existing} papers, skipping")
        return

    target = PAPERS_PER_CELL - existing
    collected = 0
    seen_ids = set()

    # Get existing IDs to avoid dupes
    rows = conn.execute(
        "SELECT paper_id FROM papers WHERE field_id = ? AND time_window = ?",
        (field_id, window_name),
    ).fetchall()
    seen_ids = {r[0] for r in rows}

    short = FIELD_SHORT_NAMES.get(field_name, field_name)
    print(f"  Sampling {target} papers for {short} / {window_name}...")

    for seed in range(1, MAX_SEEDS + 1):
        if collected >= target:
            break

        params = {
            "filter": f"primary_topic.field.id:{field_id},has_abstract:true,language:en,"
                      f"from_publication_date:{date_from},to_publication_date:{date_to}",
            "sample": 200,
            "seed": seed,
            "per_page": 200,
        }

        data = api_get("works", params)
        results = data.get("results", [])

        if not results:
            print(f"    Seed {seed}: no results")
            continue

        batch_new = 0
        for work in results:
            paper_data = extract_paper_data(work)
            if not paper_data or paper_data["paper_id"] in seen_ids:
                continue

            seen_ids.add(paper_data["paper_id"])
            store_paper(conn, paper_data, field_id, window_name)
            collected += 1
            batch_new += 1

            if collected >= target:
                break

        if seed % 5 == 0 or collected >= target:
            conn.commit()
            print(f"    Seed {seed}: +{batch_new} new, total {existing + collected}/{PAPERS_PER_CELL}")

    conn.commit()
    final = conn.execute(
        "SELECT COUNT(*) FROM papers WHERE field_id = ? AND time_window = ?",
        (field_id, window_name),
    ).fetchone()[0]
    print(f"  ✓ {short} / {window_name}: {final} papers collected")


# ── Step 3: Citation Graph for Disruption Index ──────────────────────────

def collect_citing_papers(conn: sqlite3.Connection, paper_id: str) -> set[str]:
    """Get the set of papers that cite paper_id (set CB)."""
    # Check cache first
    cached = conn.execute(
        "SELECT citing_paper_id FROM paper_citations WHERE paper_id = ?",
        (paper_id,),
    ).fetchall()
    if cached:
        return {r[0] for r in cached}

    citing = set()
    cursor_val = "*"

    while cursor_val:
        params = {
            "filter": f"cites:{paper_id}",
            "select": "id",
            "per_page": 200,
            "cursor": cursor_val,
        }
        data = api_get("works", params)
        results = data.get("results", [])

        for w in results:
            wid = (w.get("id") or "").split("/")[-1]
            if wid:
                citing.add(wid)

        meta = data.get("meta", {})
        cursor_val = meta.get("next_cursor")
        if not results:
            break

    # Cache
    for cid in citing:
        conn.execute(
            "INSERT OR IGNORE INTO paper_citations (paper_id, citing_paper_id) VALUES (?, ?)",
            (paper_id, cid),
        )

    return citing


def compute_disruption_index(conn: sqlite3.Connection, paper_id: str, cited_by_count: int):
    """Compute and store the disruption index for a single paper."""
    # Check if already computed
    existing = conn.execute(
        "SELECT disruption_index FROM disruption_scores WHERE paper_id = ?",
        (paper_id,),
    ).fetchone()
    if existing is not None:
        return

    if cited_by_count == 0:
        conn.execute(
            "INSERT OR REPLACE INTO disruption_scores (paper_id, cb_count, c_count, union_count, disruption_index) VALUES (?, 0, 0, 0, NULL)",
            (paper_id,),
        )
        return

    # Set CB: papers citing B
    print(f"\n      Fetching citers of focal paper...", end=" ", flush=True)
    cb = collect_citing_papers(conn, paper_id)
    print(f"found {len(cb)} citers")

    if not cb:
        conn.execute(
            "INSERT OR REPLACE INTO disruption_scores (paper_id, cb_count, c_count, union_count, disruption_index) VALUES (?, 0, 0, 0, NULL)",
            (paper_id,),
        )
        return

    # Set A: papers B cites (already in paper_references)
    refs = conn.execute(
        "SELECT referenced_paper_id FROM paper_references WHERE paper_id = ?",
        (paper_id,),
    ).fetchall()
    set_a = {r[0] for r in refs}
    print(f"      Paper references {len(set_a)} works.")

    # FLIPPED APPROACH: instead of fetching citers of all references (expensive),
    # fetch the reference lists of papers in CB (much smaller set) and check
    # which CB papers also cite something in set A.
    #
    # For each paper in CB, we fetch its referenced_works via the API,
    # then check for overlap with set A. This is O(|CB|) API calls instead
    # of O(|set_A|) calls where each reference could have thousands of citers.

    cb_list = list(cb)
    c_overlap = set()  # papers in CB that also cite something in A
    citers_of_a = set()  # all citers of A (= CB papers that cite A, for union calc)

    BATCH_SIZE = 50  # fetch metadata for 50 CB papers at a time
    batches = [cb_list[i:i+BATCH_SIZE] for i in range(0, len(cb_list), BATCH_SIZE)]

    print(f"      Checking {len(cb)} citers' references against set A...", flush=True)
    for batch_idx, batch in enumerate(batches):
        # Batch-fetch these papers with their referenced_works
        or_filter = "|".join(f"W{pid}" if not pid.startswith("W") else pid for pid in batch)
        cursor_val = "*"

        while cursor_val:
            params = {
                "filter": f"openalex:{or_filter}",
                "select": "id,referenced_works",
                "per_page": 200,
                "cursor": cursor_val,
            }
            data = api_get("works", params)
            results = data.get("results", [])

            for w in results:
                wid = (w.get("id") or "").split("/")[-1]
                their_refs = {(r.split("/")[-1]) for r in (w.get("referenced_works") or []) if r}
                # Does this citer also cite any of focal paper's references?
                if their_refs & set_a:
                    c_overlap.add(wid)
                    citers_of_a.add(wid)

            meta = data.get("meta", {})
            cursor_val = meta.get("next_cursor")
            if not results:
                break

        checked = min((batch_idx + 1) * BATCH_SIZE, len(cb_list))
        print(f"        Batch {batch_idx+1}/{len(batches)} ({checked}/{len(cb_list)} citers): {len(c_overlap)} overlap so far", flush=True)

    # Get |citers_of_A| using meta.count — just need the count, no pagination.
    # Batch references with OR filter, one API call per batch, read meta.count.
    # Then: denominator = |CB| + |citers_of_A| - nj (inclusion-exclusion)
    print(f"      Getting |citers_of_A| count...", flush=True)
    total_citers_of_a_count = 0
    REF_BATCH = 25
    ref_list = list(set_a)
    ref_batches = [ref_list[i:i+REF_BATCH] for i in range(0, len(ref_list), REF_BATCH)]

    for rb_idx, rb in enumerate(ref_batches):
        or_filter = "|".join(f"W{r}" if not r.startswith("W") else r for r in rb)
        params = {
            "filter": f"cites:{or_filter}",
            "per_page": 1,
        }
        data = api_get("works", params)
        batch_count = data.get("meta", {}).get("count", 0)
        total_citers_of_a_count += batch_count
        print(f"        Ref batch {rb_idx+1}/{len(ref_batches)}: +{batch_count} citers", flush=True)

    # ni = papers that cite focal paper only (not any reference)
    # nj = papers that cite focal paper AND at least one reference (= c_overlap)
    # nk = papers that cite a reference but NOT the focal paper
    nj = len(c_overlap)
    ni = len(cb) - nj
    # denominator = |CB ∪ citers_of_A| = |CB| + |citers_of_A| - nj
    denominator = len(cb) + total_citers_of_a_count - nj

    if denominator == 0:
        di = None
    else:
        di = (ni - nj) / denominator

    nk = denominator - len(cb)  # for logging
    print(f"      ni={ni}, nj={nj}, nk={nk}, D=({ni}-{nj})/{denominator} = {di:.4f}" if di is not None else f"      D=NULL", flush=True)

    conn.execute(
        "INSERT OR REPLACE INTO disruption_scores (paper_id, cb_count, c_count, union_count, disruption_index) VALUES (?, ?, ?, ?, ?)",
        (paper_id, ni, nj, nk, di),
    )


def process_disruption_indices(conn: sqlite3.Connection, batch_size: int = 50):
    """Compute disruption indices for all papers that don't have one yet."""
    papers = conn.execute(
        """SELECT p.paper_id, p.cited_by_count
        FROM papers p
        LEFT JOIN disruption_scores d ON p.paper_id = d.paper_id
        WHERE d.paper_id IS NULL
        ORDER BY p.cited_by_count DESC"""  # prioritize papers with more citations
    ).fetchall()

    total = len(papers)
    if total == 0:
        print("All disruption indices already computed.")
        return

    print(f"\nComputing disruption indices for {total} papers...")
    print("(This will take a while due to citation graph traversal)")

    done = 0
    for paper_id, cbc in papers:
        print(f"  [{done+1}/{total}] Paper {paper_id} (cited_by={cbc})...", end=" ", flush=True)
        compute_disruption_index(conn, paper_id, cbc)
        # Read back the result
        row = conn.execute(
            "SELECT disruption_index, cb_count, c_count FROM disruption_scores WHERE paper_id = ?",
            (paper_id,),
        ).fetchone()
        if row and row[0] is not None:
            print(f"DI={row[0]:.4f} (CB={row[1]}, C={row[2]})")
        else:
            print("DI=NULL (no citations)")
        done += 1
        if done % batch_size == 0:
            conn.commit()

    conn.commit()

    # Summary
    computed = conn.execute(
        "SELECT COUNT(*) FROM disruption_scores WHERE disruption_index IS NOT NULL"
    ).fetchone()[0]
    null_count = conn.execute(
        "SELECT COUNT(*) FROM disruption_scores WHERE disruption_index IS NULL"
    ).fetchone()[0]
    print(f"  ✓ Disruption indices: {computed} computed, {null_count} NULL (0 citations)")


# ── Main ─────────────────────────────────────────────────────────────────

def main():
    print("=" * 60)
    print("AI Impact on Research — Data Collection Pipeline")
    print("=" * 60)

    conn = init_db()

    # Step 1: Discover field IDs
    print("\n── Step 1: Discovering field IDs ──")
    field_map = discover_field_ids(conn)

    if not field_map:
        print("ERROR: Could not discover any field IDs. Check API access.")
        sys.exit(1)

    # Step 2: Sample papers
    print("\n── Step 2: Sampling papers ──")
    for field_name, info in field_map.items():
        fid = info["field_id"]
        for window_name, (date_from, date_to) in TIME_WINDOWS.items():
            sample_papers(conn, field_name, fid, window_name, date_from, date_to)

    # Summary
    total = conn.execute("SELECT COUNT(*) FROM papers").fetchone()[0]
    print(f"\n  Total papers collected: {total}")
    print("  Breakdown by field × window:")
    rows = conn.execute(
        """SELECT f.short_name, p.time_window, COUNT(*)
        FROM papers p JOIN fields f ON p.field_id = f.field_id
        GROUP BY f.short_name, p.time_window
        ORDER BY f.short_name, p.time_window"""
    ).fetchall()
    for name, window, count in rows:
        print(f"    {name:25s} {window:15s} {count:5d}")

    # Step 3: Disruption indices
    print("\n── Step 3: Computing disruption indices ──")
    print("NOTE: This is the most API-intensive step.")
    print("For papers with many references, each reference's citers must be fetched.")
    print("Checkpointing every 50 papers.\n")
    process_disruption_indices(conn)

    conn.close()
    print("\n✓ Data collection complete!")
    print(f"  Database: {conn}")


if __name__ == "__main__":
    main()
