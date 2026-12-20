"""Manual check of the two NLP models: sentiment (RoBERTa) and business topics (BART zero-shot).

The reader sees the same text the models saw (headline + sentences about the refinery for
articles, the comment itself for comments) and gives a sentiment and a business topic. The
models' answers are hidden while labelling. The sample is stratified by the predicted
sentiment, so negative, neutral and positive cases are all present; per-class precision /
recall / F1 and macro F1 are reported (accuracy on a stratified sample is shown but is not
the accuracy on all texts).

Usage:
    python src/validate_models.py --sample        # 45 articles + 30 comments -> data/model_validation.csv
    # label in the notebook:
    #   import sys; sys.path.insert(0, 'src'); import review_tool; review_tool.run_models()
    python src/validate_models.py                 # report -> data/processed/model_validation_summary.csv
"""
import argparse

import pandas as pd

from analyze import BUSINESS_TOPICS, focus_text
from settings import DATA_DIR, PROCESSED_DIR, RAW_DIR

SAMPLE_FILE = DATA_DIR / "model_validation.csv"
SENTIMENTS = ["negative", "neutral", "positive"]
TOPICS = list(BUSINESS_TOPICS)


def stratified(df: pd.DataFrame, n: int, seed: int) -> pd.DataFrame:
    per = max(1, n // 3)
    parts = [g.sample(min(per, len(g)), random_state=seed) for _, g in df.groupby("sentiment_label")]
    s = pd.concat(parts)
    rest = df.drop(s.index)
    if len(s) < n and len(rest):
        s = pd.concat([s, rest.sample(min(n - len(s), len(rest)), random_state=seed)])
    return s


def draw(n_articles: int = 45, n_comments: int = 30, seed: int = 7):
    if SAMPLE_FILE.exists():
        old = pd.read_csv(SAMPLE_FILE, dtype=str).fillna("")
        if (old["manual_sentiment"] != "").any():
            raise SystemExit(f"{SAMPLE_FILE} already has labels; delete it to draw a new sample.")
    sc = pd.read_csv(PROCESSED_DIR / "article_scores.csv")
    art = pd.read_csv(PROCESSED_DIR / "articles.csv", usecols=["article_id", "title", "is_reprint", "domain"])
    txt = pd.read_csv(RAW_DIR / "article_texts.csv", usecols=["article_id", "body"])
    a = sc.merge(art, on="article_id").merge(txt, on="article_id")
    a = a[a["is_reprint"].astype(str).str.lower() != "true"]
    a = stratified(a, n_articles, seed)
    a["text"] = [focus_text(t, b, r)[0] for t, b, r in zip(a.title.fillna(""), a.body.fillna(""), a.refinery_id)]
    a = a.assign(kind="article", id=a.article_id)

    parts = [a[["kind", "id", "refinery_id", "domain", "text", "sentiment_label", "business_topic"]]]
    cs = PROCESSED_DIR / "comment_scores.csv"
    if cs.exists():
        c = pd.read_csv(cs)
        raw = pd.read_csv(RAW_DIR / "comments_youtube.csv", usecols=["comment_id", "text"])
        c = c[c["relevance"] == "on_topic"].merge(raw, on="comment_id")
        if len(c):
            c = stratified(c, n_comments, seed).assign(kind="comment", id=lambda d: d.comment_id, domain="youtube")
            parts.append(c[["kind", "id", "refinery_id", "domain", "text", "sentiment_label", "business_topic"]])
    s = pd.concat(parts).sample(frac=1, random_state=seed)
    s = s.assign(manual_sentiment="", manual_topic="")
    s.to_csv(SAMPLE_FILE, index=False)
    print(f"Sample -> {SAMPLE_FILE}: " + ", ".join(f"{k} {v}" for k, v in s["kind"].value_counts().items()))


def report():
    from sklearn.metrics import accuracy_score, classification_report, confusion_matrix, f1_score
    v = pd.read_csv(SAMPLE_FILE, dtype=str).fillna("")
    rows = []
    for task, pred, man, labels in [("sentiment", "sentiment_label", "manual_sentiment", SENTIMENTS),
                                    ("business_topic", "business_topic", "manual_topic", TOPICS)]:
        for kind, g in v.groupby("kind"):
            g = g[g[man].isin(labels)]
            if g.empty:
                continue
            y, p = g[man], g[pred]
            print(f"\n=== {task} | {kind}s: {len(g)} labelled ===")
            print(classification_report(y, p, labels=labels, zero_division=0))
            cm = pd.DataFrame(confusion_matrix(y, p, labels=labels), index=[f"true {l}" for l in labels],
                              columns=[f"pred {l}" for l in labels])
            print(cm.loc[(cm.sum(axis=1) > 0), (cm.sum(axis=0) > 0)].to_string())
            rows.append({"task": task, "kind": kind, "labelled": len(g),
                         "accuracy": round(accuracy_score(y, p), 3),
                         "macro_f1": round(f1_score(y, p, labels=sorted(set(y) | set(p)), average="macro", zero_division=0), 3)})
    if not rows:
        raise SystemExit("No labels yet: run review_tool.run_models() in the notebook.")
    out = pd.DataFrame(rows)
    out.to_csv(PROCESSED_DIR / "model_validation_summary.csv", index=False)
    print("\nSummary (sample stratified by predicted sentiment: accuracy is for the sample, macro F1 is the fairer figure):")
    print(out.to_string(index=False))


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--sample", action="store_true")
    a = p.parse_args()
    draw() if a.sample else report()


if __name__ == "__main__":
    main()
