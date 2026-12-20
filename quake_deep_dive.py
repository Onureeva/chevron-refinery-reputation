"""Deep dive into the El Segundo earthquake (E07, Nov 28 2026, 17:30:29 UTC).

Answers four questions on the earthquake coverage and comments:
  1. What share of the whole earthquake story mentioned Chevron?   (needs event_baseline.csv,
     from collect_event_baseline.py)
  2. When did Chevron's statement first appear, and how did sentiment move after it?
  3. Do viewers ask for the refinery to be moved or shut down, and how often?
  4. Why does about half of the coverage still carry no Chevron statement 12+ hours later?

Chevron's voice is measured strictly here: a sentence that matches the statement patterns
AND names Chevron / the company / the refinery / a spokesperson. The broader flag in
articles.csv also counts "said in a statement" said by anyone (fire department, USGS).
Only articles with a full text (>= 1,500 characters) can be judged: shorter texts (paywall
teasers, snippets) are "unknown" and left out of every share, never counted as "no statement".

Tone toward Chevron: the article-level sentiment mixes the event with the company (a plane
aborting its landing makes a story negative whatever it says about the refinery). So each
earthquake article also gets chevron_sentiment: the same model run on the sentences that
mention Chevron / the refinery / the company / flaring only (no headline), averaged.

Usage:
    python src/quake_deep_dive.py                    # needs transformers (as analyze.py)
    python src/quake_deep_dive.py --no-model         # skip the Chevron-sentence sentiment
Outputs (data/processed/ = publishable, data/raw/ = contains text, git-ignored):
    quake_articles.csv           one row per earthquake article with timing, voice and drivers
    quake_voice_drivers.csv      voice share by possible explanation (Q4)
    quake_sentiment_timeline.csv sentiment by hours since the first Chevron statement (Q2)
    comment_themes.csv           comment themes by refinery (Q3)
    raw/quake_statements.csv     the statement sentences, first one on top
    raw/quake_no_voice_sample.csv  no-voice articles 12h+ after the quake, to read by hand
    raw/comment_theme_examples.csv examples of each theme
"""
import argparse
import re

import numpy as np
import pandas as pd

from config import CHEVRON_VOICE_PATTERNS
from settings import DATA_DIR, PROCESSED_DIR, RAW_DIR

QUAKE = pd.Timestamp("2026-11-28T17:30:29Z")
REFINERY = "el_segundo"
QUAKE_GROUP = "El Segundo earthquake"
# The topic model can put an unrelated El Segundo page into an earthquake topic (e.g. a May 2026
# profile of a retired refinery operator). Only articles dated inside the event window count,
# plus undated ones whose title or opening text mentions the quake.
WINDOW = ("2026-11-28", "2026-12-07")
WIDE_WINDOW = ("2026-11-21", "2026-12-07")

VOICE_RE = re.compile("|".join(CHEVRON_VOICE_PATTERNS), re.I)
CHEVRON_RE = re.compile(r"chevron|the company|the refinery|spokes(?:person|man|woman)", re.I)
MIN_VOICE_TEXT = 1500
SENT_SPLIT = re.compile(r"(?<=[.!?])\s+(?=[A-Z\"'])")

# Viewer comment themes (a comment can have several)
THEMES = {
    "move_or_close": r"\b(?:move|relocat\w*|shut (?:it |them |this |the \w+ )?down|close (?:it|the (?:refinery|plant))|"
                     r"get rid|tear (?:it )?down|doesn'?t belong|shouldn'?t be (?:here|there)|"
                     r"too close|next to (?:homes|houses|schools|neighbou?rhoods)|in the middle of)\b",
    "pollution_health": r"\b(?:pollut\w*|toxic|poison\w*|cancer|asthma|smell|stink|air quality|emission\w*|breath\w*|lung\w*)\b",
    "safety_fear": r"\b(?:explo\w*|blow up|disaster|scary|scared|terrif\w*|danger\w*|catastroph\w*|bomb)\b",
    "distrust": r"\b(?:lie|lying|liars?|cover.?up|trust|pr stunt|propaganda|of course they)\b",
    "support_jobs": r"\b(?:jobs?|workers?|employ\w*|need (?:the |our )?(?:refinery|oil|gas)|thank\w*|good job|well done|professional)\b",
    "fuel_prices": r"\b(?:gas prices?|price\w*|\$\d|gallon|pump)\b",
}


ABOUT_CHEVRON_RE = re.compile(r"chevron|refiner|the company|flar(?:e|es|ing)", re.I)


