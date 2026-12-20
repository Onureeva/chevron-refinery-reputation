"""Load the processed tables into SQLite, build the analytical marts (sql/marts.sql)
and export every mart as CSV for Tableau.

Usage:
    python src/build_db.py            # build data/chevron_reputation.db and data/marts/*.csv

Only processed, publishable tables are loaded: no article bodies and no comment texts.
"""
import sqlite3

import pandas as pd

from settings import DATA_DIR, PROCESSED_DIR, PROJECT_ROOT

DB_FILE = DATA_DIR / "chevron_reputation.db"
MARTS_DIR = DATA_DIR / "marts"
SQL_FILE = PROJECT_ROOT / "sql" / "marts.sql"

# table name -> csv path; optional tables are skipped with a note when missing
TABLES = {
    "refineries": PROCESSED_DIR / "refineries.csv",
    "articles": PROCESSED_DIR / "articles.csv",
    "article_refineries": PROCESSED_DIR / "article_refineries.csv",
    "article_people": PROCESSED_DIR / "article_people.csv",
    "people": PROCESSED_DIR / "people.csv",
    "article_scores": PROCESSED_DIR / "article_scores.csv",
    "comment_scores": PROCESSED_DIR / "comment_scores.csv",
    "company_releases": PROCESSED_DIR / "company_releases.csv",
    "release_scores": PROCESSED_DIR / "release_scores.csv",
    "topics": PROCESSED_DIR / "topics.csv",
    "topic_labels": DATA_DIR / "topic_labels.csv",
    "events": DATA_DIR / "events.csv",
    "event_baseline": PROCESSED_DIR / "event_baseline.csv",
    "quake_voice_drivers": PROCESSED_DIR / "quake_voice_drivers.csv",
    "quake_sentiment_timeline": PROCESSED_DIR / "quake_sentiment_timeline.csv",
    "comment_themes": PROCESSED_DIR / "comment_themes.csv",
    "quake_tone_by_subtopic": PROCESSED_DIR / "quake_tone_by_subtopic.csv",
}
BOOL_COLS = ["found_full_period", "is_reprint", "has_text", "voice_measurable", "chevron_voice", "resolved", "date_missing",
             "found_by_query", "named_in_article"]
# minimal schema so the marts still build when an optional source has not been produced yet
EMPTY = {
    "comment_scores": ["comment_id", "refinery_id", "video_id", "created_at", "scope", "relevance", "likes",
                       "sentiment_label", "sentiment_score", "business_topic"],
    "release_scores": ["release_id", "refinery_id", "business_topic"],
    "company_releases": ["release_id", "refinery_id", "published_at"],
    "topic_labels": ["topic_id", "label", "topic_group"],
    "event_baseline": ["event_id", "day", "scope", "query", "articles"],
    "quake_voice_drivers": ["driver", "value", "articles", "chevron_statement_share"],
    "quake_sentiment_timeline": ["window", "chevron_statement", "articles", "avg_sentiment"],
    "comment_themes": ["refinery", "comments"],
    "quake_tone_by_subtopic": ["label", "articles", "article_tone", "chevron_tone"],
}


def to_int_bool(s: pd.Series) -> pd.Series:
    """'True'/'False'/1/0/NaN -> 1/0 (NaN stays NaN)."""
    m = s.astype(str).str.strip().str.lower().map({"true": 1, "false": 0, "1": 1, "0": 0, "1.0": 1, "0.0": 0})
    return m.astype("Int64")


def load(con: sqlite3.Connection):
    for name, path in TABLES.items():
        if path.exists():
            df = pd.read_csv(path, dtype={"published_ts": str, "event_time_utc": str})
        elif name in EMPTY:
            print(f"  {name}: {path.name} not found, created empty")
            df = pd.DataFrame(columns=EMPTY[name])
        else:
            raise FileNotFoundError(f"{path} is missing: run build_articles.py / analyze.py first")
        for c in BOOL_COLS:
            if c in df:
                df[c] = to_int_bool(df[c])
        if name == "topic_labels" and "topic_group" not in df:
            df["topic_group"] = df.get("label")
        df.to_sql(name, con, if_exists="replace", index=False)
        print(f"  {name}: {len(df)} rows")
    con.executescript("""
        CREATE INDEX IF NOT EXISTS ix_ar ON article_refineries(article_id, refinery_id);
        CREATE INDEX IF NOT EXISTS ix_as ON article_scores(article_id, refinery_id);
        CREATE INDEX IF NOT EXISTS ix_a  ON articles(article_id);
    """)


def main():
    DB_FILE.unlink(missing_ok=True)
    MARTS_DIR.mkdir(exist_ok=True)
    con = sqlite3.connect(DB_FILE)
    print(f"Loading tables into {DB_FILE.name}...")
    load(con)
    print(f"Building marts from {SQL_FILE.relative_to(PROJECT_ROOT)}...")
    con.executescript(SQL_FILE.read_text())
    marts = [r[0] for r in con.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name LIKE 'mart_%' ORDER BY name")]
    for m in marts:
        df = pd.read_sql(f"SELECT * FROM {m}", con)
        df.to_csv(MARTS_DIR / f"{m}.csv", index=False)
        print(f"  {m}: {len(df)} rows -> data/marts/{m}.csv")
    con.close()

    sc = pd.read_csv(MARTS_DIR / "mart_refinery_scorecard.csv")
    print("\nRefinery scorecard:")
    print(sc.drop(columns=["name", "city", "state", "lat", "lon"]).to_string(index=False))


if __name__ == "__main__":
    main()
