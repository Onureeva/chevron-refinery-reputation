"""NewsAPI.ai (Event Registry): recent articles WITH full text.

The free plan searches the last 30 days only, so this covers roughly November.
Each page of up to 100 articles costs 1 token (free plan: 2,000 tokens).
Stores the exact publication time (published_ts, UTC): it lets the reaction lag around an
incident be measured in hours, not days.

Usage:
    python src/collect_newsapi_ai.py --refineries richmond pascagoula
"""
from datetime import date, timedelta

from eventregistry import EventRegistry, QueryArticlesIter, QueryItems

from common import refinery_arg_parser, save_hits
from config import END, REFINERIES, START
from settings import get_secret


def main():
    p = refinery_arg_parser(__doc__)
    p.add_argument("--max-items", type=int, default=300, help="max articles per refinery")
    args = p.parse_args()

    er = EventRegistry(apiKey=get_secret("NEWSAPI_AI_KEY"), allowUseOfArchive=False)
    start = max(date.fromisoformat(START), date.today() - timedelta(days=29))
    end = min(date.fromisoformat(END), date.today())
    print(f"Searching {start} .. {end} (free plan: last 30 days)")

    rows = []
    for ref in args.refineries:
        cfg = REFINERIES[ref]
        place = cfg["city"]
        q = QueryArticlesIter(keywords=QueryItems.AND(["Chevron", place]),
                              dateStart=start.isoformat(), dateEnd=end.isoformat(),
                              lang="eng", isDuplicateFilter="skipDuplicates")
        n = 0
        for art in q.execQuery(er, sortBy="date", maxItems=args.max_items):
            ts = art.get("dateTimePub") or art.get("dateTime") or ""     # exact UTC time, e.g. 2026-11-28T18:02:00Z
            rows.append({
                "refinery": ref, "found_via": "newsapi_ai", "query": f"Chevron AND {place}",
                "url": art.get("url"), "title": art.get("title"), "snippet": "",
                "published_at": (ts or art.get("date", ""))[:10], "published_ts": ts,
                "source_name": (art.get("source") or {}).get("title"), "body": art.get("body", ""),
            })
            n += 1
        print(f"{ref}: {n} articles")
    save_hits(rows, "newsapi_ai", default_query_type="newsapi")


if __name__ == "__main__":
    main()
