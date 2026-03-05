# AI Penetration Across Research Fields: Methodology & Approach

## Overview

This project measures how AI-assisted writing (specifically post-ChatGPT) has penetrated academic research across 21 disciplines. We replicate and extend the marker-word method from Kobak et al. (2025), published in *Science Advances*, applying it to a cross-field comparison using OpenAlex as the data source.

The core finding: AI penetration varies roughly 3x across fields, with Decision Sciences, Computer Science, and Business at the top (~2,400–2,550 excess frequency per million words) and Mathematics, Physics, and Arts & Humanities at the bottom (~750–960).

## Source Paper

**Kobak, D., González-Márquez, R., Horvát, E.-Á., & Lause, J. (2025).** "Delving into LLM-assisted writing in biomedical publications through excess vocabulary." *Science Advances, 11*, eadt3813.

The paper is included in this folder as `sciadv.adt3813.pdf`.

### Key Ideas from Kobak et al.

The paper identifies "marker words" — English words whose frequency in academic abstracts spiked sharply after ChatGPT's release in November 2022. These are not topic words (like "covid" or "transformer") but **style words** — words that LLMs disproportionately favor when generating or editing text. Examples include *delve*, *intricate*, *comprehensive*, *pivotal*, *leveraging*, and *multifaceted*.

The method computes excess frequency: the difference between a word's observed frequency in post-ChatGPT papers and its expected frequency based on pre-ChatGPT trends. Summing these excess frequencies across all marker words produces a field-level "AI penetration" score — a lower bound on the fraction of text that was processed through an LLM.

Kobak et al. applied this to 15 million PubMed biomedical abstracts and found that at least 13.5% of 2024 abstracts showed signs of LLM processing, with penetration reaching 40%+ in some subfields and journals.

## Our Extension

We applied the same marker-word method across 21 distinct academic fields (not just biomedicine), using OpenAlex as a broader data source. OpenAlex covers all disciplines with structured metadata, including a topic hierarchy that lets us cleanly assign papers to fields.

## Data Collection

