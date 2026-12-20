"""Merge collector hits into clean tables, fetch full texts, confirm refinery links.

Input : data/raw/hits/*.csv (every collector writes the same columns)
Output:
  data/processed/refineries.csv          reference table (safe to publish)
  data/processed/articles.csv            one row per unique article: title, date, url, outlet (no text)
  data/processed/article_refineries.csv  article <-> refinery links with match status and scope
  data/processed/article_people.csv      article <-> person (found by name query / named in text)
  data/processed/people.csv              people reference table (copy of data/people.csv)
  data/raw/article_texts.csv             full texts (git-ignored: copyrighted)
  data/article_review.csv                search_match links to check by hand (all, or a random sample)

Usage:
  python src/build_articles.py              # merge + fetch missing texts (cached)
  python src/build_articles.py --no-fetch   # merge only, quick check of coverage
"""
import argparse
import json
import re
from concurrent.futures import ThreadPoolExecutor

import pandas as pd
import requests

from common import HITS_DIR, article_id, canonical_url, domain, load_people, parse_date
from config import CHEVRON_VOICE_PATTERNS, END, REFINERIES, SOURCE_TYPES, START
from settings import DATA_DIR, PROCESSED_DIR, RAW_DIR

TEXT_CACHE = RAW_DIR / "texts"
FULL_PERIOD_TYPES = {"refinery_chevron", "refinery_name", "person", "local_site"}
TEXT_CACHE.mkdir(parents=True, exist_ok=True)
REVIEW_FILE = DATA_DIR / "article_review.csv"
VOICE_RE = re.compile("|".join(CHEVRON_VOICE_PATTERNS), re.IGNORECASE)
# A statement counts as Chevron's only if the same sentence names Chevron / the company /
# the refinery / a spokesperson: "said in a statement" alone is also used by fire departments.
CHEVRON_RE = re.compile(r"chevron|the company|the refinery|spokes(?:person|man|woman)", re.IGNORECASE)
SENT_SPLIT = re.compile(r"(?<=[.!?])\s+(?=[A-Z\"'])")


# Chevron's voice can only be judged in a full text: a paywall teaser or a snippet that lacks a
# statement says nothing about the article. Shorter texts get "unknown" (empty), not False.
MIN_VOICE_TEXT = 1500


def has_chevron_statement(text: str) -> bool:
    return any(VOICE_RE.search(s) and CHEVRON_RE.search(s) for s in SENT_SPLIT.split(text or ""))
BROWSER_HEADERS = {
    "User-Agent": ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
                   "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"),
    "Accept-Language": "en-US,en;q=0.9",
}
# Prefer metadata from these sources when the same article was found several times
SOURCE_PRIORITY = {"newsapi_ai": 0, "serpapi_news": 1, "local_site_search": 2, "bing_rss": 3, "google_rss": 4}


# ---------- small helpers ----------
def title_key(title: str) -> str:
    t = re.sub(r"\s+[-|]\s+[^-|]{2,40}$", "", str(title or ""))     # drop " - Outlet name"
    return re.sub(r"\W+", " ", t.lower()).strip()


def source_type(d: str) -> str:
    for t, domains in SOURCE_TYPES.items():
        if any(d == x or d.endswith("." + x) for x in domains):
            return t
    return "independent"


def other_places(ref: str) -> list[str]:
    return [k for r, c in REFINERIES.items() if r != ref for k in c["must_any"]]


def is_local(ref: str, d: str) -> bool:
    return any(d == x or d.endswith("." + x) for x in REFINERIES[ref]["local_domains"])


# Commercial service pages that mention a refinery only as a pickup point or a sales hook
# (bus rentals, law-firm injury blogs, mold removal): not news, excluded whatever they say.
COMMERCIAL_DOMAIN_RE = re.compile(r"minibus|charterbus|busrental|bus-?rentals?|shuttle|limo|"
                                  r"attorney|lawyer|injury|lawfirm|mold|restoration|remediation|"
                                  # business directories: a Chevron gas station's address page
                                  r"mapquest|yelp|yellowpages|gasbuddy|manta\.com|chamberofcommerce", re.I)
