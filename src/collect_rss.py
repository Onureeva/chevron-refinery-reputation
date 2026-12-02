"""Free extra headlines: Google News RSS (month by month) and Bing News RSS (recent only).

Google RSS links often cannot be decoded to the real URL (e.g. from Colab); such rows
still count as headlines and are matched to other sources by title in build_articles.py.

Usage:
    python src/collect_rss.py --refineries richmond pascagoula
"""
import re
import time
from datetime import datetime, timedelta
from urllib.parse import parse_qs, quote_plus, urlparse

import feedparser
import requests

from common import months, refinery_arg_parser, save_hits
from config import REFINERIES

HEADERS = {"User-Agent": "Mozilla/5.0 (portfolio research project)"}


def decode_google(url: str) -> str:
    try:
        from googlenewsdecoder import gnewsdecoder
        res = gnewsdecoder(url, interval=1)
        if res.get("status"):
            return res["decoded_url"]
    except Exception:
        pass
    return url


def google_rss(ref: str, q: str, first, last) -> list[dict]:
    query = f"{q} after:{first.isoformat()} before:{(last + timedelta(days=1)).isoformat()}"
    url = f"https://news.google.com/rss/search?q={quote_plus(query)}&hl=en-US&gl=US&ceid=US:en"
    feed = feedparser.parse(url)
    out = []
    for e in feed.entries:
        out.append({
            "refinery": ref, "found_via": "google_rss", "query": q,
            "url": decode_google(e.link), "title": e.title.rsplit(" - ", 1)[0], "snippet": "",
            "published_at": datetime(*e.published_parsed[:3]).date().isoformat() if e.get("published_parsed") else None,
            "source_name": e.get("source", {}).get("title"), "body": "",
        })
    time.sleep(2)
    return out


def bing_rss(ref: str, q: str) -> list[dict]:
    url = f"https://www.bing.com/news/search?q={quote_plus(q)}&format=rss&setlang=en-US&cc=US"
    try:
        feed = feedparser.parse(requests.get(url, headers=HEADERS, timeout=30).content)
    except requests.RequestException:
        return []
    out = []
    for e in feed.entries:
        out.append({
            "refinery": ref, "found_via": "bing_rss", "query": q,
            "url": parse_qs(urlparse(e.link).query).get("url", [e.link])[0],
            "title": e.title, "snippet": re.sub(r"<[^>]+>", " ", e.get("summary", "")).strip(),
            "published_at": datetime(*e.published_parsed[:3]).date().isoformat() if e.get("published_parsed") else None,
            "source_name": e.get("news_source"), "body": "",
        })
    time.sleep(2)
    return out


def main():
    args = refinery_arg_parser(__doc__).parse_args()
    rows = []
    for ref in args.refineries:
        q = REFINERIES[ref]["search"]
        for first, last in months():
            got = google_rss(ref, q, first, last)
            rows += got
            print(f"{ref} {first:%Y-%m} google_rss: {len(got)}")
        got = bing_rss(ref, q)
        rows += got
        print(f"{ref} bing_rss (recent): {len(got)}")
    save_hits(rows, "rss", default_query_type="rss")


if __name__ == "__main__":
    main()