def chevron_sentences(body: str) -> list[str]:
    return [s.strip()[:500] for s in SENT_SPLIT.split(body or "") if ABOUT_CHEVRON_RE.search(s)]


def add_chevron_sentiment(df: pd.DataFrame) -> pd.DataFrame:
    """Sentiment of the sentences about Chevron / the refinery, averaged per article."""
    from analyze import sentiment
    rows = [(aid, s) for aid, body in zip(df.article_id, df.body.fillna("")) for s in chevron_sentences(body)]
    if not rows:
        return df.assign(chevron_sentiment=np.nan, chevron_sentences=0)
    sent = pd.DataFrame(rows, columns=["article_id", "sentence"])
    print(f"Scoring {len(sent)} sentences about Chevron / the refinery in {sent.article_id.nunique()} articles...")
    sent["score"] = sentiment(sent.sentence)["sentiment_score"].values
    agg = sent.groupby("article_id").agg(chevron_sentiment=("score", "mean"), chevron_sentences=("score", "size"))
    return df.merge(agg, on="article_id", how="left")


def statement_sentences(body: str) -> list[str]:
    return [s.strip() for s in SENT_SPLIT.split(body or "") if VOICE_RE.search(s) and CHEVRON_RE.search(s)]


def load_quake_articles() -> pd.DataFrame:
    art = pd.read_csv(PROCESSED_DIR / "articles.csv", dtype={"published_ts": str})
    links = pd.read_csv(PROCESSED_DIR / "article_refineries.csv")
    scores = pd.read_csv(PROCESSED_DIR / "article_scores.csv")
    labels = pd.read_csv(DATA_DIR / "topic_labels.csv")
    texts = pd.read_csv(RAW_DIR / "article_texts.csv")

    ok = links[(links.refinery_id == REFINERY) & links.match_status.isin(["confirmed", "confirmed_manual"])]
    df = (art.merge(ok[["article_id", "scope"]], on="article_id")
             .merge(scores[scores.refinery_id == REFINERY][["article_id", "sentiment_score", "sentiment_label", "topic_id"]],
                    on="article_id", how="left")
             .merge(labels[["topic_id", "label", "topic_group"]], on="topic_id", how="left")
             .merge(texts[["article_id", "body"]], on="article_id", how="left"))
    df = df[df.topic_group == QUAKE_GROUP].copy()
    date = df.published_at.fillna("").str[:10]
    about_quake = (df.title.fillna("") + " " + df.body.fillna("").str[:3000]).str.contains(r"earthquake|quake", case=False)
    # dated inside the window, or plainly about the quake and undated or dated a few days early
    # (some sources carry a wrong date: Nov 27 for stories on the Nov 28 quake)
    near = date.between(WIDE_WINDOW[0], WINDOW[1]) | (date == "")
    in_window = date.between(*WINDOW) | (near & about_quake)
    misdated = in_window & ~date.between(*WINDOW) & (date != "")
    if misdated.any():
        print(f"Kept {int(misdated.sum())} earthquake articles with a date before the quake (source date errors); "
              f"they count as having no exact time.")
        df.loc[misdated, "published_ts"] = ""
    if (~in_window).any():
        print(f"Left out {int((~in_window).sum())} articles in earthquake topics dated outside "
              f"{WINDOW[0]}..{WINDOW[1]}, or undated and not about the quake:")
        print(df.loc[~in_window, ["published_at", "domain", "title"]].to_string(index=False))
    df = df[in_window].copy()
    # The link to the refinery may come only from a sidebar or a "related stories" box: an article
    # whose text never mentions Chevron or the refinery says nothing about the company.
    mentions = (df.title.fillna("") + " " + df.body.fillna("")).str.contains(r"chevron|refiner", case=False)
    if (~mentions).any():
        print(f"Left out {int((~mentions).sum())} earthquake articles whose text never mentions Chevron or the refinery.")
    df = df[mentions].copy()

    ts = df.published_ts.fillna("")
    df["has_time"] = (ts != "") & ~ts.str.endswith("T00:00:00Z")
    df["ts"] = pd.to_datetime(df.published_ts.where(df.has_time), utc=True, errors="coerce")
    df["hours_after_quake"] = (df.ts - QUAKE).dt.total_seconds() / 3600
    df.loc[df.hours_after_quake < 0, "has_time"] = False          # timezone errors: no usable time

    df["text_len"] = df.body.fillna("").str.len()
    df["measurable"] = df.text_len >= MIN_VOICE_TEXT
    df["statements"] = df.body.fillna("").map(statement_sentences)
    df["chevron_statement"] = (df.statements.str.len() > 0).astype("boolean").where(df.measurable)
    df["chevron_in_title"] = df.title.fillna("").str.contains(r"chevron|refiner", case=False)
    return df


