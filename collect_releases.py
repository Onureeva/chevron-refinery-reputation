"""Chevron's own voice: press releases and posts on company-owned channels, Jan–Nov 2026.

Channels (searched with Google `site:` via SerpApi, quarter by quarter, cached):
  chevron.com/newsroom        corporate newsroom
  <refinery>.chevron.com      the five refinery websites
  businesswire.com            official press releases ("Chevron")
  richmondstandard.com        Chevron-funded local news site in Richmond

Each page is downloaded (same text cache as articles), its date read from the page,
and it is linked to the refineries it names. Corporate items that name no refinery
are kept with refinery_id = "corporate".

Output:
  data/processed/company_releases.csv    metadata (safe to publish)
  data/raw/company_release_texts.csv      texts and search snippets (git-ignored)

Usage:
  python src/collect_releases.py --plan
  python src/collect_releases.py --budget 80
"""
import argparse
from datetime import date

import pandas as pd

from build_articles import fetch_one
from common import article_id, canonical_url, domain, parse_date
from config import END, REFINERIES, START
from serpapi_client import BudgetExceeded, SerpApi, date_range_tbs
from settings import PROCESSED_DIR, RAW_DIR

REFINERY_SITES = {
    "richmond": "richmond.chevron.com",
    "el_segundo": "elsegundo.chevron.com",
    "pasadena": "pasadena.chevron.com",
    "pascagoula": "pascagoula.chevron.com",
    "salt_lake": "saltlakecity.chevron.com",
}
CHANNELS = (
    [{"channel": "refinery_site", "refinery": r, "q": f"site:{s}"} for r, s in REFINERY_SITES.items()]
    + [{"channel": "corporate_newsroom", "refinery": "*", "q": f'site:chevron.com/newsroom "{c["city"]}"'}
       for c in REFINERIES.values()]
    + [{"channel": "business_wire", "refinery": "*", "q": "site:businesswire.com Chevron refinery"},
       {"channel": "owned_local_news", "refinery": "richmond", "q": "site:richmondstandard.com Chevron"}]
)


def quarters():
    s, e = date.fromisoformat(START), date.fromisoformat(END)
    out, y = [], s.year
    for qs in (1, 4, 7, 10):
        first = date(y, qs, 1)
        last = date(y, qs + 2, 30 if qs + 2 in (6, 9, 11) else 31)
        if first <= e and last >= s:
            out.append((max(first, s), min(last, e)))
    return out


def refineries_named(text: str) -> list[str]:
    t = text.lower()
    return [r for r, c in REFINERIES.items() if any(k in t for k in c["must_any"])]


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--pages", type=int, default=2)
    p.add_argument("--budget", type=int, default=80)
    p.add_argument("--plan", action="store_true")
    args = p.parse_args()
    print(f"{len(CHANNELS)} channel queries x {len(quarters())} quarters = "
          f"{len(CHANNELS) * len(quarters())} searches on page 1 (up to x{args.pages} with more pages)")
    if args.plan:
        return

    api, rows = SerpApi(args.budget), []
    try:
        for ch in CHANNELS:
            for first, last in quarters():
                n = 0
                for page in range(args.pages):
                    data = api.search(engine="google", q=ch["q"], tbs=date_range_tbs(first, last), start=page * 10)
                    res = data.get("organic_results", [])
                    for r in res:
                        rows.append({**ch, "url": r.get("link"), "title": r.get("title", ""),
                                     "snippet": r.get("snippet", ""), "search_date": parse_date(r.get("date"))})
                    n += len(res)
                    if len(res) < 10:
                        break
                print(f"{ch['channel']:18} {ch['q'][:55]:55} {first:%Y-%m}: {n}")
    except BudgetExceeded as e:
        print(f"Stopped early: {e}")
    print(f"Paid searches used: {api.used}")

    df = pd.DataFrame(rows).dropna(subset=["url"])
    df = df[~df["url"].str.contains(r"/search|/tag/|/category/|/page/\d|/author/", regex=True)]
    df["release_id"] = df["url"].map(article_id)
    df = df.drop_duplicates("release_id")
    print(f"Unique pages: {len(df)}. Fetching texts (cached)...")

    texts = [fetch_one(rid, url) for rid, url in zip(df["release_id"], df["url"])]
    t = pd.DataFrame(texts)[["article_id", "body", "page_date"]].rename(columns={"article_id": "release_id"})
    df = df.merge(t, on="release_id", how="left")
    df["body"] = df["body"].fillna("")
    df["published_at"] = [parse_date(pd_) or sd or "" for pd_, sd in zip(df["page_date"], df["search_date"])]
    df = df[df["published_at"].between(START, END)]

    # link to refineries: refinery site -> that refinery; otherwise refineries named in the text
    links = []
    for r in df.itertuples():
        named = refineries_named(f"{r.title} {r.snippet} {r.body}")
        refs = [r.refinery] if r.refinery != "*" else (named or ["corporate"])
        links += [{"release_id": r.release_id, "refinery_id": x} for x in refs]
    links = pd.DataFrame(links).drop_duplicates()

    df["domain"] = df["url"].map(domain)
    df["has_text"] = df["body"].str.len() > 200
    meta = df[["release_id", "published_at", "channel", "domain", "title", "url", "has_text"]]
    out = links.merge(meta, on="release_id")
    out.to_csv(PROCESSED_DIR / "company_releases.csv", index=False)
    # all releases: full text where available, otherwise the search snippet (used for topics)
    df[["release_id", "body", "snippet"]].to_csv(RAW_DIR / "company_release_texts.csv", index=False)

    print("\nReleases by refinery and channel:")
    print(out.groupby(["refinery_id", "channel"])["release_id"].nunique().unstack(fill_value=0).to_string())
    print(f"\nWith text: {int(df['has_text'].sum())} of {len(df)}")
    print("\nBy month:")
    out["month"] = out["published_at"].str[:7]
    print(out.groupby(["month", "refinery_id"])["release_id"].nunique().unstack(fill_value=0).to_string())


if __name__ == "__main__":
    main()
