"""
Shared configuration for the AI-impact-on-research analysis pipeline.
"""

import os
import sqlite3
from pathlib import Path
from dotenv import load_dotenv

# ── Paths ──────────────────────────────────────────────────────────────────
BASE_DIR = Path(__file__).parent
DATA_DIR = BASE_DIR / "data"
DB_PATH = BASE_DIR / "research.db"
ENV_PATH = BASE_DIR / ".env"

DATA_DIR.mkdir(exist_ok=True)
load_dotenv(ENV_PATH)

# ── OpenAlex API ───────────────────────────────────────────────────────────
OPENALEX_API_KEY = os.getenv("OPENALEX_API_KEY", "")
OPENALEX_BASE = "https://api.openalex.org"
# Polite pool: include mailto in all requests
OPENALEX_PARAMS = {"mailto": OPENALEX_API_KEY} if OPENALEX_API_KEY else {}

# ── Fields (8 target fields) ──────────────────────────────────────────────
# We'll auto-discover IDs from OpenAlex; these are display names to match.
TARGET_FIELDS = [
    "Computer Science",
    "Business, Management and Accounting",
    "Psychology",
    "Agricultural and Biological Sciences",
    "Chemistry",
    "Arts and Humanities",
    "Physics and Astronomy",
    "Mathematics",
]

# Friendly short names for output
FIELD_SHORT_NAMES = {
    "Computer Science": "Computer Science",
    "Business, Management and Accounting": "Business & Management",
    "Psychology": "Psychology",
    "Agricultural and Biological Sciences": "Biology",
    "Chemistry": "Chemistry",
    "Arts and Humanities": "Arts & Humanities",
    "Physics and Astronomy": "Physics",
    "Mathematics": "Mathematics",
}

# ── Time Windows ──────────────────────────────────────────────────────────
TIME_WINDOWS = {
    "pre_gpt35": ("2023-03-01", "2023-12-31"),
    "post_gpt35": ("2024-01-01", "2024-06-30"),
    "post_gpt4":  ("2024-09-01", "2025-03-31"),
}

# ── Sampling ──────────────────────────────────────────────────────────────
PAPERS_PER_CELL = 10    # target per field × time window (start small, scale up later)
MAX_SEEDS = 5           # safety cap on seed iterations

# ── 30 Kobak Marker Words ────────────────────────────────────────────────
MARKER_WORDS = [
    "delve", "intricate", "commendable", "meticulous", "notably",
    "comprehensive", "underscores", "pivotal", "realm", "multifaceted",
    "showcasing", "tapestry", "arguably", "facilitating", "streamline",
    "leveraging", "foster", "harnessing", "landscape", "evolving",
    "crucial", "invaluable", "innovative", "noteworthy", "nuanced",
    "underscore", "encompasses", "groundbreaking", "paramount", "enhance",
]

# ── Database Schema ───────────────────────────────────────────────────────
SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS fields (
    field_id        TEXT PRIMARY KEY,
    display_name    TEXT NOT NULL,
    short_name      TEXT NOT NULL,
    openalex_id     TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS papers (
    paper_id        TEXT PRIMARY KEY,
    title           TEXT,
    abstract        TEXT,
    pub_date        TEXT,
    field_id        TEXT NOT NULL,
    time_window     TEXT NOT NULL,
    doi             TEXT,
    open_access     INTEGER,
    cited_by_count  INTEGER DEFAULT 0,
    source_id       TEXT,
    num_authors     INTEGER DEFAULT 0,
    FOREIGN KEY (field_id) REFERENCES fields(field_id),
    FOREIGN KEY (source_id) REFERENCES sources(source_id)
);

CREATE TABLE IF NOT EXISTS sources (
    source_id       TEXT PRIMARY KEY,
    display_name    TEXT,
    cited_by_count  INTEGER DEFAULT 0,
    works_count     INTEGER DEFAULT 0
);

CREATE TABLE IF NOT EXISTS authors (
    author_id       TEXT PRIMARY KEY,
    display_name    TEXT,
    works_count     INTEGER DEFAULT 0,
    first_pub_year  INTEGER
);

CREATE TABLE IF NOT EXISTS paper_authors (
    paper_id        TEXT NOT NULL,
    author_id       TEXT NOT NULL,
    position        TEXT,
    PRIMARY KEY (paper_id, author_id),
    FOREIGN KEY (paper_id) REFERENCES papers(paper_id),
    FOREIGN KEY (author_id) REFERENCES authors(author_id)
);

CREATE TABLE IF NOT EXISTS paper_references (
    paper_id            TEXT NOT NULL,
    referenced_paper_id TEXT NOT NULL,
    PRIMARY KEY (paper_id, referenced_paper_id),
    FOREIGN KEY (paper_id) REFERENCES papers(paper_id)
);

CREATE TABLE IF NOT EXISTS paper_citations (
    paper_id        TEXT NOT NULL,
    citing_paper_id TEXT NOT NULL,
    PRIMARY KEY (paper_id, citing_paper_id)
);

CREATE TABLE IF NOT EXISTS disruption_scores (
    paper_id        TEXT PRIMARY KEY,
    cb_count        INTEGER,
    c_count         INTEGER,
    union_count     INTEGER,
    disruption_index REAL,
    FOREIGN KEY (paper_id) REFERENCES papers(paper_id)
);

CREATE TABLE IF NOT EXISTS marker_word_counts (
    paper_id        TEXT NOT NULL,
    word            TEXT NOT NULL,
    count           INTEGER DEFAULT 0,
    total_words     INTEGER DEFAULT 0,
    freq_per_million REAL DEFAULT 0,
    PRIMARY KEY (paper_id, word),
    FOREIGN KEY (paper_id) REFERENCES papers(paper_id)
);

CREATE TABLE IF NOT EXISTS field_ai_propensity (
    field_id        TEXT NOT NULL,
    time_window     TEXT NOT NULL,
    total_excess    REAL DEFAULT 0,
    word_breakdown  TEXT,
    PRIMARY KEY (field_id, time_window),
    FOREIGN KEY (field_id) REFERENCES fields(field_id)
);

CREATE INDEX IF NOT EXISTS idx_papers_field_window ON papers(field_id, time_window);
CREATE INDEX IF NOT EXISTS idx_paper_refs ON paper_references(paper_id);
CREATE INDEX IF NOT EXISTS idx_paper_refs_ref ON paper_references(referenced_paper_id);
CREATE INDEX IF NOT EXISTS idx_paper_citations ON paper_citations(paper_id);
CREATE INDEX IF NOT EXISTS idx_paper_authors_paper ON paper_authors(paper_id);
"""


def init_db() -> sqlite3.Connection:
    """Initialize the SQLite database and return a connection."""
    conn = sqlite3.connect(str(DB_PATH), timeout=30)
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    conn.executescript(SCHEMA_SQL)
    conn.commit()
    return conn
