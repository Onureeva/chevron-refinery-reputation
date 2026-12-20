"""Helpers shared by collectors and the build step."""
import argparse
import hashlib
import re
from datetime import date, datetime, timedelta
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

import pandas as pd

from config import END, REFINERIES, START
from settings import RAW_DIR

HITS_DIR = RAW_DIR / "hits"          # one CSV per collector, same columns
HITS_DIR.mkdir(parents=True, exist_ok=True)

# Every collector writes rows with exactly these columns.
# refinery = refinery_id, or "*" when the query is not tied to one refinery (e.g. the CEO):
#            build_articles.py then links the article to whichever refineries it mentions.
# query_type = refinery_chevron | refinery_name | person | local_site | rss | newsapi
# published_at = date (YYYY-MM-DD); published_ts = exact UTC timestamp when the source gives one
HIT_COLUMNS = ["refinery", "found_via", "query", "query_type", "person_id", "url", "title",
               "snippet", "published_at", "published_ts", "source_name", "body"]

TRACKING_PARAMS = re.compile(r"^(utm_|fbclid|gclid|ocid|cmpid|taid|mc_)", re.I)


def refinery_arg_parser(description: str) -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(description=description)
    p.add_argument("--refineries", nargs="+", default=list(REFINERIES),
                   choices=list(REFINERIES), help="limit to some refineries (pilot run)")
    return p


def months(start: str = START, end: str = END) -> list[tuple[date, date]]:
    """[(first_day, last_day), ...] for every calendar month in the period."""
    s, e = date.fromisoformat(start), date.fromisoformat(end)
    out, cur = [], s.replace(day=1)
    while cur <= e:
        nxt = (cur.replace(day=28) + timedelta(days=4)).replace(day=1)
        out.append((max(cur, s), min(nxt - timedelta(days=1), e)))
        cur = nxt
    return out


def canonical_url(url: str) -> str:
    """Normalise a URL so the same article found by two sources gets one id."""
    if not isinstance(url, str) or not url:
        return ""
    p = urlparse(url.strip())
    host = p.netloc.lower().removeprefix("www.").removeprefix("m.").removeprefix("amp.")
    path = re.sub(r"/(amp|output-amp)/?$", "/", p.path).rstrip("/") or "/"
    query = urlencode([(k, v) for k, v in parse_qsl(p.query) if not TRACKING_PARAMS.match(k)])
    return urlunparse(("https", host, path, "", query, ""))


def article_id(url: str) -> str:
    return hashlib.md5(canonical_url(url).encode()).hexdigest()[:12]


def domain(url: str) -> str:
    return urlparse(url or "").netloc.lower().removeprefix("www.").removeprefix("m.")


def parse_date(value, reference: datetime | None = None) -> str | None:
    """Parse '2026-11-28', 'Nov 28, 2026', '3 days ago' ... -> ISO date string or None."""
    if value is None or (isinstance(value, float) and pd.isna(value)) or value == "":
        return None
    s = str(value).strip()
    m = re.match(r"(\d+)\s+(minute|hour|day|week|month)s?\s+ago", s, re.I)
    if m:
        n, unit = int(m.group(1)), m.group(2).lower()
        days = {"minute": 0, "hour": 0, "day": n, "week": 7 * n, "month": 30 * n}[unit]
        return ((reference or datetime.now()) - timedelta(days=days)).date().isoformat()
    try:
        return pd.to_datetime(s, utc=True).date().isoformat()
    except (ValueError, TypeError, OverflowError):
        return None


def load_people() -> pd.DataFrame:
    """data/people.csv: executives and refinery leaders searched by name."""
    from settings import DATA_DIR
    df = pd.read_csv(DATA_DIR / "people.csv", dtype=str).fillna("")
    df["variants"] = [[n] + [v.strip() for v in alt.split(";") if v.strip()]
                      for n, alt in zip(df["name"], df["name_variants"])]
    return df


def save_hits(rows: list[dict], name: str, default_query_type: str = "") -> pd.DataFrame:
    df = pd.DataFrame(rows, columns=HIT_COLUMNS)
    df["query_type"] = df["query_type"].fillna(default_query_type)
    df["person_id"] = df["person_id"].fillna("")
    df["published_ts"] = df["published_ts"].fillna("")
    df = df.dropna(subset=["url"]).drop_duplicates(subset=["refinery", "url", "query_type", "person_id"])
    path = HITS_DIR / f"{name}.csv"
    df.to_csv(path, index=False)
    print(f"\nSaved {len(df)} hits -> {path}")
    if len(df):
        print(df.groupby("refinery").size().to_string())
    return df
