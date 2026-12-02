"""NLP step: sentiment toward Chevron, topics, Chevron's own voice, viewer reactions.

Inputs : data/processed/articles.csv, article_refineries.csv   (from build_articles.py)
         data/raw/article_texts.csv                           (full texts)
         data/raw/comments_youtube.csv, data/youtube_review.csv (+ comments_reddit.csv if present)
Outputs (data/processed, no full texts - safe to publish):
         article_scores.csv   one row per confirmed article x refinery with text: sentiment + topic
         topics.csv           NMF topics with top phrases (label them in data/topic_labels.csv)
         comment_scores.csv   one row per comment: relevance (on/off topic) + sentiment
Outputs (data/raw, contain text):
         chevron_statements.csv, validation_sample.csv

Usage (a GPU runtime makes sentiment much faster):
    python src/analyze.py --topics 8
    python src/analyze.py --evaluate      # after labelling data/raw/validation_sample.csv
"""
import argparse
import re

import numpy as np
import pandas as pd

from config import CHEVRON_VOICE_PATTERNS, REFINERIES
from settings import DATA_DIR, PROCESSED_DIR, RAW_DIR

SENTIMENT_MODEL = "cardiffnlp/twitter-roberta-base-sentiment-latest"   # same model for media and viewers
VOICE_RE = re.compile("|".join(CHEVRON_VOICE_PATTERNS), re.IGNORECASE)
SENT_SPLIT = re.compile(r"(?<=[.!?])\s+(?=[A-Z\"'])")
CONFIRMED = {"confirmed", "confirmed_manual"}

# A comment is about Chevron / the refinery only if it touches one of these
ON_TOPIC_RE = re.compile(r"chevron|refiner|flar|smoke|fire|explo|pollut|emission|odou?r|smell|toxic|"
                         r"air quality|cancer|leak|spill|oil|gas price|plant|company|corporat", re.I)

TONE_LEXICON = {
    "reassurance": r"\b(no injur\w*|safe(?:ly|ty)?|no (?:offsite|off-site) impact|does not pose|no risk|contained|under control)\b",
    "empathy": r"\b(sorry|apologi\w*|regret|understand|concern\w*|neighbou?rs?|community)\b",
    "hedging": r"\b(may|might|could|possible|possibly|potential\w*|preliminary)\b",
    "deflection": r"\b(do(?:es)? not comment|declined to comment|no comment|does not discuss)\b",
    "accountability": r"\b(investigat\w*|take responsibility|root cause|corrective)\b",
    "pushback": r"\b(overstate\w*|inaccura\w*|disagree|significant issues|not itself a violation)\b",
}

# Words that appear everywhere and would dominate every topic
EXTRA_STOP = ["chevron", "refinery", "refineries", "said", "says", "company", "according", "year",
              "new", "like", "just", "also", "including", "news", "inc", "corp", "percent"] + \
             [w for c in REFINERIES.values() for w in c["city"].lower().split()] + \
             ["california", "texas", "mississippi", "utah", "calif", "segundo", "el"]


# ---------- models ----------
def device():
    import torch
    return 0 if torch.cuda.is_available() else -1


def sentiment(texts) -> pd.DataFrame:
    from transformers import pipeline
    clf = pipeline("text-classification", model=SENTIMENT_MODEL, tokenizer=SENTIMENT_MODEL,
                   top_k=None, truncation=True, max_length=512, device=device())
    rows = []
    for scores in clf(list(texts), batch_size=32):
        d = {s["label"].lower(): s["score"] for s in scores}
        rows.append({"p_pos": d.get("positive", 0.0), "p_neg": d.get("negative", 0.0), "p_neu": d.get("neutral", 0.0)})
    r = pd.DataFrame(rows)
    r["sentiment_label"] = r[["p_pos", "p_neg", "p_neu"]].idxmax(axis=1).str[2:].map(
        {"pos": "positive", "neg": "negative", "neu": "neutral"})
    r["sentiment_score"] = r["p_pos"] - r["p_neg"]     # -1 .. +1
    return r


