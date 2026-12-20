-- Analytical marts for Tableau. Built by src/build_db.py on top of the base tables.
-- Conventions
--   * An article counts for a refinery only when the link is confirmed (automatic or manual).
--   * Volume trends use full-period sources only (found_full_period = 1): NewsAPI.ai covers the
--     last 30 days and would inflate November.
--   * Sentiment and topics use original articles (is_reprint = 0), so a syndicated story counts once.
--   * sentiment_score is p(positive) - p(negative), from -1 to +1.
--   * chevron_voice is known only for articles with a full text (>= 1,500 characters); otherwise
--     it is NULL ("unknown"), so AVG() ignores it. The voice share is shown only where enough
--     articles are measurable: 30 for a refinery, 10 for a topic or an hour window; below that
--     it is NULL and the count of measurable articles says why.

-- ---------- helper views ----------
DROP VIEW IF EXISTS v_news;
CREATE VIEW v_news AS
SELECT a.article_id,
       l.refinery_id,
       substr(a.published_at, 1, 10)            AS pub_date,
       substr(a.published_at, 1, 7)             AS month,
       NULLIF(a.published_ts, '')               AS published_ts,
       a.domain,
       a.source_type,
       l.scope,
       a.found_full_period,
       a.is_reprint,
       a.has_text,
       a.voice_measurable,
       a.chevron_voice,
       s.sentiment_label,
       s.sentiment_score,
       s.business_topic,
       s.topic_id,
       -- The topic model put a few unrelated El Segundo pages (Feb, May, Jul) into earthquake
       -- topics; outside the event window they are reassigned to "Other" (same rule as
       -- src/quake_deep_dive.py, which also keeps quake stories misdated a few days early).
       CASE WHEN t.topic_group = 'El Segundo earthquake'
                 AND substr(a.published_at, 1, 10) NOT BETWEEN '2026-11-21' AND '2026-12-07'
            THEN 'Other' ELSE t.label END        AS topic_label,
       CASE WHEN t.topic_group = 'El Segundo earthquake'
                 AND substr(a.published_at, 1, 10) NOT BETWEEN '2026-11-21' AND '2026-12-07'
            THEN 'Other' ELSE t.topic_group END  AS topic_group
FROM articles a
JOIN article_refineries l ON l.article_id = a.article_id
LEFT JOIN article_scores s ON s.article_id = a.article_id AND s.refinery_id = l.refinery_id
LEFT JOIN topic_labels t   ON t.topic_id = s.topic_id
WHERE l.match_status IN ('confirmed', 'confirmed_manual')
  AND a.published_at IS NOT NULL AND a.published_at <> '';

DROP VIEW IF EXISTS v_comments;
CREATE VIEW v_comments AS
SELECT comment_id, refinery_id, video_id,
       substr(created_at, 1, 10) AS pub_date,
       substr(created_at, 1, 7)  AS month,
       scope, relevance, likes,
       sentiment_label, sentiment_score, business_topic
FROM comment_scores;

-- ---------- 1. Monthly volume and share of voice (Q1, Q3) ----------
DROP TABLE IF EXISTS mart_monthly_volume;
CREATE TABLE mart_monthly_volume AS
WITH RECURSIVE m AS (
    SELECT refinery_id, month,
           COUNT(DISTINCT CASE WHEN found_full_period = 1 THEN article_id END) AS articles_full_period,
           COUNT(DISTINCT article_id)                                          AS articles_all_sources,
           COUNT(DISTINCT CASE WHEN scope = 'local' THEN article_id END)       AS articles_local,
           AVG(CASE WHEN is_reprint = 0 THEN sentiment_score END)             AS avg_sentiment,
           AVG(CASE WHEN is_reprint = 0 AND sentiment_label IS NOT NULL
                    THEN (sentiment_label = 'negative') END)                  AS negative_share
    FROM v_news
    WHERE month BETWEEN '2026-01' AND '2026-11'
    GROUP BY refinery_id, month
),
-- every refinery x every month, so a month with no articles is a 0, not a gap in the line
months(month) AS (
    SELECT '2026-01' UNION ALL
    SELECT strftime('%Y-%m', date(month || '-01', '+1 month')) FROM months WHERE month < '2026-11'
),
g AS (
    SELECT r.refinery_id, mo.month,
           COALESCE(m.articles_full_period, 0) AS articles_full_period,
           COALESCE(m.articles_all_sources, 0) AS articles_all_sources,
           COALESCE(m.articles_local, 0)       AS articles_local,
           m.avg_sentiment, m.negative_share
    FROM refineries r CROSS JOIN months mo
    LEFT JOIN m ON m.refinery_id = r.refinery_id AND m.month = mo.month
)
SELECT g.*,
       ROUND(1.0 * articles_full_period
             / NULLIF(SUM(articles_full_period) OVER (PARTITION BY month), 0), 4) AS share_of_month,
       ROUND(1.0 * articles_full_period
             / NULLIF(SUM(articles_full_period) OVER (PARTITION BY refinery_id), 0), 4) AS share_of_refinery_year
