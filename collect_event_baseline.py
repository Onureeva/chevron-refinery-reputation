"""How big was the whole story, and how much of it was about Chevron?

For an event, counts ALL English articles about it in NewsAPI.ai (the denominator the main
collection cannot give, because every main query contains "Chevron" or the refinery name)
and the subset that also mentions Chevron / the refinery. Counts only: each query asks for
one article, so the whole run costs a few tokens.

The free plan searches the last 30 days, so run it while the event is inside that window
(El Segundo earthquake, Nov 28 2026: until about Dec 27).

Usage:
    python src/collect_event_baseline.py
Output:
    data/processed/event_baseline.csv  (event_id, day, scope, query, articles)
"""
from datetime import date, timedelta

import pandas as pd
from eventregistry import EventRegistry, QueryArticles, QueryItems, RequestArticlesInfo

from settings import PROCESSED_DIR, get_secret

# event -> words that identify the story, words that identify Chevron's part in it
EVENTS = {
    "E07": {
        "start": "2026-11-28", "days": 4,
        "story": ["earthquake", "Manhattan Beach"],
        "chevron": ["Chevron", "refinery"],
    },
}


def count(er: EventRegistry, words: list[str], day: str) -> int:
    """Number of unique English articles on that day containing all the words (title or body)."""
    q = QueryArticles(keywords=QueryItems.AND(words), keywordsLoc="body,title",
                      dateStart=day, dateEnd=day, lang="eng", isDuplicateFilter="skipDuplicates")
    q.setRequestedResult(RequestArticlesInfo(count=1))
    res = er.execQuery(q)
    return int((res.get("articles") or {}).get("totalResults", 0))


def main():
    er = EventRegistry(apiKey=get_secret("NEWSAPI_AI_KEY"), allowUseOfArchive=False)
    oldest = date.today() - timedelta(days=29)
    rows = []
    for eid, ev in EVENTS.items():
        first = date.fromisoformat(ev["start"])
        if first < oldest:
            print(f"{eid}: {first} is outside the free 30-day window, skipped")
            continue
        for i in range(ev["days"]):
            day = (first + timedelta(days=i)).isoformat()
            total = count(er, ev["story"], day)
            rows.append({"event_id": eid, "day": day, "scope": "all_story", "query": " AND ".join(ev["story"]),
                         "articles": total})
            for w in ev["chevron"]:
                n = count(er, ev["story"] + [w], day)
                rows.append({"event_id": eid, "day": day, "scope": f"mentions_{w.lower()}",
                             "query": " AND ".join(ev["story"] + [w]), "articles": n})
            print(f"{eid} {day}: story {total}, " +
                  ", ".join(f"{r['scope']} {r['articles']}" for r in rows[-len(ev['chevron']):]))
    df = pd.DataFrame(rows)
    df.to_csv(PROCESSED_DIR / "event_baseline.csv", index=False)
    wide = df.pivot_table(index=["event_id", "day"], columns="scope", values="articles", aggfunc="sum")
    for c in wide.columns:
        if c != "all_story":
            wide[f"share_{c}"] = (wide[c] / wide["all_story"]).round(3)
    print("\n" + wide.to_string())


if __name__ == "__main__":
    main()