# ---------- Q2 ----------
def first_statement_and_timeline(df: pd.DataFrame) -> pd.Timestamp | None:
    timed = df[df.has_time & df.measurable].sort_values("ts")
    with_st = timed[timed.chevron_statement.fillna(False).astype(bool)]
    if with_st.empty:
        print("Q2: no timed article carries a Chevron statement.")
        return None
    first = with_st.iloc[0]
    print(f"Q2. First article with a Chevron statement: {first.ts:%Y-%m-%d %H:%M} UTC "
          f"({first.hours_after_quake:.1f} h after the quake) | {first.domain} | {first.title}")
    for s in list(dict.fromkeys(first.statements))[:3]:
        print(f"    \"{s[:220]}\"")
    rows = [{"article_id": r.article_id, "published_ts": r.published_ts, "hours_after_quake": round(r.hours_after_quake, 2),
             "domain": r.domain, "sentence": s} for r in with_st.itertuples() for s in r.statements]
    pd.DataFrame(rows).to_csv(RAW_DIR / "quake_statements.csv", index=False)

    t0 = first.ts
    timed = timed.assign(hours_since_statement=(timed.ts - t0).dt.total_seconds() / 3600)
    bins = [-1e9, 0, 3, 6, 12, 24, 1e9]
    names = ["before statement", "0-3h", "3-6h", "6-12h", "12-24h", "24h+"]
    timed["window"] = pd.cut(timed.hours_since_statement, bins, labels=names, right=False)
    timed["chevron_statement"] = timed.chevron_statement.astype(bool)
    tl = (timed.groupby(["window", "chevron_statement"], observed=False)
               .agg(articles=("article_id", "nunique"), avg_sentiment=("sentiment_score", "mean"),
                    **({"avg_chevron_sentiment": ("chevron_sentiment", "mean")} if "chevron_sentiment" in timed else {}))
               .round(3).reset_index())
    tl.to_csv(PROCESSED_DIR / "quake_sentiment_timeline.csv", index=False)
    vals = ["articles", "avg_sentiment"] + (["avg_chevron_sentiment"] if "avg_chevron_sentiment" in tl else [])
    piv = tl.pivot(index="window", columns="chevron_statement", values=vals)
    print("\nSentiment by hours since the first statement (False = no statement in the article;"
          "\navg_sentiment = whole article, avg_chevron_sentiment = sentences about Chevron / the refinery only):")
    print(piv.to_string())
    return t0


# ---------- Q4 ----------
def voice_drivers(df: pd.DataFrame, t0: pd.Timestamp | None):
    d = df[df.measurable].copy()
    d["chevron_statement"] = d.chevron_statement.astype(bool)
    d["timing"] = np.select(
        [~d.has_time, d.ts < t0 if t0 is not None else False],
        ["no exact time", "before first statement"], "after first statement")
    d["outlet"] = d.scope.map({"local": "local outlet"}).fillna("non-local outlet")
    d["reprint"] = d.is_reprint.astype(str).str.lower().map({"true": "reprint", "false": "original"}).fillna("original")
    d["headline"] = np.where(d.chevron_in_title, "Chevron/refinery in headline", "headline about the quake")
    d["length"] = pd.cut(d.text_len, [MIN_VOICE_TEXT - 1, 4000, 1e9], labels=["medium (1.5-4k chars)", "long (>4k)"])
    d["subtopic"] = d.label

    parts = []
    for col in ["timing", "outlet", "reprint", "headline", "length", "subtopic", "source_type"]:
        g = d.groupby(col, observed=False).agg(articles=("article_id", "nunique"),
                                               chevron_statement_share=("chevron_statement", "mean"))
        parts.append(g.reset_index().rename(columns={col: "value"}).assign(driver=col))
    out = pd.concat(parts)[["driver", "value", "articles", "chevron_statement_share"]].round(3)
    out.to_csv(PROCESSED_DIR / "quake_voice_drivers.csv", index=False)
    print(f"\nQ4. Share of earthquake articles carrying a Chevron statement, by possible explanation "
          f"(overall {d.chevron_statement.mean():.0%} of {len(d)} articles with a full text; "
          f"{int((~df.measurable).sum())} without one left out):")
    print(out.to_string(index=False))

    late = d[d.has_time & (d.hours_after_quake >= 12) & ~d.chevron_statement]
    late[["published_ts", "domain", "outlet", "subtopic", "title", "url"]].sort_values("published_ts") \
        .to_csv(RAW_DIR / "quake_no_voice_sample.csv", index=False)
    print(f"\n{len(late)} articles 12h+ after the quake without a statement -> data/raw/quake_no_voice_sample.csv "
          f"(read 10-15 of them to see why)")
    df.drop(columns=["body", "statements"]).to_csv(PROCESSED_DIR / "quake_articles.csv", index=False)


