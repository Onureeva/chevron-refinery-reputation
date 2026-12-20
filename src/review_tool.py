"""Click-through labelling of data/article_review.csv inside a notebook (Colab or Jupyter).

Shows one article at a time (title, outlet, date, snippet, link) with Yes / No / Skip buttons.
Every click is saved to the CSV immediately, so you can stop and continue later.

Usage in a notebook cell (not with !python - buttons need the notebook itself):
    import sys; sys.path.insert(0, 'src')
    from review_tool import run
    run()
Then re-run `!python src/build_articles.py` to apply the decisions.
"""
import html

import pandas as pd

from config import REFINERIES
from settings import DATA_DIR

REVIEW_FILE = DATA_DIR / "article_review.csv"


def run(path=REVIEW_FILE):
    import ipywidgets as w
    from IPython.display import HTML, clear_output, display

    df = pd.read_csv(path, dtype=str).fillna("")
    todo = [i for i in df.index if df.at[i, "decision"].strip() == ""]
    state = {"pos": 0}
    out = w.Output()
    progress = w.HTML()
    buttons = {
        "yes": w.Button(description="Yes: about this refinery", button_style="success", layout=w.Layout(width="230px")),
        "no": w.Button(description="No", button_style="danger", layout=w.Layout(width="120px")),
        "skip": w.Button(description="Skip", layout=w.Layout(width="120px")),
    }

    def show():
        with out:
            clear_output()
            done = int((df["decision"].str.strip() != "").sum())
            progress.value = f"<b>{done} / {len(df)} labelled</b>"
            if state["pos"] >= len(todo):
                display(HTML("<h3>All done. Now run: !python src/build_articles.py</h3>"))
                for b in buttons.values():
                    b.disabled = True
                return
            r = df.loc[todo[state["pos"]]]
            ref = REFINERIES.get(r["refinery"], {})
            display(HTML(
                f"<p style='font-size:15px'>Refinery: <b>{html.escape(ref.get('name', r['refinery']))}</b> "
                f"({html.escape(ref.get('city', ''))}, {html.escape(ref.get('state', ''))})</p>"
                f"<h3>{html.escape(r['title'])}</h3>"
                f"<p>{html.escape(r.get('domain', ''))} · {html.escape(r.get('published_at', ''))} · "
                f"found by: {html.escape(r.get('query_types', ''))}</p>"
                f"<p style='max-width:800px'>{html.escape(r.get('snippet', ''))}</p>"
                f"<p><a href='{html.escape(r['url'])}' target='_blank'>Open article</a></p>"))

    def decide(value):
        def handler(_):
            if state["pos"] < len(todo):
                if value != "skip":
                    df.at[todo[state["pos"]], "decision"] = value
                    df.to_csv(path, index=False)          # saved after every click
                state["pos"] += 1
                show()
        return handler

    for k, b in buttons.items():
        b.on_click(decide(k))
    display(progress, w.HBox(list(buttons.values())), out)
    show()


# ---------- YouTube videos ----------
VIDEO_REVIEW_FILE = DATA_DIR / "youtube_review.csv"
SCOPES = {"local": "Local TV / outlet", "national_us": "U.S. national", "international": "International",
          "creator": "Independent creator"}