# A Chevron-branded gas station is not the refinery: a story about a station (a robbery, a
# shooting, a price sign) with no refinery word in it is not about the refinery.
STATION_RE = re.compile(r"gas station|service station|fuel station|convenience store|truck stop|"
                        r"chevron station|at the pump", re.I)


# Posts on social platforms are a different voice (accounts, not editorial media) and carry
# no reliable publication date; YouTube comments are analysed separately.
SOCIAL_DOMAINS = {"facebook.com", "instagram.com", "tiktok.com", "x.com", "twitter.com", "threads.net",
                  "youtube.com", "youtu.be", "linkedin.com", "reddit.com", "pinterest.com", "nextdoor.com"}


def is_social(dom: str) -> bool:
    return any(dom == d or dom.endswith("." + d) for d in SOCIAL_DOMAINS)


def match_status(ref: str, title: str, snippet: str, text: str, local: bool, dom: str = "") -> str:
    """confirmed | social_post | other_refinery | homonym | not_relevant | unconfirmed.
    A refinery's own local outlet counts as the place being named.
    With a full text the decision is automatic (not_relevant if the place or Chevron/refinery
    is never mentioned); without text the link goes to manual review (unconfirmed)."""
    if is_social(dom or ""):
        return "social_post"
    if COMMERCIAL_DOMAIN_RE.search(dom or ""):
        return "not_relevant"
    cfg = REFINERIES[ref]
    head = f"{title} {snippet}".lower()
    full = f"{head} {text}".lower()
    named = any(k in full for k in cfg["must_any"])
    # a local outlet counts as naming the place only when the story is about the refinery:
    # local TV also runs national Chevron business news ("Big oil posts profits")
    has_place = named or (local and "refiner" in full)
    if any(o in title.lower() for o in other_places(ref)) and not any(k in title.lower() for k in cfg["must_any"]):
        return "other_refinery"
    strong = any(s in full for s in cfg.get("must_any_strong", []))
    if has_place and any(x in full for x in cfg["exclude"]) and not strong:
        return "homonym"
    if has_place and cfg.get("require_strong") and not local:
        # A Texas word anywhere is not enough (an LA quake story can quote a traveller "from
        # Houston"): the place must sit in the same sentence as the refinery / Chevron / Texas.
        anchors = ["refiner", "chevron"] + cfg.get("must_any_strong", [])
        place = cfg["must_any"]
        same_sentence = any(any(p_ in sent for p_ in place) and any(a in sent for a in anchors)
                            for sent in re.split(r"(?<=[.!?])\s+", full))
        if not same_sentence:
            return "homonym"
    if has_place and STATION_RE.search(full) and "refiner" not in full:
        return "not_relevant"
    if has_place and ("chevron" in full or "refiner" in full):
        return "confirmed"
    return "not_relevant" if text else "unconfirmed"


# ---------- full text ----------
def extract(html: str, url: str) -> tuple[str, str | None]:
    """Main text + publication date; falls back to plain extract() if the first pass is empty."""
    import trafilatura
    text, page_date = "", None
    try:
        doc = trafilatura.bare_extraction(html, url=url, favor_recall=True, with_metadata=True)
        if doc:
            d = doc if isinstance(doc, dict) else doc.as_dict()
            text, page_date = d.get("text") or "", d.get("date")
    except Exception:
        pass
    if len(text) <= 200:
        try:
            text = trafilatura.extract(html, url=url, favor_recall=True) or text
        except Exception:
            pass
    return text, page_date


def get_html(url: str, timeout: int = 20) -> str | None:
    try:
        r = requests.get(url, headers=BROWSER_HEADERS, timeout=timeout)
        return r.text if r.ok else None
    except requests.RequestException:
        return None