FROM g;

-- ---------- 2. Topic radar: news vs comments vs company releases (Q2, Q4, Q5) ----------
-- Shares of the seven business topics within each voice, so the three lines are comparable
-- even though the voices differ in size.
DROP TABLE IF EXISTS mart_topic_radar;
CREATE TABLE mart_topic_radar AS
WITH items AS (
    SELECT refinery_id, 'news' AS voice, business_topic, sentiment_score
    FROM v_news WHERE is_reprint = 0 AND business_topic IS NOT NULL
    UNION ALL
    SELECT refinery_id, 'comments', business_topic, sentiment_score
    FROM v_comments WHERE relevance = 'on_topic' AND business_topic IS NOT NULL
    UNION ALL
    SELECT refinery_id, 'company_releases', business_topic, NULL
    FROM release_scores WHERE business_topic IS NOT NULL
),
topics AS (SELECT DISTINCT business_topic FROM items),
grid AS (
    SELECT r.refinery_id, v.voice, t.business_topic
    FROM (SELECT DISTINCT refinery_id FROM items) r
    CROSS JOIN (SELECT DISTINCT voice FROM items) v
    CROSS JOIN topics t
),
counts AS (
    SELECT refinery_id, voice, business_topic, COUNT(*) AS n, AVG(sentiment_score) AS avg_sentiment
    FROM items GROUP BY refinery_id, voice, business_topic
)
SELECT * FROM (
SELECT g.refinery_id, g.voice, g.business_topic,
       COALESCE(c.n, 0) AS n,
       SUM(COALESCE(c.n, 0)) OVER (PARTITION BY g.refinery_id, g.voice) AS voice_total,
       ROUND(1.0 * COALESCE(c.n, 0)
             / NULLIF(SUM(COALESCE(c.n, 0)) OVER (PARTITION BY g.refinery_id, g.voice), 0), 4) AS share,
       ROUND(c.avg_sentiment, 3) AS avg_sentiment
FROM grid g
LEFT JOIN counts c USING (refinery_id, voice, business_topic)
) WHERE voice_total > 0;   -- e.g. no comment line for "corporate" releases

-- ---------- 3. Event reaction by day (Q3) ----------
-- Daily coverage from 7 days before to 21 days after each event, all sources
-- (fine within November; for earlier events NewsAPI.ai adds nothing, so all = full period).
DROP TABLE IF EXISTS mart_event_daily;
CREATE TABLE mart_event_daily AS
WITH RECURSIVE offs(d) AS (SELECT -7 UNION ALL SELECT d + 1 FROM offs WHERE d < 21),
grid AS (
    SELECT e.event_id, e.refinery_id, e.event_date, e.event_kind, e.title AS event_title, o.d AS day_offset,
           date(e.event_date, printf('%+d days', o.d)) AS day
    FROM events e CROSS JOIN offs o
),
news AS (
    SELECT refinery_id, pub_date,
           COUNT(DISTINCT article_id)                                 AS articles,
           COUNT(DISTINCT CASE WHEN found_full_period = 1 THEN article_id END) AS articles_full_period,
           AVG(CASE WHEN is_reprint = 0 THEN sentiment_score END)     AS avg_sentiment
    FROM v_news GROUP BY refinery_id, pub_date
),
com AS (
    SELECT refinery_id, pub_date, COUNT(*) AS comments, AVG(sentiment_score) AS comment_sentiment
    FROM v_comments WHERE relevance = 'on_topic' GROUP BY refinery_id, pub_date
),
rel AS (
    SELECT refinery_id, substr(published_at, 1, 10) AS pub_date, COUNT(DISTINCT release_id) AS releases
    FROM company_releases GROUP BY refinery_id, substr(published_at, 1, 10)
)
SELECT g.*,
       COALESCE(n.articles, 0)  AS articles,
       -- compare events with this one: NewsAPI.ai (last 30 days) only boosts the November events
       COALESCE(n.articles_full_period, 0) AS articles_full_period,
       ROUND(n.avg_sentiment, 3) AS avg_sentiment,
       COALESCE(c.comments, 0)  AS comments,
       ROUND(c.comment_sentiment, 3) AS comment_sentiment,
       COALESCE(r.releases, 0)  AS releases