### Source
OpenAlex API (https://api.openalex.org). Requires an API key stored in `.env` as `OPENALEX_API_KEY`.

### Field Classification
We use OpenAlex's `primary_topic.field.id` filter, which classifies each paper by its **primary** field (not secondary tags). This is cleaner than the older `concepts.id` approach, which could tag a single paper with multiple disciplines. Field IDs are auto-discovered from the `/fields` endpoint on first run and cached in `data/field_ids.json`.

Important API detail: the filter requires the **numeric** field ID (e.g., `17`), not the full URL (`https://openalex.org/fields/17`). The script handles this extraction automatically.

### Fields Analyzed (21)
Computer Science, Mathematics, Physics & Astronomy, Chemistry, Materials Science, Engineering, Environmental Science, Earth & Planetary Sciences, Biology (Agricultural & Biological Sciences), Biochemistry/Genetics/Molecular Biology, Neuroscience, Medicine, Pharmacology/Toxicology/Pharmaceutics, Psychology, Economics/Econometrics/Finance, Business/Management/Accounting, Arts & Humanities, Nursing/Health Professions, Energy, Immunology & Microbiology, Decision Sciences.

Note: Education and Political Science were initially included but both mapped to OpenAlex's "Social Sciences" field (same ID), producing duplicate samples. They were replaced with Energy, Immunology & Microbiology, and Decision Sciences for 21 distinct fields.

### Time Periods
- **Pre-ChatGPT**: January 1, 2021 – October 31, 2022 (before ChatGPT 3.5 released November 30, 2022)
- **Post-ChatGPT**: January 1, 2024 – January 1, 2025 (allowing a full year for adoption to take hold; skipping the transitional 2023 period)

### Sampling Strategy
We collect 5,000 abstracts per field per period (210,000 total). Papers are **truly randomly sampled** using OpenAlex's `sample` parameter with varying `seed` values. Each API call with a unique seed returns ~150–200 random papers from the full filtered population. We make multiple calls with incrementing seeds (seed=1, seed=2, ...) and deduplicate by paper ID until reaching the 5,000 target. This avoids the bias of cursor-based pagination, which returns papers in a fixed internal order.

All additional filters: `has_abstract:true`, `language:en`.

### Caching
Raw abstracts are cached as CSV files in `data/` (one file per field per period, 42 files total). The script checks for cached files on each run and skips re-fetching, so re-running for visualization changes is instant.

## Analysis Method

### Marker Words (30)
Drawn from Kobak et al.'s identified excess vocabulary — words that showed statistically significant frequency increases in post-2023 academic text:

```
delve, intricate, commendable, meticulous, notably, comprehensive,
underscores, pivotal, realm, multifaceted, showcasing, tapestry,
arguably, facilitating, streamline, leveraging, foster, harnessing,
landscape, evolving, crucial, invaluable, innovative, noteworthy,
nuanced, underscore, encompasses, groundbreaking, paramount, enhance
```

These are predominantly **style words** (adjectives, verbs, adverbs) rather than content words — they reflect how text is written, not what it's about.

### Frequency Computation
For each corpus (field × period):
1. Tokenize all abstracts (lowercase, split on non-alpha characters via regex `[a-z]+`)
2. Count total words and occurrences of each marker word
3. Compute frequency per million words: `(count / total_words) * 1,000,000`

### AI Penetration Score
For each field:
1. `excess[word] = freq_post[word] - freq_pre[word]`
2. `total_excess = sum(max(excess[word], 0) for word in marker_words)` — only positive excesses count (a word decreasing doesn't indicate less AI use)
3. The total excess is the field's AI penetration score

### Interpretation
Higher scores indicate more AI-influenced writing. This is a **lower bound** — it only detects papers that happen to use these specific marker words; many AI-processed papers will use none of them.

## Results

Ranked by AI penetration score (excess marker-word frequency per million words):

| Rank | Field | Score |
|------|-------|-------|
| 1 | Decision Sciences | 2,555 |
| 2 | Computer Science | 2,427 |
| 3 | Business & Management | 2,378 |
| 4 | Energy | 1,731 |
| 5 | Economics & Finance | 1,724 |
| 6 | Engineering | 1,694 |
| 7 | Psychology | 1,576 |
| 8 | Environmental Science | 1,443 |
| 9 | Neuroscience | 1,320 |
| 10 | Pharmacology | 1,287 |
| 11 | Biology | 1,232 |
| 12 | Biochem & Mol. Biology | 1,198 |
| 13 | Materials Science | 1,198 |
| 14 | Nursing & Health Prof. | 1,173 |
| 15 | Medicine | 1,165 |
| 16 | Chemistry | 1,098 |
| 17 | Earth & Planetary Sci. | 1,028 |
| 18 | Immunology & Microbio. | 1,021 |
| 19 | Arts & Humanities | 964 |
| 20 | Physics & Astronomy | 783 |
| 21 | Mathematics | 746 |

## Output Files

| File | Description |
|------|-------------|
| `ai_penetration_analysis.py` | Complete pipeline script (data collection, analysis, visualization) |
| `.env` | OpenAlex API key |
| `data/*.csv` | Raw abstracts per field/period (42 files, ~210K papers total) |
| `data/field_ids.json` | Cached OpenAlex field ID mappings |
| `results_summary.csv` | Field-level AI penetration scores |
| `results_detailed.csv` | Per-word frequency breakdown for all fields |
| `fig_ai_penetration_by_field.png` | Horizontal bar chart ranked by score |
| `fig_marker_word_heatmap.png` | Heatmap: excess frequency × field × word |
| `fig_pre_post_comparison.png` | Pre/post grouped bars for top 6 words |
| `fig_field_clusters.png` | Scatter: breadth vs. depth of marker-word shifts |
| `sciadv.adt3813.pdf` | The Kobak et al. source paper |

## Technical Notes

- **OpenAlex API quirk**: The `primary_topic.field.id` filter requires numeric IDs (e.g., `27`), not full URLs. The script auto-discovers and caches the correct mappings.
- **Random sampling**: OpenAlex's `sample` parameter caps at ~200 results per call. The multi-seed approach (calling with seed=1, seed=2, etc.) builds up a larger truly random sample by deduplicating across calls.
- **Python version**: Tested on Python 3.13. Uses type hints like `dict | None` which require 3.10+.
- **Dependencies**: `requests`, `python-dotenv`, `pandas`, `matplotlib`, `seaborn`, `numpy`
- **Runtime**: ~15–20 minutes for full data collection (API-bound); analysis and visualization take seconds.

## Limitations

- Marker words are calibrated for biomedical text (Kobak's original domain). Some may be less diagnostic in other fields where words like "comprehensive" or "innovative" were already common pre-ChatGPT.
- The method detects a lower bound — papers processed through LLMs that don't happen to use any marker words go undetected.
- We use abstracts only, not full text. Kobak also used abstracts; full-text analysis might show different patterns.
- The pre-period (2021–Oct 2022) assumes minimal LLM influence, which is reasonable but not perfectly clean (GPT-3 existed, though ChatGPT hadn't launched).
- OpenAlex's "Social Sciences" field lumps Education, Political Science, Sociology, etc. together — finer-grained analysis would require subfield filtering.
