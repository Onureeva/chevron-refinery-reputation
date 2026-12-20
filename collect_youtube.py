"""YouTube videos and public comments about the refineries, month by month.

Requires YOUTUBE_API_KEY. Daily quota is 10,000 units: one search = 100 units,
one comment page = 1 unit. 5 refineries x 11 months = 55 searches = 5,500 units.

After a run, review data/youtube_review.csv: new videos are added with an empty `keep`
column. Fill keep (TRUE/FALSE) and scope (local / national_us / international / creator).
Decisions you already made are preserved between runs.

Usage:
    python src/collect_youtube.py --refineries richmond pascagoula
"""
import hashlib

import pandas as pd
from googleapiclient.discovery import build

from common import months, refinery_arg_parser
from config import REFINERIES
from settings import DATA_DIR, RAW_DIR, get_secret

MAX_VIDEOS_PER_SEARCH = 10
MAX_COMMENT_PAGES = 5            # up to 500 comments per video
REVIEW_FILE = DATA_DIR / "youtube_review.csv"   # committed to git: manual relevance decisions


def anon(name: str) -> str:
    """Store a hash instead of the author's display name."""
    return hashlib.sha256((name or "").encode()).hexdigest()[:10]


def find_videos(yt, q: str, first, last) -> list[dict]:
    res = yt.search().list(q=q, part="snippet", type="video", order="relevance",
                           publishedAfter=f"{first.isoformat()}T00:00:00Z",
                           publishedBefore=f"{last.isoformat()}T23:59:59Z",
                           regionCode="US", relevanceLanguage="en",
                           maxResults=MAX_VIDEOS_PER_SEARCH).execute()
    return [{"video_id": i["id"]["videoId"],
             "video_title": i["snippet"]["title"],
             "channel": i["snippet"]["channelTitle"],
             "video_published_at": i["snippet"]["publishedAt"]} for i in res.get("items", [])]


def get_comments(yt, video_id: str) -> list[dict]:
    out, token = [], None
    for _ in range(MAX_COMMENT_PAGES):
        try:
            res = yt.commentThreads().list(part="snippet,replies", videoId=video_id, maxResults=100,
                                           textFormat="plainText", pageToken=token).execute()
        except Exception as e:          # comments disabled, video removed, etc.
            print(f"    {video_id}: {e.__class__.__name__}")
            break
        for th in res.get("items", []):
            top = th["snippet"]["topLevelComment"]
            items = [(top, False)] + [(r, True) for r in th.get("replies", {}).get("comments", [])]
            for c, is_reply in items:
                s = c["snippet"]
                out.append({"comment_id": c["id"], "video_id": video_id, "is_reply": is_reply,
                            "author_hash": anon(s.get("authorDisplayName")),
                            "text": s["textDisplay"], "likes": s.get("likeCount", 0),
                            "created_at": s["publishedAt"]})
        token = res.get("nextPageToken")
        if not token:
            break
    return out


def update_review_file(vdf: pd.DataFrame):
    cols = ["refinery", "video_id", "keep", "scope", "note", "channel", "video_published_at", "video_title"]
    old = pd.read_csv(REVIEW_FILE) if REVIEW_FILE.exists() else pd.DataFrame(columns=cols)
    new = vdf.merge(old[["refinery", "video_id"]], on=["refinery", "video_id"], how="left", indicator=True)
    new = new[new["_merge"] == "left_only"].drop(columns="_merge")
    new = new.assign(keep="", scope="", note="")[cols]
    merged = pd.concat([old, new], ignore_index=True)
    merged.to_csv(REVIEW_FILE, index=False)
    print(f"{len(new)} new videos to review in {REVIEW_FILE} (fill keep / scope)")


def main():
    args = refinery_arg_parser(__doc__).parse_args()
    yt = build("youtube", "v3", developerKey=get_secret("YOUTUBE_API_KEY"))

    videos = []
    for ref in args.refineries:
        for q in REFINERIES[ref]["youtube_q"]:
            for first, last in months():
                found = find_videos(yt, q, first, last)
                for v in found:
                    v["refinery"] = ref
                videos += found
                print(f"{ref} {first:%Y-%m}: {len(found)} videos")
    vdf = pd.DataFrame(videos).drop_duplicates(subset=["refinery", "video_id"])
    vdf.to_csv(RAW_DIR / "youtube_videos.csv", index=False)
    update_review_file(vdf)

    comments = []
    for vid in vdf["video_id"].unique():
        comments += get_comments(yt, vid)
    cdf = pd.DataFrame(comments)
    if len(cdf):
        cdf = cdf.merge(vdf[["video_id", "refinery"]], on="video_id")
        cdf["platform"] = "youtube"
    cdf.to_csv(RAW_DIR / "comments_youtube.csv", index=False)
    print(f"Comments: {len(cdf)}")


if __name__ == "__main__":
    main()
