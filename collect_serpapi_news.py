"""Google News results via SerpApi, month by month, for three kinds of queries:

  refinery_chevron  Chevron "Richmond" refinery          (config: search)
  refinery_name     "Richmond refinery", "Chevron Richmond" (config: name_queries)
  person            "Tolly Graves" Chevron                (data/people.csv, within valid dates)

Gives real links, titles, snippets and dates (no full text). Every response is cached,
and every search is written to data/processed/search_log.csv (what was searched, how
many results) - this documents search coverage in the portfolio.

Usage:
    python src/collect_serpapi_news.py --plan                       # show the plan and cost, no searches
    python src/collect_serpapi_news.py --refineries richmond pascagoula --budget 120   # pilot
    python src/collect_serpapi_news.py --budget 600
"""
from datetime import date, datetime

import pandas as pd

from common import load_people, months, parse_date, refinery_arg_parser, save_hits
from config import REFINERIES
from serpapi_client import CACHE_DIR, BudgetExceeded, SerpApi, date_range_tbs
from settings import PROCESSED_DIR


def build_plan(refineries: list[str], include_people: bool) -> list[dict]:
    """One entry per (query, month)."""
    plan = []
    for ref in refineries:
        cfg = REFINERIES[ref]
        for q, qtype in [(cfg["search"], "refinery_chevron")] + [(q, "refinery_name") for q in cfg["name_queries"]]:
            plan += [{"refinery": ref, "query": q, "query_type": qtype, "person_id": "", "first": f, "last": l}
                     for f, l in months()]
    if include_people:
        for p in load_people().itertuples():
            refs = p.refinery_id.split("|")
            if p.refinery_id != "corporate" and not set(refs) & set(refineries):
                continue
            target = refs[0] if len(refs) == 1 and refs[0] != "corporate" else "*"
            for variant in p.variants:
                q = f'"{variant}" Chevron'
                for f, l in months(p.valid_from, p.valid_to):
                    plan.append({"refinery": target, "query": q, "query_type": "person",
                                 "person_id": p.person_id, "first": f, "last": l})
    return plan


def main():
    p = refinery_arg_parser(__doc__)
    p.add_argument("--pages", type=int, default=2, help="max result pages per refinery query and month")
    p.add_argument("--person-pages", type=int, default=1, help="max result pages per person query and month")
    p.add_argument("--no-people", action="store_true", help="skip executive/leader name queries")
    p.add_argument("--budget", type=int, default=150, help="max paid searches in this run")
    p.add_argument("--plan", action="store_true", help="print the query plan and exit")
    args = p.parse_args()

    plan = build_plan(args.refineries, not args.no_people)
    summary = pd.DataFrame(plan).groupby(["query_type", "refinery"]).size().rename("query_months")
    print(summary.to_string())
    print(f"Total query-months: {len(plan)} (= searches on page 1; extra pages only when page 1 is full)")
    if args.plan:
        return

    api, rows, log = SerpApi(args.budget), [], []
    try:
        for item in plan:
            first, last = item["first"], item["last"]
            ref_dt = datetime.combine(last, datetime.min.time())
            max_pages = args.person_pages if item["query_type"] == "person" else args.pages
            for page in range(max_pages):
                params = dict(engine="google", tbm="nws", q=item["query"],
                              tbs=date_range_tbs(first, last), start=page * 10)
                used_before = api.used
                data = api.search(**params)
                results = data.get("news_results", [])
                log.append({"query": item["query"], "query_type": item["query_type"], "refinery": item["refinery"],
                            "person_id": item["person_id"], "month": f"{first:%Y-%m}", "page": page + 1,
                            "n_results": len(results), "paid": api.used > used_before,
                            "searched_on": date.today().isoformat()})
                for r in results:
                    rows.append({
                        "refinery": item["refinery"], "found_via": "serpapi_news", "query": item["query"],
                        "query_type": item["query_type"], "person_id": item["person_id"],
                        "url": r.get("link"), "title": r.get("title"), "snippet": r.get("snippet", ""),
                        "published_at": parse_date(r.get("date"), ref_dt) or first.isoformat(),
                        "source_name": r.get("source"), "body": "",
                    })
                print(f"{item['query_type']:16} {item['refinery']:10} {first:%Y-%m} p{page + 1} "
                      f"{item['query'][:45]:45} {len(results):3}")
                if len(results) < 10:
                    break
    except BudgetExceeded as e:
        print(f"\nStopped early: {e}. Re-run with a larger --budget: finished searches come from the cache.")

    print(f"\nPaid searches used in this run: {api.used} (cache: {CACHE_DIR})")
    logdf = pd.DataFrame(log)
    log_file = PROCESSED_DIR / "search_log.csv"
    if log_file.exists():
        logdf = pd.concat([pd.read_csv(log_file), logdf]).drop_duplicates(
            ["query", "refinery", "month", "page"], keep="last")
    logdf.to_csv(log_file, index=False)
    save_hits(rows, "serpapi_news")


if __name__ == "__main__":
    main()