# ---------- Q3 ----------
def comment_themes():
    f = RAW_DIR / "comments_youtube.csv"
    if not f.exists():
        print("\nQ3: no comments file.")
        return
    c = pd.read_csv(f)
    rv_file = DATA_DIR / "youtube_review.csv"
    if rv_file.exists():
        rv = pd.read_csv(rv_file)
        rv = rv[rv["keep"].astype(str).str.strip().str.upper().isin(["TRUE", "YES", "1"])]
        c = c.merge(rv[["refinery", "video_id"]], on=["refinery", "video_id"])
    c["text"] = c["text"].fillna("").astype(str)
    for k, p in THEMES.items():
        c[k] = c["text"].str.contains(p, case=False, regex=True)
    g = c.groupby("refinery").agg(comments=("comment_id", "nunique"), **{k: (k, "sum") for k in THEMES})
    for k in THEMES:
        g[f"{k}_share"] = (g[k] / g["comments"]).round(3)
    g.reset_index().to_csv(PROCESSED_DIR / "comment_themes.csv", index=False)
    print("\nQ3. Viewer comment themes by refinery (counts; a comment can have several themes):")
    print(g[["comments"] + list(THEMES)].to_string())
    ex = pd.concat([c[c[k]].nlargest(8, "likes").assign(theme=k) for k in THEMES])
    ex[["theme", "refinery", "likes", "text"]].to_csv(RAW_DIR / "comment_theme_examples.csv", index=False)
    print("Examples (most liked first) -> data/raw/comment_theme_examples.csv")
    for r in c[c.move_or_close].nlargest(5, "likes").itertuples():
        print(f"  [{r.refinery}, {r.likes} likes] {r.text[:200]}")


def baseline_share():
    f = PROCESSED_DIR / "event_baseline.csv"
    if not f.exists():
        print("Q1: run collect_event_baseline.py first (NewsAPI.ai counts of the whole earthquake story).")
        return
    b = pd.read_csv(f)
    w = b[b.event_id == "E07"].pivot_table(index="day", columns="scope", values="articles", aggfunc="sum")
    w.loc["total"] = w.sum()
    for col in [c for c in w.columns if c != "all_story"]:
        w[f"share_{col}"] = (w[col] / w["all_story"]).round(3)
    print("Q1. Earthquake story in NewsAPI.ai and the part that mentions Chevron / the refinery:")
    print(w.to_string())


def compare_tones(df: pd.DataFrame):
    if "chevron_sentiment" not in df:
        return
    d = df[df.chevron_sentiment.notna()]
    print(f"\nTone of the article vs tone of its sentences about Chevron ({len(d)} articles): "
          f"article {d.sentiment_score.mean():+.3f}, Chevron sentences {d.chevron_sentiment.mean():+.3f}")
    g = d.groupby("label").agg(articles=("article_id", "nunique"), article_tone=("sentiment_score", "mean"),
                               chevron_tone=("chevron_sentiment", "mean")).round(3)
    print(g.sort_values("articles", ascending=False).to_string())
    g.reset_index().to_csv(PROCESSED_DIR / "quake_tone_by_subtopic.csv", index=False)


def main():
    p = argparse.ArgumentParser()
    p.add_argument("--no-model", action="store_true", help="skip the Chevron-sentence sentiment")
    args = p.parse_args()
    baseline_share()
    df = load_quake_articles()
    if not args.no_model:
        df = add_chevron_sentiment(df)
    print(f"\nEarthquake articles (El Segundo, confirmed): {len(df)}, with exact time: {int(df.has_time.sum())}, "
          f"with a full text (judgeable): {int(df.measurable.sum())}, "
          f"with a Chevron statement: {int(df.chevron_statement.fillna(False).sum())}, "
          f"broad flag in articles.csv: {int(df.chevron_voice.astype(str).str.lower().eq('true').sum())}\n")
    compare_tones(df)
    t0 = first_statement_and_timeline(df)
    voice_drivers(df, t0)
    comment_themes()


if __name__ == "__main__":
    main()