def wayback_html(url: str) -> str | None:
    """Closest Internet Archive snapshot of the page (raw HTML via the id_ form)."""
    try:
        r = requests.get("https://archive.org/wayback/available", params={"url": url}, timeout=20)
        snap = r.json().get("archived_snapshots", {}).get("closest", {})
        if not snap.get("available"):
            return None
        ts = snap["timestamp"]
        return get_html(f"https://web.archive.org/web/{ts}id_/{url}", timeout=30)
    except (requests.RequestException, ValueError, KeyError):
        return None


# Pages that are not the article: bot walls, paywalls, cookie walls, error pages
BLOCK_RE = re.compile(
    r"javascript is disabled|enable javascript|please enable js|are you a robot|verify you are (?:a )?human|"
    r"access denied|403 forbidden|subscribe to (?:continue|read)|subscription required|"
    r"already a subscriber|sign in to continue|log in to continue|this content is for subscribers|"
    r"we use cookies to|unusual traffic|captcha", re.I)


def is_real_text(body: str) -> bool:
    """A usable article body: long enough and not a bot/paywall page.
    Checks the start of the text, where these notices appear."""
    body = body or ""
    return len(body) > 200 and not BLOCK_RE.search(body[:600])


def read_cache(path):
    """Cached JSON, or None if missing or corrupted (e.g. a run interrupted mid-write)."""
    try:
        return json.loads(path.read_text())
    except (FileNotFoundError, ValueError, OSError):
        return None


def write_cache(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data))
    tmp.replace(path)          # atomic: a crash never leaves a half-written file


def fetch_one(aid: str, url: str) -> dict:
    """Never raises: a failure on one article must not stop the whole build."""
    try:
        return _fetch_one(aid, url)
    except Exception as e:
        print(f"  text fetch failed for {url[:80]}: {e.__class__.__name__}")
        return {"article_id": aid, "body": "", "page_date": None, "text_source": "none"}


def _fetch_one(aid: str, url: str) -> dict:
    """Full text of one article: publisher page first, Internet Archive as a fallback.
    Cached per article id; a cached failure is retried once via the archive."""
    cache = TEXT_CACHE / f"{aid}.json"
    out = read_cache(cache)
    if out and (is_real_text(out.get("body")) or out.get("wayback_tried")):
        return out
    if out is None:
        out = {"article_id": aid, "body": "", "page_date": None, "text_source": "none"}
        html = get_html(url)
        if html:
            out["body"], out["page_date"] = extract(html, url)
            if is_real_text(out["body"]):
                out["text_source"] = "publisher_page"
    if not is_real_text(out["body"]):
        out["wayback_tried"] = True
        html = wayback_html(url)
        if html:
            body, page_date = extract(html, url)
            if is_real_text(body):
                out.update(body=body, page_date=out["page_date"] or page_date, text_source="web_archive")
    if not is_real_text(out["body"]):
        out.update(body="", text_source="none")      # keep bot/paywall pages out of the corpus
    write_cache(cache, out)
    return out


