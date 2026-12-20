"""NLP step: sentiment toward Chevron, topics, Chevron's own voice, viewer reactions.

Inputs : data/processed/articles.csv, article_refineries.csv   (from build_articles.py)
         data/raw/article_texts.csv                           (full texts)
         data/raw/comments_youtube.csv, data/youtube_review.csv
         data/processed/company_releases.csv + data/raw/company_release_texts.csv
Outputs (data/processed, no full texts - safe to publish):
         article_scores.csv   one row per confirmed article x refinery with text: sentiment,
                              business topic (fixed list) and NMF topic
         topics.csv           NMF topics with top phrases (label them in data/topic_labels.csv)
         refinery_phrases.csv / refinery_quarter_phrases.csv   distinctive TF-IDF phrases
         comment_scores.csv   one row per comment: relevance (on/off topic), sentiment, business topic
         release_scores.csv   one row per company release x refinery: business topic + tone features
The fixed business-topic list is applied with ONE zero-shot model to news, comments and releases,
so the three voices can be compared on the same axes (radar charts).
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
TOPIC_MODEL = "facebook/bart-large-mnli"                                # zero-shot business topics

# Fixed business topics: the same axes for news, viewer comments and company releases
BUSINESS_TOPICS = {
    "safety_incidents": "a safety incident such as a fire, explosion, flaring, leak or chemical release",
    "air_health": "air pollution, emissions, odors or health risks for residents",
    "regulation_politics": "regulation, permits, taxes, lawsuits, elections or politics",
    "jobs_workers": "jobs, workers, hiring, layoffs, unions or contractors",
    "fuel_prices_supply": "gasoline prices, fuel supply or refinery output",
    "community": "community investment, donations, local partnerships or neighbors",
    "business_investment": "business investment, expansion, projects, crude supply or infrastructure",
}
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

# Page furniture that trafilatura sometimes keeps: share buttons, subscriptions, cookie notes, URLs
BOILERPLATE_RE = re.compile(
    r"opens in (?:a )?new window|(?:share|post) (?:on|to) \w+|\b(?:print|email|copy link|share this)\b|"
    r"facebook|twitter|bluesky|linkedin|instagram|whatsapp|reddit|threads|"
    r"sign up for (?:our|the) \w+(?: newsletter)?|subscribe(?: now| today)?|newsletter|advertisement|"
    r"we use cookies[^.]*\.|all rights reserved|https?://\S+|www\.\S+|\b\w+\.(?:com|org|net)\b|"
    # leftover image metadata from embedded media (e.g. "file: x.jpg width: 800 height: 600 mimetype: image/jpeg")
    r"\{[^{}]*\b(?:mimetype|width)\b[^{}]*\}|"
    r"[\"']?\b(?:file|filename|width|height|mimetype|src)\b[\"']?\s*[:=]\s*[\"']?[^\s,\"'}]*[\"']?|"
    r"\bmimetype\b|\bwidth height\b|\bimage/(?:jpe?g|png|webp|gif)\b|"
    # site navigation and account menus (e.g. NBC/Telemundo station pages)
    r"\b(?:create (?:a )?profile|log ?in|log ?out|sign ?in|my dashboard|dashboard|search local|submit a tip|"
    r"skip to (?:main )?content|tv (?:listings|schedule)|contact us|privacy policy|terms of (?:use|service))\b|"
    r"\b(?:news|weather|sports|entertainment|video|videos|schedule|submit|local|traffic|politics|"
    r"investigations|business|tech|health|lifestyle|contests|newsletters?|profile|nbc|telemundo)"
    r"(?:\W+(?:news|weather|sports|entertainment|video|videos|schedule|submit|local|traffic|politics|"
    r"investigations|business|tech|health|lifestyle|contests|newsletters?|profile|nbc|telemundo)){3,}\b", re.I)


def clean_text(text: str) -> str:
    return re.sub(r"\s{2,}", " ", BOILERPLATE_RE.sub(" ", text or ""))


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


def business_topics(texts) -> pd.DataFrame:
    """Zero-shot classification into BUSINESS_TOPICS: top topic + score for every topic."""
    from transformers import pipeline
    zsc = pipeline("zero-shot-classification", model=TOPIC_MODEL, device=device())
    labels = list(BUSINESS_TOPICS.values())
    inv = {v: k for k, v in BUSINESS_TOPICS.items()}
    rows = []
    for o in zsc(list(texts), candidate_labels=labels, hypothesis_template="This text is about {}.",
                 multi_label=False, batch_size=16):
        row = {f"bt_{inv[l]}": sc for l, sc in zip(o["labels"], o["scores"])}
        row["business_topic"] = inv[o["labels"][0]]
        row["business_topic_score"] = o["scores"][0]
        rows.append(row)
    return pd.DataFrame(rows)


def focus_sentences(body: str, refinery: str) -> list[str]:
    keys = ["chevron", "refiner"] + REFINERIES[refinery]["must_any"]
    return [s for s in SENT_SPLIT.split(clean_text(body)) if any(k in s.lower() for k in keys)]


def focus_text(title: str, body: str, refinery: str, max_sents: int = 8) -> tuple[str, int]:
    """Title + sentences that mention Chevron, the refinery or its city:
    the score then reflects how the refinery is portrayed, not the whole page
    (side bars, related stories and share buttons are left out)."""
    sents = focus_sentences(body, refinery)
    return (f"{title}. " + " ".join(sents[:max_sents]))[:2000 if max_sents <= 8 else 6000], len(sents)


def dedupe_phrases(phrases, n: int) -> list[str]:
    """Drop a phrase that is part of a longer phrase already chosen ('los', 'angeles' -> 'los angeles')."""
    out = []
    for ph in phrases:
        if any(ph in kept or kept in ph for kept in out):
            if any(kept in ph and kept != ph for kept in out):
                out = [k for k in out if k not in ph] + [ph]
            continue
        out.append(ph)
        if len(out) == n:
            break
    return out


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
        "top_phrases": [", ".join(dedupe_phrases(terms[row.argsort()[::-1][:40]], 10)) for row in model.components_],
        "n_articles": np.bincount(W.argmax(axis=1), minlength=k),
    })
    return topics, W.argmax(axis=1), W.max(axis=1)


def distinctive_phrases(docs: pd.DataFrame, group_col: str, top_n: int = 15) -> pd.DataFrame:
    """TF-IDF over one combined document per group (refinery, or refinery x quarter):
    phrases used far more about this group than about the others."""
    from sklearn.feature_extraction.text import ENGLISH_STOP_WORDS, TfidfVectorizer
    grouped = docs.groupby(group_col)["doc"].apply(" ".join)
    # a phrase used about most groups is not distinctive of any of them
    vec = TfidfVectorizer(stop_words=list(ENGLISH_STOP_WORDS.union(EXTRA_STOP)), ngram_range=(2, 3),
                          min_df=1, max_df=0.6 if len(grouped) >= 3 else 1.0, sublinear_tf=True, token_pattern=r"(?u)\b[a-zA-Z][a-zA-Z-]{2,}\b")
    X = vec.fit_transform(grouped.values)
    terms = np.array(vec.get_feature_names_out())
    rows = []
    for i, g in enumerate(grouped.index):
        row = X[i].toarray().ravel()
        order = [j for j in row.argsort()[::-1][:top_n * 4] if row[j] > 0]
        best = dedupe_phrases([terms[j] for j in order], top_n)
        score = {terms[j]: row[j] for j in order}
        for rank, ph in enumerate(best, 1):
            rows.append({group_col: g, "rank": rank, "phrase": ph, "tfidf": round(float(score[ph]), 4)})
    return pd.DataFrame(rows)


def carry_labels(topics: pd.DataFrame, labels_file) -> pd.DataFrame:
    """NMF topic numbers are not stable between runs, so hand-written labels are carried over
    by content: a new topic inherits the label of the old topic whose top phrases overlap most
    (Jaccard >= 0.3). Unmatched topics get an empty label and need naming again."""
    topics = topics.assign(label="", topic_group="", label_check="new")
    if not labels_file.exists():
        return topics
    old = pd.read_csv(labels_file).fillna("")
    if "label" not in old or "top_phrases" not in old:
        return topics
    phrases = lambda x: {p.strip() for p in str(x).split(",") if p.strip()}
    for i, row in topics.iterrows():
        new_p = phrases(row["top_phrases"])
        best, best_j = None, 0.0
        for _, o in old.iterrows():
            j = len(new_p & phrases(o["top_phrases"])) / max(len(new_p | phrases(o["top_phrases"])), 1)
            if j > best_j:
                best, best_j = o, j
        if best is not None and best_j >= 0.3 and best["label"]:
            topics.at[i, "label"] = best["label"]
            topics.at[i, "topic_group"] = best.get("topic_group", "") or best["label"]
            topics.at[i, "label_check"] = f"carried (overlap {best_j:.2f})"
    return topics


def topics_and_phrases(df: pd.DataFrame, k_topics: int) -> pd.DataFrame:
    """TF-IDF + NMF topics and distinctive phrases, built on the refinery-focused text of
    original (non-reprint) articles. Returns article_id -> topic_id, topic_weight."""
    df = df.copy()
    df["nmf_doc"] = [focus_text(t, b, r, max_sents=25)[0]
                     for t, b, r in zip(df["title"], df["body"].fillna(""), df["refinery_id"])]
    originals = df[~df["is_reprint"].astype(bool)].drop_duplicates("article_id")
    print(f"Topics (TF-IDF + NMF on the refinery-focused text of {len(originals)} original articles)...")
    topics, tid, tw = nmf_topics(originals["nmf_doc"], k_topics)
    labels_file = DATA_DIR / "topic_labels.csv"
    topics = carry_labels(topics, labels_file)
    keep = [c for c in ["topic_id", "n_articles", "top_phrases", "label", "topic_group", "label_check"] if c in topics]
    topics[keep].to_csv(labels_file, index=False)
    if (topics["label"].fillna("") == "").any():
        print(f"Name the new or changed topics in {labels_file} (columns label, topic_group).")
    topics.to_csv(PROCESSED_DIR / "topics.csv", index=False)
    pd.set_option("display.max_colwidth", 140)
    print(topics[["topic_id", "n_articles", "label", "label_check", "top_phrases"]].to_string(index=False))

    orig = originals.assign(doc=originals["nmf_doc"])
    distinctive_phrases(orig, "refinery_id").to_csv(PROCESSED_DIR / "refinery_phrases.csv", index=False)
    orig["quarter"] = orig["refinery_id"] + " " + pd.to_datetime(orig["published_at"], errors="coerce").dt.to_period("Q").astype(str)
    distinctive_phrases(orig, "quarter").to_csv(PROCESSED_DIR / "refinery_quarter_phrases.csv", index=False)
    rp = pd.read_csv(PROCESSED_DIR / "refinery_phrases.csv")
    print("\nTop distinctive phrases per refinery:")
    print(rp[rp["rank"] <= 6].groupby("refinery_id")["phrase"].apply(", ".join).to_string())
    return pd.DataFrame({"article_id": originals["article_id"].values, "topic_id": tid, "topic_weight": tw})


def load_article_texts() -> pd.DataFrame:
    art = pd.read_csv(PROCESSED_DIR / "articles.csv")
    links = pd.read_csv(PROCESSED_DIR / "article_refineries.csv")
    texts = pd.read_csv(RAW_DIR / "article_texts.csv")
    links = links[links["match_status"].isin(CONFIRMED)]
    return links.merge(texts, on="article_id").merge(
        art[["article_id", "title", "published_at", "domain", "source_type", "is_reprint"]], on="article_id")


def topics_only(k_topics: int):
    """Recompute NMF topics and phrases without re-running the sentiment / zero-shot models."""
    df = load_article_texts()
    new = topics_and_phrases(df, k_topics)
    scores_file = PROCESSED_DIR / "article_scores.csv"
    if scores_file.exists():
        sc = pd.read_csv(scores_file).drop(columns=["topic_id", "topic_weight"], errors="ignore")
        sc.merge(new, on="article_id", how="left").to_csv(scores_file, index=False)
        print(f"Updated topic_id in {scores_file}")


# ---------- articles ----------
def analyze_articles(k_topics: int) -> pd.DataFrame:
    df = load_article_texts()
    n_links = len(pd.read_csv(PROCESSED_DIR / "article_refineries.csv").query("match_status in @CONFIRMED"))
    print(f"Confirmed article-refinery links: {n_links}, with full text: {len(df)}")
    if df.empty:
        raise SystemExit("No confirmed articles with text yet.")

    ft = [focus_text(t, b, r) for t, b, r in zip(df["title"], df["body"].fillna(""), df["refinery_id"])]
    df["focus_text"] = [f for f, _ in ft]
    df["n_focus_sentences"] = [n for _, n in ft]

    print("Sentiment toward Chevron...")
    df = pd.concat([df.reset_index(drop=True), sentiment(df["focus_text"])], axis=1)

    print("Business topics (zero-shot, fixed list)...")
    df = pd.concat([df.reset_index(drop=True), business_topics(df["focus_text"])], axis=1)

    df = df.merge(topics_and_phrases(df, k_topics), on="article_id", how="left")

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
                "business_topic", "business_topic_score", "topic_id", "topic_weight"] + \
               [f"bt_{k}" for k in BUSINESS_TOPICS]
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
    if not frames:
        print("No comments found, skipping.")
        return None
    c = pd.concat(frames, ignore_index=True)
    c["text"] = c["text"].fillna("").astype(str)
    c["relevance"] = np.where(c["text"].str.contains(ON_TOPIC_RE), "on_topic", "off_topic")
    print(f"Comments: {len(c)}, on topic: {(c['relevance'] == 'on_topic').sum()}")
    c = pd.concat([c.reset_index(drop=True), sentiment(c["text"].str[:1000])], axis=1)
    on_idx = c.index[c["relevance"] == "on_topic"]
    if len(on_idx):
        print("Business topics for on-topic comments...")
        bt = business_topics(c.loc[on_idx, "text"].str[:1000])
        bt.index = on_idx
        c = c.join(bt)
    out_cols = ["comment_id", "platform", "video_id", "refinery_id", "created_at", "likes", "scope", "relevance",
                "sentiment_label", "sentiment_score", "business_topic", "business_topic_score"] + \
               [f"bt_{k}" for k in BUSINESS_TOPICS]
    out = c.rename(columns={"refinery": "refinery_id"}).reindex(columns=out_cols)
    out.to_csv(PROCESSED_DIR / "comment_scores.csv", index=False)
    on = c[c["relevance"] == "on_topic"]
    print("Mean on-topic comment sentiment by refinery:")
    print(on.groupby("refinery")["sentiment_score"].agg(["mean", "count"]).round(2).to_string())
    return c


# ---------- company releases ----------
def analyze_releases():
    meta_file, text_file = PROCESSED_DIR / "company_releases.csv", RAW_DIR / "company_release_texts.csv"
    if not (meta_file.exists() and text_file.exists()):
        print("No company releases yet (run src/collect_releases.py), skipping.")
        return None
    meta = pd.read_csv(meta_file)
    texts = pd.read_csv(text_file).fillna("")
    if "snippet" not in texts:
        texts["snippet"] = ""
    first = meta.drop_duplicates("release_id")[["release_id", "title"]].merge(texts, on="release_id", how="left").fillna("")
    if first.empty:
        return None
    # Full text when the page could be downloaded; otherwise title + search snippet.
    # Release headlines are descriptive, so the topic is still usable; tone needs full text.
    full = first["body"].str.len() > 200
    first["text_basis"] = full.map({True: "full_text", False: "title_snippet"})
    first["doc"] = first["title"] + ". " + first["body"].str[:1500].where(full, first["snippet"])
    print(f"Business topics for {len(first)} company releases "
          f"({int(full.sum())} full text, {int((~full).sum())} title + snippet)...")
    bt = business_topics(first["doc"])
    first = pd.concat([first.reset_index(drop=True), bt], axis=1)
    for k, pat in TONE_LEXICON.items():
        first[f"tone_{k}"] = first["body"].str.count(f"(?i){pat}").where(full)
    keep = ["release_id", "text_basis", "business_topic", "business_topic_score"] + \
           [f"bt_{k}" for k in BUSINESS_TOPICS] + [f"tone_{k}" for k in TONE_LEXICON]
    out = meta.merge(first[keep], on="release_id")
    out.to_csv(PROCESSED_DIR / "release_scores.csv", index=False)
    print("Company releases by refinery and business topic:")
    print(out.groupby(["refinery_id", "business_topic"]).size().unstack(fill_value=0).to_string())
    return out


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
    p.add_argument("--releases-only", action="store_true", help="re-score company releases only")
    p.add_argument("--topics-only", action="store_true", help="recompute NMF topics and phrases only (fast, CPU)")
    args = p.parse_args()
    if args.evaluate:
        evaluate()
    elif args.releases_only:
        analyze_releases()
    elif args.topics_only:
        topics_only(args.topics)
    else:
        arts = analyze_articles(args.topics)
        comments = analyze_comments()
        analyze_releases()
        write_validation_sample(arts, comments)
