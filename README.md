# Chevron U.S. Refineries: Local Reputation & Tone of Voice Monitor (Jan–Nov 2026)

*Independent portfolio case study. Not affiliated with or endorsed by Chevron.*

How do U.S. media and online audiences talk about Chevron's five U.S. refineries (Richmond CA,
El Segundo CA, Pasadena TX, Pascagoula MS, Salt Lake City UT), what drives negative coverage,
and does Chevron's own voice come through?

## Business questions
1. How is each refinery covered, and where is the tone toward Chevron most negative?
2. Which topics drive negative coverage?
3. How does coverage and reaction rise and fade around events?
4. Does the viewer reaction to news videos match the tone of the articles?
5. Is Chevron's position present in coverage, and how does it sound?

## Design decisions
- **Articles are linked to a refinery, not to a state.** A Texas outlet writing about Richmond counts
  for Richmond. State and region come from the `refineries` reference table.
- **Local vs non-local** is a separate attribute: an outlet in a refinery's list of local outlets.
- **Coverage is shown next to every index**: e.g. "120 articles found, 44 full texts analysed".
  Sentiment and topics use full texts only; headline counts use all confirmed articles.
- **Reprints** (same headline on several sites) are flagged and counted separately.
- **Match status of every article-refinery link**: `confirmed` (refinery named in the text or title),
  `search_match` (no full text, found by a query naming the refinery; counted in volume only, flagged),
  `not_relevant` (full text never mentions the refinery), `confirmed_manual` / `rejected_manual`
  (labelled by hand with `src/review_tool.py`; precision of `search_match` is reported).
- **Only confirmed links enter the metrics.** A hand check of 30 random `search_match` links found
  8 about the refinery (~27% precision): Google News phrase queries often match a sidebar or
  "related stories" link, not the story itself. So volume, sentiment and topics use `confirmed`
  and `confirmed_manual` only; `search_match` is kept in the data but excluded.
- **Volume trends use full-period sources only.** NewsAPI.ai (free plan) covers the last 30 days,
  so it adds many November-only articles; counting them would fake a November spike for every
  refinery. Monthly volume and share-of-voice use articles with `found_full_period = True`
  (Google News via SerpApi and local-outlet search, Jan–Nov); NewsAPI.ai articles are used for
  texts, sentiment and the November incident deep-dive.
- **Search depth**: months where Google returned full result pages are re-queried deeper
  (`--pages 4`), so monthly counts are not capped by the number of pages fetched.
- **Full texts** come from the publisher page; when it is paywalled or blocks bots, the Internet
  Archive snapshot is tried (`text_source` = publisher_page / web_archive / newsapi_ai).
- **Name queries for people** (e.g. the CEO) are not tied to one refinery: such an article is linked
  to a refinery only if it mentions it; otherwise it stays in `articles` / `article_people` as
  corporate context.
- **Comments** are classified as on-topic / off-topic first: a comment under an earthquake video is
  often about the earthquake, not Chevron. Labelled "viewer reaction to the story": commenters'
  location is unknown.
- Articles and comments are aggregated **separately** and joined by `event_id`, so counts don't multiply.

## Data sources
| Source | Gives | Period |
|---|---|---|
| SerpApi (Google News, month by month) | real links, titles, snippets, dates for three query types: `refinery_chevron` (Chevron + city + refinery), `refinery_name` ("Richmond refinery", "Chevron Richmond"), `person` (refinery leaders and executives from `data/people.csv`) | Jan–Nov |
| SerpApi `site:` search of local outlets | local stories general search misses | Jan–Nov |
| NewsAPI.ai (free plan) | links + full text | last 30 days |
| Google News RSS / Bing News RSS | extra headlines | Jan–Nov / recent |
| Publisher pages (Trafilatura) | full text where not paywalled | any |
| YouTube Data API | news videos and public comments | Jan–Nov |

## Pipeline
```
src/collect_serpapi_news.py   -> data/raw/hits/serpapi_news.csv
src/collect_local_sites.py    -> data/raw/hits/local_sites.csv
src/collect_newsapi_ai.py     -> data/raw/hits/newsapi_ai.csv
src/collect_rss.py            -> data/raw/hits/rss.csv
src/build_articles.py         -> data/processed/{refineries, articles, article_refineries}.csv
                                 data/raw/article_texts.csv, data/article_review.csv
src/collect_youtube.py        -> data/raw/comments_youtube.csv, data/youtube_review.csv
src/analyze.py                -> data/processed/{article_scores, topics, comment_scores}.csv
data/events.csv               -> manually curated events (event_id, refinery, date)
data/people.csv               -> refinery leaders and executives searched by name (with validity dates)
data/processed/search_log.csv -> every search made: query, type, month, number of results
```
All collectors write the same columns, so sources can be added or removed independently.
SerpApi responses are cached on disk: re-runs cost no searches.

## Tables
| Table | One row | Key fields |
|---|---|---|
| refineries | refinery | refinery_id, name, city, state, region |
| articles | unique article | article_id, published_at, title, url, domain, source_type, has_text, is_reprint |
| article_refineries | article x refinery | article_id, refinery_id, match_status, scope |
| article_texts | article with full text | article_id, body, text_source (raw only) |
| people | person | person_id, name, role, refinery_id, valid_from, valid_to |
| article_people | article x person | article_id, person_id, found_by_query, named_in_article |
| search_log | search | query, query_type, refinery, month, page, n_results |
| article_scores | analysed article x refinery | sentiment toward Chevron, topic_id |
| topics | NMF topic | topic_id, top_phrases, label |
| comment_scores | comment | video_id, refinery_id, relevance, sentiment |
| events | event | event_id, refinery_id, event_date, event_type |

## API keys
| Key | Where |
|---|---|
| `SERPAPI_KEY` | serpapi.com (free: 250 searches/month) |
| `NEWSAPI_AI_KEY` | newsapi.ai (free: 2,000 tokens, last 30 days) |
| `YOUTUBE_API_KEY` | console.cloud.google.com -> YouTube Data API v3 -> Credentials |
| `REDDIT_*` | reddit.com/prefs/apps (optional) |

Locally: copy `.env.example` to `.env`. In Colab: add them to *Secrets* and run the
"Load API keys" cell in `notebooks/run_in_colab.ipynb` (scripts started with `!python`
cannot read Colab Secrets directly).

## Run
Open `notebooks/run_in_colab.ipynb` in Colab and run top to bottom, or locally:
```bash
pip install -r requirements.txt
python src/collect_serpapi_news.py --refineries richmond pascagoula --budget 30   # pilot
python src/build_articles.py
python src/analyze.py --topics 8
```

## Data ethics
- Raw article texts and comments are not published (git-ignored); the repo holds code,
  metadata and aggregated results.
- Commenter names are stored only as hashes.
