"""Export the confirmed articles to Word, to read them: one section per refinery, by date.

Each article shows its date, outlet, headline (linked), NMF topic, sentiment and whether it
carries Chevron's position, then the sentences about the refinery (or the full text with
--full). The file holds article text, so it goes to data/raw/ (git-ignored): for personal
reading only, not for publishing.

Usage:
    pip install python-docx
    python src/export_reading_list.py                          # all refineries, key sentences
    python src/export_reading_list.py --refinery richmond      # one refinery
    python src/export_reading_list.py --month 2026-11 --full   # one month, full texts
"""
import argparse
import re

import pandas as pd
from docx import Document
from docx.enum.text import WD_BREAK
from docx.opc.constants import RELATIONSHIP_TYPE
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Pt, RGBColor

from config import REFINERIES
from settings import DATA_DIR, PROCESSED_DIR, RAW_DIR

SENT_SPLIT = re.compile(r"(?<=[.!?])\s+(?=[A-Z\"'])")
GRAY = RGBColor(0x66, 0x66, 0x66)


def place_terms(ref: str) -> list[str]:
    cfg = REFINERIES[ref]
    return ["chevron", "refiner"] + [k.lower() for k in cfg["must_any"]]


def key_sentences(body: str, ref: str, n: int = 6) -> list[str]:
    terms = place_terms(ref)
    return [s.strip() for s in SENT_SPLIT.split(body or "") if any(t in s.lower() for t in terms)][:n]


def add_link(paragraph, url: str, text: str):
    """A clickable headline (python-docx has no hyperlink API)."""
    r_id = paragraph.part.relate_to(url, RELATIONSHIP_TYPE.HYPERLINK, is_external=True)
    link = OxmlElement("w:hyperlink")
    link.set(qn("r:id"), r_id)
    run = OxmlElement("w:r")
    props = OxmlElement("w:rPr")
    for tag, val in [("w:b", None), ("w:color", "1F4E79"), ("w:u", "single"), ("w:sz", "24")]:
        el = OxmlElement(tag)
        if val:
            el.set(qn("w:val"), val)
        props.append(el)
    run.append(props)
    t = OxmlElement("w:t")
    t.text = text
    t.set(qn("xml:space"), "preserve")
    run.append(t)
    link.append(run)
    paragraph._p.append(link)


def load(refinery: str | None, month: str | None) -> pd.DataFrame:
    art = pd.read_csv(PROCESSED_DIR / "articles.csv")
    links = pd.read_csv(PROCESSED_DIR / "article_refineries.csv")
    links = links[links.match_status.isin(["confirmed", "confirmed_manual"])]
    df = art.merge(links[["article_id", "refinery_id", "scope"]], on="article_id")
    sc = PROCESSED_DIR / "article_scores.csv"
    if sc.exists():
        s = pd.read_csv(sc)[["article_id", "refinery_id", "sentiment_label", "sentiment_score", "topic_id"]]
        df = df.merge(s, on=["article_id", "refinery_id"], how="left")
    lab = DATA_DIR / "topic_labels.csv"
    if lab.exists() and "topic_id" in df:
        df = df.merge(pd.read_csv(lab)[["topic_id", "label"]], on="topic_id", how="left")
    txt = RAW_DIR / "article_texts.csv"
    if txt.exists():
        df = df.merge(pd.read_csv(txt, usecols=["article_id", "body"]), on="article_id", how="left")
    if refinery:
        df = df[df.refinery_id == refinery]
    df["published_at"] = df["published_at"].fillna("")
    if month:
        df = df[df.published_at.str.startswith(month)]
    return df.sort_values(["refinery_id", "published_at"])


def build(df: pd.DataFrame, full: bool, out):
    doc = Document()
    st = doc.styles["Normal"]
    st.font.name, st.font.size = "Calibri", Pt(11)
    doc.add_heading("Chevron refineries: confirmed articles, Jan-Nov 2026", 0)
    p = doc.add_paragraph(f"{df.article_id.nunique()} articles, {len(df)} article-refinery links. "
                          f"For personal reading: article text belongs to the publishers.")
    p.runs[0].font.color.rgb = GRAY

    for ref, g in df.groupby("refinery_id", sort=False):
        doc.add_heading(f"{REFINERIES[ref]['name']} ({len(g)} articles)", 1)
        for month, gm in g.groupby(g.published_at.str[:7], sort=False):
            doc.add_heading(month or "No date", 2)
            for r in gm.itertuples():
                meta = doc.add_paragraph()
                m = meta.add_run(f"{r.published_at or 'no date'} · {r.domain} · {r.scope}")
                m.font.size, m.font.color.rgb = Pt(9), GRAY
                meta.paragraph_format.space_after = Pt(0)

                head = doc.add_paragraph()
                add_link(head, str(r.url), str(r.title) if pd.notna(r.title) else str(r.url))
                head.paragraph_format.space_after = Pt(2)

                tags = []
                if getattr(r, "label", None) and pd.notna(r.label):
                    tags.append(f"Topic: {r.label}")
                if getattr(r, "sentiment_label", None) and pd.notna(r.sentiment_label):
                    tags.append(f"Sentiment: {r.sentiment_label} ({r.sentiment_score:+.2f})")
                cv = str(getattr(r, "chevron_voice", "")).lower()
                tags.append("Chevron position: " + {"true": "yes", "false": "no"}.get(cv, "unknown (short text)"))
                if str(getattr(r, "is_reprint", "")).lower() == "true":
                    tags.append("reprint")
                t = doc.add_paragraph().add_run(" | ".join(tags))
                t.font.size, t.italic = Pt(9), True

                body = r.body if hasattr(r, "body") and pd.notna(r.body) else ""
                if not body:
                    doc.add_paragraph("(no text downloaded)").runs[0].italic = True
                elif full:
                    for para in [x for x in body.split("\n") if x.strip()]:
                        doc.add_paragraph(para.strip())
                else:
                    for s in key_sentences(body, ref):
                        doc.add_paragraph(s, style="List Bullet")
                doc.add_paragraph().paragraph_format.space_after = Pt(6)
        doc.add_paragraph().add_run().add_break(WD_BREAK.PAGE)
    doc.save(out)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--refinery", choices=list(REFINERIES))
    p.add_argument("--month", help="e.g. 2026-11")
    p.add_argument("--full", action="store_true", help="full texts instead of key sentences")
    a = p.parse_args()
    df = load(a.refinery, a.month)
    if df.empty:
        raise SystemExit("No articles for this selection.")
    name = "_".join(x for x in ["news_reading", a.refinery, a.month, "full" if a.full else None] if x)
    out = RAW_DIR / f"{name}.docx"
    build(df, a.full, out)
    print(f"{df.article_id.nunique()} articles ({len(df)} links) -> {out}")


if __name__ == "__main__":
    main()
