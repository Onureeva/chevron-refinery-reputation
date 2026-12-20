"""Search each refinery's local outlets with Google `site:` queries via SerpApi.

Finds local stories that general news search misses. One query per outlet for the
whole period, up to --pages pages of 10 results.

Usage:
    python src/collect_local_sites.py --refineries richmond pascagoula --pages 2
"""
from datetime import date

from common import parse_date, refinery_arg_parser, save_hits
from config import END, REFINERIES, START
from serpapi_client import BudgetExceeded, SerpApi, date_range_tbs


def main():
    p = refinery_arg_parser(__doc__)
    p.add_argument("--pages", type=int, default=2)
    p.add_argument("--budget", type=int, default=100, help="max paid searches in this run")
    args = p.parse_args()

    api, rows = SerpApi(args.budget), []
    tbs = date_range_tbs(date.fromisoformat(START), date.fromisoformat(END))
    try:
        for ref in args.refineries:
            cfg = REFINERIES[ref]
            place = cfg["must_any"][0]
            for site in cfg["local_domains"]:
                q = f'Chevron "{place}" site:{site}'
                n = 0
                for page in range(args.pages):
                    data = api.search(engine="google", q=q, tbs=tbs, start=page * 10)
                    results = data.get("organic_results", [])
                    for r in results:
                        rows.append({
                            "refinery": ref, "found_via": "local_site_search", "query": q,
                            "url": r.get("link"), "title": r.get("title"), "snippet": r.get("snippet", ""),
                            "published_at": parse_date(r.get("date")),   # often missing; filled from the page later
                            "source_name": site, "body": "",
                        })
                    n += len(results)
                    if len(results) < 10:
                        break
                print(f"{ref:11} {site:28} {n} results")
    except BudgetExceeded as e:
        print(f"Stopped early: {e}")
    print(f"Paid searches used in this run: {api.used}")
    save_hits(rows, "local_sites", default_query_type="local_site")


if __name__ == "__main__":
    main()
