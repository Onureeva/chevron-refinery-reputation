# Chevron Media Intelligence
## Refinery Reputation & Crisis Communication | January–November 2026

**Olga Nureeva, MSBA** · Independent business analytics portfolio project

How can a geographically dispersed company monitor reputational risk and assess its communication priorities beyond the number of media mentions?

This project develops a prototype for monitoring five U.S. Chevron refineries (El Segundo, Richmond, Pascagoula, Pasadena, and Salt Lake City). It integrates news coverage, corporate releases, and collected YouTube comments, with a dedicated case study of the November 28 El Segundo earthquake.

**[Explore the interactive Tableau dashboards](https://public.tableau.com/views/ChevronMediaIntelligenceRefineryReputationandCrisisCommunication2026/ChevronMediaIntelligence2026)** · **[Read the full analytical report (PDF)](reports/Chevron_Media_Intelligence_Report.pdf)**

*Independent project based on publicly available data. Not affiliated with or endorsed by Chevron.*

## Key findings

| Finding | Business implication |
| --- | --- |
| **22.5–40.6%** of eligible news articles across refineries with sufficient data contained a detected Chevron statement. | Monitor corporate message visibility across outlets and high-priority topics. |
| In the earthquake case study, **49 of 62 articles** (79%) without a detected statement concentrated on flames and smoke near LAX and initial alerts. | Review message distribution and media engagement during the early stages of a crisis. |
| Articles with detected statements showed less negative sentiment in **four of five** observed time intervals. | Investigate the association between statement visibility and coverage; it does not establish causality. |
| At El Segundo, **62%** of corporate releases focused on business and investment, while **73%** of news coverage concerned safety and incidents. | Compare corporate messaging priorities with external coverage and stakeholder concerns. |
| El Segundo recorded the highest negative news share (**27.4%**); Richmond had the largest gap between news sentiment (**−0.11**) and collected audience sentiment (**−0.63**). | Combine media monitoring with audience analysis to identify local reputational risks. |

These findings describe the collected sample, not the entirety of media coverage or community opinion.

## Interactive dashboards

### 1. Refinery Media & Reputation Overview

Geographic sentiment, refinery scorecard, and comparable monthly news volume and share of coverage.

[![Dashboard 1: refinery overview](reports/images/dashboard-1-overview.jpg)](https://public.tableau.com/views/ChevronMediaIntelligenceRefineryReputationandCrisisCommunication2026/ChevronMediaIntelligence2026)

### 2. Media and Audience Sentiment Drivers

An interactive refinery-level view of topic priorities across channels, topic alignment, monthly topic sentiment, and keyword-based audience themes.

[![Dashboard 2: topic priorities and audience concerns](reports/images/dashboard-2-topics.jpg)](https://public.tableau.com/views/ChevronMediaIntelligenceRefineryReputationandCrisisCommunication2026/ChevronMediaIntelligence2026)

### 3. El Segundo: Crisis Communication Analysis

A focused look at earthquake-related media visibility, statement presence by crisis subtopic, hourly coverage and sentiment association.

[![Dashboard 3: crisis communication](reports/images/dashboard-3-crisis.jpg)](https://public.tableau.com/views/ChevronMediaIntelligenceRefineryReputationandCrisisCommunication2026/ChevronMediaIntelligence2026)

## Data and methodology

| Scope | Count |
| --- | ---: |
| Raw search results | 1,908 |
| Unique URLs | 1,488 |
| Confirmed article–refinery links | 594 |
| Relevant unique articles | 566 |
| Full-period links used for comparable monthly volume | 436 |

The separate earthquake baseline contains 654 collected news articles, of which 160 mention Chevron (24.5%). Statement-detection analysis of the refinery-related earthquake sample uses 112 eligible full-text articles; it has a different denominator.

**Sources:** Google News via SerpApi, NewsAPI.ai, regional news outlets, corporate releases, RSS, and YouTube Data API.

**Workflow**

1. **Collection & data quality:** multi-source collection, publisher/web-archive text retrieval, deduplication, confirmed article–refinery links and manual review.
2. **NLP:** RoBERTa sentiment, BART zero-shot business topic classification across channels, TF-IDF + NMF (11 news topics), keyword-based comment themes.
3. **Statement detection:** rule-based identification of attributed Chevron statements in eligible texts (at least 1,500 characters), with independent manual validation.
4. **Data engineering:** SQLite relational data model and SQL marts for comparative coverage, channel alignment, event analysis and refinery scorecards.
5. **BI & communication:** three Tableau dashboards, exploratory business findings, limitations, and practical recommendations.

### Statement detection validation

The second, independent validation sample comprised 28 manually labeled earthquake articles (15 flagged, 13 unflagged).

| Metric | Validation sample | Weighted estimate |
| --- | ---: | ---: |
| Precision | 100% | 100% |
| Recall | 78.9% | 72.4% |
| F1 | 0.882 | 0.840 |

No false positives were observed in this small sample. The weighted estimates account for the different proportions of flagged and unflagged articles in the 112 eligible earthquake articles. Dashboard values are observed detection shares, not adjusted estimates. These results validate the statement rule only, not the sentiment or zero-shot models; the small sample warrants caution.

The refinery scorecard displays statement shares only where at least 30 articles are eligible. The general topic and hourly SQL marts apply a 10-article eligibility threshold; the separate crisis-subtopic breakdown shows its actual sample sizes.

## Repository structure

```text
src/                     Python collection, processing, NLP, validation and export
sql/marts.sql            SQLite analytics marts used by Tableau
notebooks/               Colab workflow
data/                    Reference tables; generated datasets are not bundled
reports/                 Final report and dashboard previews
requirements.txt         Python dependencies
.env.example              API key template (no credentials)
```

**Key code:** [Data processing](src/build_articles.py) · [NLP analysis](src/analyze.py) · [Statement validation](src/validate_voice.py) · [Earthquake deep dive](src/quake_deep_dive.py) · [Database build](src/build_db.py) · [SQL marts](sql/marts.sql)

## Running the pipeline

Use [the Colab workflow](notebooks/run_in_colab.ipynb) or install dependencies locally:

```bash
pip install -r requirements.txt
```

Copy `.env.example` to a local `.env` and supply your own API credentials. The notebook describes the collection and preprocessing sequence. After data collection and the manual review steps, the main analysis and export commands are:

```bash
python src/build_articles.py
python src/analyze.py --topics 11
python src/quake_deep_dive.py
python src/build_db.py
```

The source code is provided for inspection and as a workflow prototype. The original collection depends on historical search results, API access, available article texts and manual labels. Re-running today will not necessarily reproduce the frozen report figures. Raw texts, comments, private credentials and article-level derived datasets are not bundled; the published report and Tableau story document the analytical outputs.

## Limitations and responsible interpretation

- Only sources covering January–November are used for monthly volume; NewsAPI.ai adds detailed recent coverage and would otherwise overrepresent November.
- Confirmed refinery links are used in analysis; reprints are excluded from original-story sentiment and topic metrics.
- Channel sample sizes differ, and collected comments are not representative of the broader community.
- Automated classification and statement detection can miss relevant content. Findings are exploratory; associations are not causal.
- Raw article texts and user comments are excluded from the published repository.

## Author

Olga Nureeva, MSBA  
Business & Data Analytics

Project design, research questions, metric definitions, manual labeling and validation, interpretation and dashboards by the author. Claude was used to assist with Python and SQL development.