def run_videos(path=VIDEO_REVIEW_FILE, min_comments: int = 1):
    """Label videos that have comments: keep (with scope) or drop.
    Only videos with comments matter for the analysis; most-discussed first.

    Usage in a notebook cell:
        import sys; sys.path.insert(0, 'src')
        from review_tool import run_videos
        run_videos()
    """
    import ipywidgets as w
    from IPython.display import HTML, clear_output, display

    from settings import RAW_DIR

    rv = pd.read_csv(path, dtype=str).fillna("")
    comments = pd.read_csv(RAW_DIR / "comments_youtube.csv", dtype=str).fillna("")
    counts = comments.groupby("video_id").size()
    rv["n_comments"] = rv["video_id"].map(counts).fillna(0).astype(int)
    undecided = rv["keep"].str.strip() == ""
    todo = rv[undecided & (rv["n_comments"] >= min_comments)].sort_values("n_comments", ascending=False).index.tolist()
    state = {"pos": 0}
    out, progress = w.Output(), w.HTML()

    def save():
        rv.drop(columns="n_comments").to_csv(path, index=False)

    def show():
        with out:
            clear_output()
            left = len(todo) - state["pos"]
            progress.value = (f"<b>{left} videos with comments left</b> "
                              f"({int((rv['keep'].str.strip() == '').sum())} undecided in total, "
                              f"videos without comments can stay undecided)")
            if state["pos"] >= len(todo):
                display(HTML("<h3>All videos with comments are labelled.</h3>"))
                for b in buttons:
                    b.disabled = True
                return
            r = rv.loc[todo[state["pos"]]]
            ref = REFINERIES.get(r["refinery"], {})
            sample = comments.loc[comments["video_id"] == r["video_id"], "text"].head(3).tolist()
            sample_html = "".join(f"<li>{html.escape(t[:200])}</li>" for t in sample)
            display(HTML(
                f"<p style='font-size:15px'>Refinery: <b>{html.escape(ref.get('name', r['refinery']))}</b></p>"
                f"<h3>{html.escape(r.get('video_title', ''))}</h3>"
                f"<p>{html.escape(r.get('channel', ''))} · {html.escape(r.get('video_published_at', '')[:10])} · "
                f"<b>{r['n_comments']} comments</b> · "
                f"<a href='https://www.youtube.com/watch?v={html.escape(r['video_id'])}' target='_blank'>Open video</a></p>"
                f"<p>First comments:</p><ul style='max-width:800px'>{sample_html}</ul>"
                f"<p style='color:gray'>Keep = the video is about this refinery or an event at it. "
                f"Pick the channel type.</p>"))

    def decide(keep: bool, scope: str = ""):
        def handler(_):
            if state["pos"] < len(todo):
                i = todo[state["pos"]]
                rv.at[i, "keep"] = "TRUE" if keep else "FALSE"
                rv.at[i, "scope"] = scope
                save()                       # saved after every click
                state["pos"] += 1
                show()
        return handler

    def skip(_):
        state["pos"] += 1
        show()

    buttons = [w.Button(description=f"Keep: {label}", button_style="success", layout=w.Layout(width="200px"))
               for label in SCOPES.values()]
    for b, scope in zip(buttons, SCOPES):
        b.on_click(decide(True, scope))
    drop = w.Button(description="Drop: not about it", button_style="danger", layout=w.Layout(width="170px"))
    drop.on_click(decide(False))
    sk = w.Button(description="Skip", layout=w.Layout(width="90px"))
    sk.on_click(skip)
    buttons += [drop, sk]
    display(progress, w.HBox(buttons[:4]), w.HBox(buttons[4:]), out)
    show()


# ---------- Chevron's voice ----------
VOICE_FILE = DATA_DIR / "voice_validation.csv"
CONTEXT_RE = r"chevron|refiner|the company|spokes(?:person|man|woman)|statement|flar"


def run_voice(path=VOICE_FILE):
    """Read each sampled earthquake article and say whether it carries Chevron's position
    (a statement, a quote or a paraphrase attributed to Chevron or its spokesperson).
    The rule's own answer is not shown. Sentences that mention Chevron, the refinery, a
    statement or flaring are listed first, with a link to the full article.

    Usage in a notebook cell:
        import sys; sys.path.insert(0, 'src')
        from review_tool import run_voice
        run_voice()
    """
    import re

    import ipywidgets as w
    from IPython.display import HTML, clear_output, display

    from settings import RAW_DIR

    v = pd.read_csv(path, dtype=str).fillna("")
    texts = pd.read_csv(RAW_DIR / "article_texts.csv", dtype=str).fillna("").set_index("article_id")["body"]
    split = re.compile(r"(?<=[.!?])\s+(?=[A-Z\"'])")
    ctx = re.compile(CONTEXT_RE, re.I)
    todo = [i for i in v.index if v.at[i, "manual"].strip() == ""]
    state = {"pos": 0}
    out, progress = w.Output(), w.HTML()

    def show():
        with out:
            clear_output()
            progress.value = f"<b>{int((v['manual'].str.strip() != '').sum())} / {len(v)} labelled</b>"
            if state["pos"] >= len(todo):
                display(HTML("<h3>All done. Now run: !python src/validate_voice.py</h3>"))
                for b in buttons:
                    b.disabled = True
                return
            r = v.loc[todo[state["pos"]]]
            body = texts.get(r["article_id"], "")
            sents = [s for s in split.split(body) if ctx.search(s)]
            items = "".join(f"<li>{html.escape(s[:400])}</li>" for s in sents[:12]) or "<li>(none)</li>"
            display(HTML(
                f"<h3>{html.escape(r['title'])}</h3>"
                f"<p>{html.escape(r['domain'])} · {html.escape(r['published_ts'])} · "
                f"<a href='{html.escape(r['url'])}' target='_blank'>Open article</a></p>"
                f"<p><b>Sentences about Chevron / the refinery / statements / flaring "
                f"({len(sents)}):</b></p><ul style='max-width:850px'>{items}</ul>"
                f"<p style='color:gray'>Yes = the article gives Chevron's own position: a statement, quote or "
                f"paraphrase attributed to Chevron or its spokesperson. A fire department or USGS statement "
                f"is No. If the list is empty or unclear, open the article.</p>"))

    def decide(value):
        def handler(_):
            if state["pos"] < len(todo):
                if value != "skip":
                    v.at[todo[state["pos"]], "manual"] = value
                    v.to_csv(path, index=False)          # saved after every click
                state["pos"] += 1
                show()
        return handler

    buttons = [w.Button(description="Yes: Chevron's position", button_style="success", layout=w.Layout(width="220px")),
               w.Button(description="No", button_style="danger", layout=w.Layout(width="110px")),
               w.Button(description="Skip", layout=w.Layout(width="110px"))]
    for b, val in zip(buttons, ["yes", "no", "skip"]):
        b.on_click(decide(val))
    display(progress, w.HBox(buttons), out)
    show()