def focus_text(title: str, body: str, refinery: str) -> tuple[str, int]:
    """Title + sentences that mention Chevron, the refinery or its city:
    the score then reflects how the refinery is portrayed, not the whole story."""
    keys = ["chevron", "refiner"] + REFINERIES[refinery]["must_any"]
    sents = [s for s in SENT_SPLIT.split(body) if any(k in s.lower() for k in keys)]
    return (f"{title}. " + " ".join(sents[:8]))[:2000], len(sents)


def nmf_topics(docs: pd.Series, k: int):
    from sklearn.decomposition import NMF
    from sklearn.feature_extraction.text import ENGLISH_STOP_WORDS, TfidfVectorizer
    vec = TfidfVectorizer(stop_words=list(ENGLISH_STOP_WORDS.union(EXTRA_STOP)), ngram_range=(1, 3),
                          min_df=2, max_df=0.6, token_pattern=r"(?u)\b[a-zA-Z][a-zA-Z-]{2,}\b")
    X = vec.fit_transform(docs)
    k = max(2, min(k, X.shape[0] // 5))       # small corpus -> fewer topics
    model = NMF(n_components=k, random_state=42, init="nndsvda", max_iter=500)
    W = model.fit_transform(X)
    terms = np.array(vec.get_feature_names_out())
    topics = pd.DataFrame({
        "topic_id": range(k),
        "top_phrases": [", ".join(terms[row.argsort()[::-1][:12]]) for row in model.components_],
        "n_articles": np.bincount(W.argmax(axis=1), minlength=k),
    })
    return topics, W.argmax(axis=1), W.max(axis=1)


# ---------- articles ----------
def analyze_articles(k_topics: int) -> pd.DataFrame:
    art = pd.read_csv(PROCESSED_DIR / "articles.csv")
    links = pd.read_csv(PROCESSED_DIR / "article_refineries.csv")
    texts = pd.read_csv(RAW_DIR / "article_texts.csv")
    links = links[links["match_status"].isin(CONFIRMED)]
    df = links.merge(texts, on="article_id").merge(art[["article_id", "title", "published_at", "domain",
                                                         "source_type", "is_reprint"]], on="article_id")
    print(f"Confirmed article-refinery links: {len(links)}, with full text: {len(df)}")
    if df.empty:
        raise SystemExit("No confirmed articles with text yet.")

    ft = [focus_text(t, b, r) for t, b, r in zip(df["title"], df["body"].fillna(""), df["refinery_id"])]
    df["focus_text"] = [f for f, _ in ft]
    df["n_focus_sentences"] = [n for _, n in ft]

    print("Sentiment toward Chevron...")
    df = pd.concat([df.reset_index(drop=True), sentiment(df["focus_text"])], axis=1)

    print("Topics (TF-IDF + NMF on original articles)...")
    originals = df.drop_duplicates("article_id")
    originals = originals[~originals["is_reprint"].astype(bool)]
    topics, tid, tw = nmf_topics(originals["title"] + ". " + originals["body"].fillna(""), k_topics)
    labels_file = DATA_DIR / "topic_labels.csv"
    if labels_file.exists():
        topics = topics.merge(pd.read_csv(labels_file)[["topic_id", "label"]], on="topic_id", how="left")
    else:
        topics.assign(label="").to_csv(labels_file, index=False)
        print(f"Name the topics in {labels_file} (column label), then re-run.")
    topics.to_csv(PROCESSED_DIR / "topics.csv", index=False)
    print(topics.to_string(index=False))
    df = df.merge(pd.DataFrame({"article_id": originals["article_id"].values, "topic_id": tid, "topic_weight": tw}),
                  on="article_id", how="left")

    # Chevron's own voice in the coverage
    st = []
    for aid, ref, d, dom, body in zip(df["article_id"], df["refinery_id"], df["published_at"], df["domain"], df["body"].fillna("")):
        for s in SENT_SPLIT.split(body):
            if VOICE_RE.search(s):
                row = {"article_id": aid, "refinery_id": ref, "published_at": d, "domain": dom, "sentence": s.strip()}
                row.update({f"tone_{k}": len(re.findall(p, s, re.I)) for k, p in TONE_LEXICON.items()})
                st.append(row)
    pd.DataFrame(st).drop_duplicates(["article_id", "refinery_id", "sentence"]).to_csv(RAW_DIR / "chevron_statements.csv", index=False)
    print(f"Chevron statements found: {len(st)}")

    out_cols = ["article_id", "refinery_id", "published_at", "source_type", "scope", "is_reprint",
                "n_focus_sentences", "sentiment_label", "sentiment_score", "p_pos", "p_neg", "p_neu",
                "topic_id", "topic_weight"]
    df[out_cols].to_csv(PROCESSED_DIR / "article_scores.csv", index=False)
    print("\nMean sentiment toward Chevron by refinery (-1..+1) and article count:")
    print(df.groupby("refinery_id")["sentiment_score"].agg(["mean", "count"]).round(2).to_string())
    return df


# ---------- comments ----------
def analyze_comments() -> pd.DataFrame | None:
    frames = []
    yt_file, review_file = RAW_DIR / "comments_youtube.csv", DATA_DIR / "youtube_review.csv"
    if yt_file.exists():
        c = pd.read_csv(yt_file)
        if review_file.exists():
            rv = pd.read_csv(review_file)
            rv = rv[rv["keep"].astype(str).str.strip().str.upper().isin(["TRUE", "YES", "1"])]
            c = c.merge(rv[["refinery", "video_id", "scope"]], on=["refinery", "video_id"])
        else:
            print("No youtube_review.csv yet - using all videos unreviewed")
            c["scope"] = "unreviewed"
        frames.append(c)
    rd = RAW_DIR / "comments_reddit.csv"
    if rd.exists():
        frames.append(pd.read_csv(rd).assign(scope="reddit", video_id=None))
    if not frames:
        print("No comments found, skipping.")
        return None
    c = pd.concat(frames, ignore_index=True)
    c["text"] = c["text"].fillna("").astype(str)
    c["relevance"] = np.where(c["text"].str.contains(ON_TOPIC_RE), "on_topic", "off_topic")
    print(f"Comments: {len(c)}, on topic: {(c['relevance'] == 'on_topic').sum()}")
    c = pd.concat([c.reset_index(drop=True), sentiment(c["text"].str[:1000])], axis=1)
    out = c.rename(columns={"refinery": "refinery_id"})[
        ["comment_id", "platform", "video_id", "refinery_id", "created_at", "likes", "scope", "relevance",
         "sentiment_label", "sentiment_score"]]
    out.to_csv(PROCESSED_DIR / "comment_scores.csv", index=False)
    on = c[c["relevance"] == "on_topic"]
    print("Mean on-topic comment sentiment by refinery:")
    print(on.groupby("refinery")["sentiment_score"].agg(["mean", "count"]).round(2).to_string())
    return c


# ---------- validation ----------
def write_validation_sample(arts: pd.DataFrame, comments: pd.DataFrame | None, n=60):
    a = arts.sample(min(n, len(arts)), random_state=42).assign(kind="article")[
        ["kind", "article_id", "refinery_id", "focus_text", "sentiment_label"]].rename(columns={"article_id": "id", "focus_text": "text"})
    parts = [a]
    if comments is not None and len(comments):
        on = comments[comments["relevance"] == "on_topic"]
        parts.append(on.sample(min(n, len(on)), random_state=42).assign(kind="comment")[
            ["kind", "comment_id", "refinery", "text", "sentiment_label"]].rename(
            columns={"comment_id": "id", "refinery": "refinery_id"}))
    pd.concat(parts).assign(manual_label="").to_csv(RAW_DIR / "validation_sample.csv", index=False)
    print(f"Validation sample -> {RAW_DIR / 'validation_sample.csv'} (fill manual_label: positive/neutral/negative)")


def evaluate():
    from sklearn.metrics import classification_report
    v = pd.read_csv(RAW_DIR / "validation_sample.csv").dropna(subset=["manual_label"])
    v = v[v["manual_label"].str.strip() != ""]
    for kind, g in v.groupby("kind"):
        print(f"\n== {kind}: {len(g)} labelled")
        print(classification_report(g["manual_label"].str.strip().str.lower(), g["sentiment_label"], zero_division=0))


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--topics", type=int, default=8, help="number of NMF topics")
    p.add_argument("--evaluate", action="store_true")
    args = p.parse_args()
    if args.evaluate:
        evaluate()
    else:
        arts = analyze_articles(args.topics)
        comments = analyze_comments()
        write_validation_sample(arts, comments)