FROM grid g
LEFT JOIN news n ON n.refinery_id = g.refinery_id AND n.pub_date = g.day
LEFT JOIN com  c ON c.refinery_id = g.refinery_id AND c.pub_date = g.day
LEFT JOIN rel  r ON r.refinery_id = g.refinery_id AND r.pub_date = g.day;

-- ---------- 4. Event reaction by hour (Q3, Q5: the lag hypothesis) ----------
-- Only events with a known time and articles with a real timestamp (NewsAPI.ai);
-- a timestamp of exactly 00:00:00Z means "date only" and is left out.
DROP TABLE IF EXISTS mart_event_hourly;
CREATE TABLE mart_event_hourly AS
WITH x AS (
    SELECT e.event_id, e.refinery_id, e.title AS event_title, n.article_id, n.chevron_voice,
           n.sentiment_score, n.is_reprint, n.topic_group,
           (julianday(n.published_ts) - julianday(e.event_time_utc)) * 24 AS hours_after
    FROM events e
    JOIN v_news n ON n.refinery_id = e.refinery_id
    WHERE e.event_time_utc IS NOT NULL AND e.event_time_utc <> ''
      AND n.published_ts IS NOT NULL AND n.published_ts NOT LIKE '%T00:00:00Z'
      AND julianday(n.published_ts) BETWEEN julianday(e.event_time_utc) - 1 AND julianday(e.event_time_utc) + 3
)
SELECT event_id, refinery_id, event_title,
       CASE WHEN hours_after < 0  THEN '0. before (timestamp error)'
            WHEN hours_after < 3  THEN '1. 0-3h'
            WHEN hours_after < 6  THEN '2. 3-6h'
            WHEN hours_after < 12 THEN '3. 6-12h'
            WHEN hours_after < 24 THEN '4. 12-24h'
            WHEN hours_after < 48 THEN '5. 24-48h'
            ELSE '6. 48h+' END AS window,
       COUNT(DISTINCT article_id)                         AS articles,
       COUNT(DISTINCT CASE WHEN chevron_voice IS NOT NULL THEN article_id END) AS articles_voice_measurable,
       CASE WHEN COUNT(DISTINCT CASE WHEN chevron_voice IS NOT NULL THEN article_id END) >= 10
            THEN ROUND(AVG(chevron_voice), 3) END       AS chevron_voice_share,
       ROUND(AVG(CASE WHEN is_reprint = 0 THEN sentiment_score END), 3) AS avg_sentiment
FROM x
GROUP BY event_id, refinery_id, event_title, window;

-- ---------- 5. Chevron's voice in coverage (Q5) ----------
DROP TABLE IF EXISTS mart_chevron_voice;
CREATE TABLE mart_chevron_voice AS
SELECT refinery_id,
       COALESCE(topic_group, 'Unassigned') AS topic_group,
       COUNT(DISTINCT article_id)                                            AS articles,
       COUNT(DISTINCT CASE WHEN chevron_voice IS NOT NULL THEN article_id END) AS articles_voice_measurable,
       CASE WHEN COUNT(DISTINCT CASE WHEN chevron_voice IS NOT NULL THEN article_id END) >= 10
            THEN ROUND(AVG(chevron_voice), 3) END                            AS chevron_voice_share,
       ROUND(AVG(CASE WHEN chevron_voice = 1 THEN sentiment_score END), 3)   AS sentiment_with_voice,
       ROUND(AVG(CASE WHEN chevron_voice = 0 THEN sentiment_score END), 3)   AS sentiment_without_voice
FROM v_news
WHERE is_reprint = 0
GROUP BY refinery_id, COALESCE(topic_group, 'Unassigned');

-- ---------- 6. NMF topics over time (Q2) ----------
DROP TABLE IF EXISTS mart_topic_monthly;
CREATE TABLE mart_topic_monthly AS
SELECT refinery_id, month, topic_group, topic_label,
       COUNT(DISTINCT article_id)         AS articles,
       ROUND(AVG(sentiment_score), 3)     AS avg_sentiment,
       -- for a correct average over several cells in Tableau:
       -- SUM([topic_sentiment_sum]) / SUM([topic_articles_scored])  (unique names: no clash with
       -- the "articles" fields of the other marts in a related data source)
       COUNT(sentiment_score)             AS topic_articles_scored,
       ROUND(SUM(sentiment_score), 4)     AS topic_sentiment_sum
FROM v_news
WHERE is_reprint = 0 AND topic_id IS NOT NULL
GROUP BY refinery_id, month, topic_group, topic_label;