# ---------- sentiment and business topics ----------
MODEL_FILE = DATA_DIR / "model_validation.csv"
TOPIC_NAMES = {
    "safety_incidents": "Safety / incidents", "air_health": "Air & health",
    "regulation_politics": "Regulation & politics", "fuel_prices_supply": "Fuel prices & supply",
    "business_investment": "Business & investment", "jobs_workers": "Jobs & workers",
    "community": "Community",
}


def run_models(path=MODEL_FILE):
    """Label sentiment and the main business topic of each sampled text. The models' answers
    are hidden. Sentiment = how the text portrays the refinery / Chevron (not the event in
    general, if the text separates the two). Topic = what the text is mainly about.

    Usage in a notebook cell:
        import sys, importlib; sys.path.insert(0, 'src')
        import review_tool; importlib.reload(review_tool); review_tool.run_models()
    """
    import ipywidgets as w
    from IPython.display import HTML, clear_output, display

    v = pd.read_csv(path, dtype=str).fillna("")
    todo = [i for i in v.index if v.at[i, "manual_sentiment"] == "" or v.at[i, "manual_topic"] == ""]
    state = {"pos": 0}
    out, progress = w.Output(), w.HTML()
    sent = w.ToggleButtons(options=[("Negative", "negative"), ("Neutral", "neutral"), ("Positive", "positive")],
                           value=None, description="Sentiment:")
    topic = w.ToggleButtons(options=[(n, k) for k, n in TOPIC_NAMES.items()], value=None, description="Topic:",
                            style={"button_width": "170px"})
    save, skip = w.Button(description="Save & next", button_style="success"), w.Button(description="Skip")

    def show():
        sent.value, topic.value = None, None
        with out:
            clear_output()
            done = int(((v["manual_sentiment"] != "") & (v["manual_topic"] != "")).sum())
            progress.value = f"<b>{done} / {len(v)} labelled</b>"
            if state["pos"] >= len(todo):
                display(HTML("<h3>All done. Now run: !python src/validate_models.py</h3>"))
                save.disabled = skip.disabled = True
                return
            r = v.loc[todo[state["pos"]]]
            display(HTML(f"<p style='color:gray'>{html.escape(r['kind'])} · {html.escape(r['refinery_id'])} · "
                         f"{html.escape(r['domain'])}</p>"
                         f"<div style='max-width:850px;font-size:15px;line-height:1.5'>{html.escape(r['text'][:2500])}</div>"))

    def on_save(_):
        if sent.value is None or topic.value is None:
            with out:
                display(HTML("<p style='color:red'>Choose both a sentiment and a topic.</p>"))
            return
        i = todo[state["pos"]]
        v.at[i, "manual_sentiment"], v.at[i, "manual_topic"] = sent.value, topic.value
        v.to_csv(path, index=False)                          # saved after every text
        state["pos"] += 1
        show()

    def on_skip(_):
        state["pos"] += 1
        show()

    save.on_click(on_save)
    skip.on_click(on_skip)
    display(progress, out, sent, topic, w.HBox([save, skip]))
    show()
