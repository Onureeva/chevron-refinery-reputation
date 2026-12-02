"""Collect 2026 Reddit posts and comments about Chevron's refineries.

Requires a Reddit app of type "script" (https://www.reddit.com/prefs/apps) and
REDDIT_CLIENT_ID, REDDIT_CLIENT_SECRET, REDDIT_USER_AGENT (see README.md -> 'API keys').
Reddit search filters by "past year" (max ~250 results per query);
anything outside the project period (config START..END) is dropped.
Usage: python src/collect_reddit.py
"""
import hashlib
from datetime import datetime, timezone

import pandas as pd
import praw

from config import END, REFINERIES, START
from settings import RAW_DIR, get_secret

reddit = praw.Reddit(client_id=get_secret("REDDIT_CLIENT_ID"),
                     client_secret=get_secret("REDDIT_CLIENT_SECRET"),
                     user_agent=get_secret("REDDIT_USER_AGENT"))

T0 = datetime.fromisoformat(START).replace(tzinfo=timezone.utc).timestamp()
T1 = datetime.fromisoformat(END + "T23:59:59").replace(tzinfo=timezone.utc).timestamp()


def anon(a) -> str:
    """Store a hash instead of the Reddit username."""
    return hashlib.sha256(str(a).encode()).hexdigest()[:10]


def main():
    posts, comments = [], []
    for key, cfg in REFINERIES.items():
        place = cfg["must_any"][0]
        query = f'Chevron "{place}"'
        targets = [reddit.subreddit("+".join(cfg["subreddits"])), reddit.subreddit("all")]
        for sub in targets:
            for s in sub.search(query, sort="new", time_filter="year", limit=250):
                if not (T0 <= s.created_utc <= T1):
                    continue
                text = f"{s.title} {s.selftext}".lower()
                if "chevron" not in text and "refinery" not in text:
                    continue
                posts.append({"post_id": s.id, "refinery": key, "subreddit": str(s.subreddit),
                              "title": s.title, "selftext": s.selftext,
                              "link_url": None if s.is_self else s.url,   # article link -> join to news
                              "score": s.score, "num_comments": s.num_comments,
                              "created_at": datetime.fromtimestamp(s.created_utc, timezone.utc).isoformat(),
                              "permalink": "https://reddit.com" + s.permalink})
                s.comments.replace_more(limit=0)
                for c in s.comments.list():
                    comments.append({"comment_id": c.id, "post_id": s.id, "refinery": key,
                                     "author_hash": anon(c.author), "text": c.body, "likes": c.score,
                                     "is_reply": c.parent_id.startswith("t1_"),
                                     "created_at": datetime.fromtimestamp(c.created_utc, timezone.utc).isoformat()})
        print(f"{cfg['name']}: {sum(p['refinery'] == key for p in posts)} posts")

    pdf = pd.DataFrame(posts).drop_duplicates(subset=["refinery", "post_id"])
    cdf = pd.DataFrame(comments).drop_duplicates(subset=["refinery", "comment_id"])
    cdf["platform"] = "reddit"
    pdf.to_csv(RAW_DIR / "reddit_posts.csv", index=False)
    cdf.to_csv(RAW_DIR / "comments_reddit.csv", index=False)
    print(f"Posts: {len(pdf)}, comments: {len(cdf)}")


if __name__ == "__main__":
    main()