-- ---------- 7. Refinery scorecard: media vs audience (Q1, Q4) ----------
DROP TABLE IF EXISTS mart_refinery_scorecard;
CREATE TABLE mart_refinery_scorecard AS
WITH n AS (
    SELECT refinery_id,
           COUNT(DISTINCT CASE WHEN found_full_period = 1 THEN article_id END) AS articles_full_period,
           COUNT(DISTINCT article_id)                                          AS articles_all_sources,
           AVG(CASE WHEN is_reprint = 0 THEN sentiment_score END)             AS news_sentiment,
           AVG(CASE WHEN is_reprint = 0 AND sentiment_label IS NOT NULL
                    THEN (sentiment_label = 'negative') END)                  AS news_negative_share,
           COUNT(DISTINCT CASE WHEN chevron_voice IS NOT NULL THEN article_id END) AS articles_voice_measurable,
           AVG(chevron_voice)                                                 AS chevron_voice_share,
           AVG(CASE WHEN scope = 'local' THEN 1.0 ELSE 0 END)                 AS local_share
    FROM v_news GROUP BY refinery_id
),
c AS (
    SELECT refinery_id, COUNT(*) AS comments_on_topic,
           AVG(sentiment_score) AS comment_sentiment,
           AVG(sentiment_label = 'negative') AS comment_negative_share
    FROM v_comments WHERE relevance = 'on_topic' GROUP BY refinery_id
),
r AS (SELECT refinery_id, COUNT(DISTINCT release_id) AS company_releases
      FROM company_releases GROUP BY refinery_id)
SELECT f.refinery_id, f.name, f.city, f.state, f.lat, f.lon,
       n.articles_full_period, n.articles_all_sources,
       ROUND(n.news_sentiment, 3)        AS news_sentiment,
       ROUND(n.news_negative_share, 3)   AS news_negative_share,
       n.articles_voice_measurable,
       CASE WHEN n.articles_voice_measurable >= 30
            THEN ROUND(n.chevron_voice_share, 3) END AS chevron_voice_share,
       ROUND(n.local_share, 3)           AS local_share,
       COALESCE(c.comments_on_topic, 0)  AS comments_on_topic,
       ROUND(c.comment_sentiment, 3)     AS comment_sentiment,
       ROUND(c.comment_negative_share, 3) AS comment_negative_share,
       ROUND(c.comment_sentiment - n.news_sentiment, 3) AS audience_minus_media,
       COALESCE(r.company_releases, 0)   AS company_releases
FROM refineries f
LEFT JOIN n USING (refinery_id)
LEFT JOIN c USING (refinery_id)
LEFT JOIN r USING (refinery_id);

-- ---------- 8. Share of the whole event story that mentions Chevron (Q1, Q3) ----------
-- From src/collect_event_baseline.py: NewsAPI.ai counts of ALL articles about the event,
-- the denominator the main collection cannot give (every main query contains "Chevron").
DROP TABLE IF EXISTS mart_event_baseline;
CREATE TABLE mart_event_baseline AS
SELECT event_id, day,
       SUM(CASE WHEN scope = 'all_story'         THEN articles END) AS story_articles,
       SUM(CASE WHEN scope = 'mentions_chevron'  THEN articles END) AS chevron_articles,
       SUM(CASE WHEN scope = 'mentions_refinery' THEN articles END) AS refinery_articles,
       ROUND(1.0 * SUM(CASE WHEN scope = 'mentions_chevron' THEN articles END)
             / NULLIF(SUM(CASE WHEN scope = 'all_story' THEN articles END), 0), 3) AS chevron_share
FROM event_baseline
GROUP BY event_id, day;

-- ---------- 9. Why coverage carries no Chevron statement (Q5) ----------
-- From src/quake_deep_dive.py: statement share by possible explanation.
DROP TABLE IF EXISTS mart_quake_voice_drivers;
CREATE TABLE mart_quake_voice_drivers AS SELECT * FROM quake_voice_drivers;

DROP TABLE IF EXISTS mart_quake_sentiment_timeline;
CREATE TABLE mart_quake_sentiment_timeline AS SELECT * FROM quake_sentiment_timeline;

-- ---------- 10. Viewer comment themes (Q4) ----------
DROP TABLE IF EXISTS mart_comment_themes;
CREATE TABLE mart_comment_themes AS SELECT * FROM comment_themes;

-- ---------- 11. Tone of the article vs tone toward Chevron, by earthquake subtopic (Q1, Q5) ----------
DROP TABLE IF EXISTS mart_quake_tone_by_subtopic;
CREATE TABLE mart_quake_tone_by_subtopic AS SELECT * FROM quake_tone_by_subtopic;
