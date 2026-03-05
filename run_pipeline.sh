#!/bin/bash
# Run the full data collection and analysis pipeline.
# Prerequisites: Python 3.10+, pip install -r requirements.txt
# Make sure .env contains your OpenAlex API key (email address).

set -e

echo "=== Installing dependencies ==="
pip install -r requirements.txt

echo ""
echo "=== Step 1-3: Collecting papers & citation graphs ==="
python3 collect_papers.py

echo ""
echo "=== Step 4-6: Marker words, career stage, regression table ==="
python3 analyze.py

echo ""
echo "=== Step 7: Verification & summary stats ==="
python3 verify.py

echo ""
echo "=== Done! ==="
echo "Output files:"
echo "  research.db          — SQLite database with all data"
echo "  regression_table.csv — Flat file ready for regression"