# ---------- main ----------
def main(fetch: bool, review_n: int | None = 30):
    files = sorted(HITS_DIR.glob("*.csv"))
    if not files:
        raise SystemExit("No hits yet - run the collectors first.")
    hits = pd.concat([pd.read_csv(f, dtype=str) for f in files], ignore_index=True)
    for col in ["query_type", "person_id", "published_ts"]:
        if col not in hits:
            hits[col] = ""
    hits = hits.fillna("")
    hits = hits[hits["url"] != ""]
    print(f"Raw hits: {len(hits)} from {', '.join(f.stem for f in files)}")

    hits["canonical"] = hits["url"].map(canonical_url)
    hits["resolved"] = ~hits["canonical"].str.contains("news.google.com")
    hits["title_key"] = hits["title"].map(title_key)
    hits["priority"] = hits["found_via"].map(SOURCE_PRIORITY).fillna(9)

    # Undecodable Google links: drop when the same headline was found with a real URL
    resolved_titles = set(hits.loc[hits["resolved"], "title_key"])
    dup = (~hits["resolved"]) & hits["title_key"].isin(resolved_titles)
    hits = hits[~dup]
    print(f"Dropped {int(dup.sum())} Google RSS duplicates matched by title")

    hits["article_id"] = hits["url"].map(article_id)

    # ---- articles: one row per unique URL ----
    hits = hits.sort_values("priority")
    agg = hits.groupby("article_id").agg(
        url=("url", "first"), title=("title", "first"), snippet=("snippet", "first"),
        source_name=("source_name", "first"), body=("body", lambda s: max(s, key=len)),
        published_at=("published_at", lambda s: min([d for d in s if d] or [""])),
        published_ts=("published_ts", lambda s: min([d for d in s if d] or [""])),
        found_via=("found_via", lambda s: "|".join(sorted(set(s)))),
        query_types=("query_type", lambda s: "|".join(sorted(set(x for x in s if x)))),
        resolved=("resolved", "first"), title_key=("title_key", "first"),
    ).reset_index()
    # Volume comparisons across months must use sources that cover the whole period
    # (NewsAPI.ai free plan = last 30 days only, RSS = uneven depth).
    full_period = set(hits.loc[hits["query_type"].isin(FULL_PERIOD_TYPES), "article_id"])
    agg["found_full_period"] = agg["article_id"].isin(full_period)
    agg["domain"] = agg["url"].map(domain)
    agg["source_type"] = agg["domain"].map(source_type)

    # ---- full texts ----
    texts = {aid: {"article_id": aid, "body": b, "page_date": None, "text_source": "newsapi_ai"}
             for aid, b in zip(agg["article_id"], agg["body"]) if is_real_text(b)}
    todo = agg[agg["resolved"] & ~agg["article_id"].isin(texts)]
    if fetch and len(todo):
        print(f"Fetching {len(todo)} article pages (cached between runs)...")
        with ThreadPoolExecutor(max_workers=8) as pool:
            for res in pool.map(lambda r: fetch_one(r[0], r[1]), zip(todo["article_id"], todo["url"])):
                texts[res["article_id"]] = res
    tdf = pd.DataFrame(texts.values()).reindex(columns=["article_id", "body", "page_date", "text_source"])
    agg = agg.merge(tdf, on="article_id", how="left", suffixes=("", "_t"))
    agg["text"] = [b if is_real_text(b) else "" for b in agg["body_t"].fillna("")]
    agg["has_text"] = agg["text"].str.len() > 0
    # fill missing dates from the page metadata
    agg["published_at"] = [p or parse_date(d) or "" for p, d in zip(agg["published_at"], agg["page_date"])]
    agg["text_len"] = agg["text"].str.len()
    agg["voice_measurable"] = agg["text_len"] >= MIN_VOICE_TEXT
    agg["chevron_voice"] = agg["text"].map(has_chevron_statement).astype("boolean").where(agg["voice_measurable"])

    # period filter (rows with no date at all are kept and flagged)
    in_period = agg["published_at"].between(START, END) | (agg["published_at"] == "")
    agg = agg[in_period].copy()
    agg["date_missing"] = agg["published_at"] == ""

    # reprints: same headline at several URLs -> first by date is the original
    agg = agg.sort_values(["title_key", "published_at"])
    agg["is_reprint"] = agg.duplicated("title_key") & (agg["title_key"] != "")

    # ---- article <-> refinery links ----
    direct = hits[hits["refinery"] != "*"][["article_id", "refinery"]].drop_duplicates().assign(direct=True)
    # hits not tied to one refinery (e.g. CEO name queries) -> candidate link to every refinery
    star = hits[hits["refinery"] == "*"][["article_id"]].drop_duplicates()
    star = star.merge(pd.DataFrame({"refinery": list(REFINERIES)}), how="cross").assign(direct=False)
    links = pd.concat([direct, star]).sort_values("direct", ascending=False).drop_duplicates(["article_id", "refinery"])
    links = links[links["article_id"].isin(agg["article_id"])].merge(
        agg[["article_id", "title", "snippet", "text", "domain"]], on="article_id")
    links["scope"] = ["local" if is_local(r, d) else "non_local" for r, d in zip(links["refinery"], links["domain"])]
    links["match_status"] = [match_status(r, t, s, x, sc == "local", d) for r, t, s, x, sc, d in
                             zip(links["refinery"], links["title"], links["snippet"], links["text"],
                                 links["scope"], links["domain"])]
    # candidate links from "*" queries survive only when the refinery is actually mentioned
    links = links[links["direct"] | (links["match_status"] == "confirmed")]

    # No text and no place name in title/snippet, but Google returned the article for a query
    # that names the refinery in quotes -> probable match. Counted in volume (flagged),
    # never in sentiment. Its precision is measured on a random sample (see below).
    search_types = {"refinery_name", "refinery_chevron", "local_site"}
    qtypes = hits[hits["refinery"] != "*"].groupby(["article_id", "refinery"])["query_type"].agg(set)
    links["match_status"] = [
        "search_match" if st == "unconfirmed" and qtypes.get((a, r), set()) & search_types else st
        for a, r, st in zip(links["article_id"], links["refinery"], links["match_status"])]

    # manual decisions: a random sample of search_match links to measure their precision
    review_cols = ["article_id", "refinery", "decision", "published_at", "domain", "title", "snippet",
                   "query_types", "url", "sampled"]
    rv = pd.read_csv(REVIEW_FILE, dtype=str).fillna("") if REVIEW_FILE.exists() else pd.DataFrame(columns=review_cols)
    if "sampled" not in rv.columns:      # file from an older version: keep only decisions already made
        rv = rv[rv["decision"].str.strip() != ""].assign(sampled="1")
    dec = dict(zip(zip(rv["article_id"], rv["refinery"]), rv["decision"].str.strip().str.lower()))
    links["match_status"] = [("confirmed_manual" if dec.get((a, r)) == "yes" else
                              "rejected_manual" if dec.get((a, r)) == "no" else s)
                             for a, r, s in zip(links["article_id"], links["refinery"], links["match_status"])]
    already = set(zip(rv["article_id"], rv["refinery"]))
    not_in_sample = pd.Series([(a, r) not in already for a, r in zip(links["article_id"], links["refinery"])],
                              index=links.index)
    pool = links[(links["match_status"] == "search_match") & not_in_sample]
    need = len(pool) if review_n is None else max(0, review_n - len(rv))
    sample = pool[["article_id", "refinery"]].sample(min(need, len(pool)), random_state=42).merge(
        agg[["article_id", "published_at", "domain", "title", "snippet", "query_types", "url"]], on="article_id")
    review = pd.concat([rv, sample.assign(decision="", sampled="1")]).reindex(columns=review_cols).fillna("")
    review.to_csv(REVIEW_FILE, index=False)
    done = review[review["decision"].str.strip() != ""]
    if len(done):
        precision = (done["decision"].str.strip().str.lower() == "yes").mean()
        print(f"\nsearch_match precision on the checked sample: {precision:.0%} ({len(done)} checked)")

    # ---- article <-> people ----
    people = load_people()
    found_by_query = hits[hits["person_id"] != ""][["article_id", "person_id"]].drop_duplicates()
    found_by_query = found_by_query[found_by_query["article_id"].isin(agg["article_id"])].assign(found_by_query=True)
    full = (agg["title"] + " " + agg["snippet"] + " " + agg["text"]).str.lower()
    named = [{"article_id": aid, "person_id": p.person_id, "named_in_article": True}
             for aid, txt in zip(agg["article_id"], full)
             for p in people.itertuples() if any(v.lower() in txt for v in p.variants)]
    ap = pd.merge(found_by_query, pd.DataFrame(named, columns=["article_id", "person_id", "named_in_article"]),
                  on=["article_id", "person_id"], how="outer")
    ap["found_by_query"] = ap["found_by_query"].astype("boolean").fillna(False).astype(bool)
    ap["named_in_article"] = ap["named_in_article"].astype("boolean").fillna(False).astype(bool)
    ap.to_csv(PROCESSED_DIR / "article_people.csv", index=False)
    people.drop(columns="variants").to_csv(PROCESSED_DIR / "people.csv", index=False)

    # ---- save ----
    pd.DataFrame([{"refinery_id": k, **{c: v[c] for c in ["name", "city", "state", "region", "lat", "lon"]}}
                  for k, v in REFINERIES.items()]).to_csv(PROCESSED_DIR / "refineries.csv", index=False)
    art_cols = ["article_id", "published_at", "published_ts", "date_missing", "title", "url", "domain", "source_name",
                "source_type", "found_via", "query_types", "found_full_period", "resolved", "has_text", "text_len",
                "voice_measurable",
                "chevron_voice", "is_reprint"]
    agg[art_cols].to_csv(PROCESSED_DIR / "articles.csv", index=False)
    links.rename(columns={"refinery": "refinery_id"})[["article_id", "refinery_id", "match_status", "scope"]] \
        .to_csv(PROCESSED_DIR / "article_refineries.csv", index=False)
    agg[agg["has_text"]][["article_id", "text", "text_source"]].rename(columns={"text": "body"}) \
        .to_csv(RAW_DIR / "article_texts.csv", index=False)
    agg[["article_id", "title", "snippet"]].to_csv(RAW_DIR / "article_snippets.csv", index=False)

    # ---- coverage report ----
    probable = links[links["match_status"] == "search_match"].groupby("refinery")["article_id"].nunique()
    ok = links[links["match_status"].isin(["confirmed", "confirmed_manual"])].merge(
        agg[["article_id", "has_text", "is_reprint", "published_at"]], on="article_id")
    print("\nCoverage by refinery (confirmed links):")
    print(ok.groupby("refinery").agg(articles=("article_id", "nunique"),
                                     with_text=("has_text", "sum"),
                                     reprints=("is_reprint", "sum"),
                                     local=("scope", lambda s: (s == "local").sum()))
          .join(probable.rename("search_match_extra")).fillna(0).astype(int).to_string())
    print("\nMatch status of all links:")
    print(links.groupby(["refinery", "match_status"]).size().unstack(fill_value=0).to_string())
    ok["month"] = ok["published_at"].str[:7]
    ok = ok.merge(agg[["article_id", "found_full_period"]], on="article_id")
    print("\nConfirmed articles by month (all sources):")
    print(ok.groupby(["month", "refinery"])["article_id"].nunique().unstack(fill_value=0).to_string())
    print("\nConfirmed articles by month, full-period sources only (use for volume trends):")
    print(ok[ok["found_full_period"]].groupby(["month", "refinery"])["article_id"].nunique()
          .unstack(fill_value=0).to_string())
    print("\nWhere full texts came from:")
    print(agg["text_source"].fillna("none").value_counts().to_string())

    # which query types pay off: confirmed articles found, and found ONLY by that type
    qt = hits[["article_id", "query_type"]].drop_duplicates()
    qt = qt[qt["article_id"].isin(ok["article_id"])]
    n_types = qt.groupby("article_id")["query_type"].transform("nunique")
    print("\nConfirmed articles by query type (only = found by no other query type):")
    print(qt.assign(only=n_types == 1).groupby("query_type").agg(
        articles=("article_id", "nunique"), only=("only", "sum")).to_string())
    print(f"\nArticle-person links: {len(ap)} (named in article: {int(ap['named_in_article'].sum())})")
    left = int((review["decision"].str.strip() == "").sum())
    print(f"\nSample to check by hand: {left} of {len(review)} links still need yes/no -> {REVIEW_FILE}")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--no-fetch", action="store_true", help="skip downloading article pages")
    p.add_argument("--review-sample", type=int, default=30,
                   help="how many search_match links to put in data/article_review.csv")
    p.add_argument("--review-all", action="store_true", help="put ALL search_match links up for review")
    a = p.parse_args()
    main(fetch=not a.no_fetch, review_n=None if a.review_all else a.review_sample)
