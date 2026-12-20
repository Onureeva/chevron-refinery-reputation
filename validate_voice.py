"""Manual check of the Chevron-voice flag on earthquake articles.

The flag (a sentence with a statement pattern that also names Chevron / the company / the
refinery / a spokesperson) is a rule, so it can miss statements worded another way and can
fire on the wrong one. This script draws a sample to read by hand and then measures how
often the rule agrees with a reader.

Rounds: the rule was improved after round 1 (it missed plain "the company said"). To avoid
fitting the rule to the same articles, round 2 draws NEW articles: when the current sample is
labelled, --sample archives it as voice_validation_round<N>.csv and leaves those articles out.
The report scores every round with the CURRENT rule: earlier rounds are in-sample (optimistic),
the latest round is the honest estimate.

Usage:
    python src/validate_voice.py --sample 30     # draw data/voice_validation.csv (half flagged, half not)
    # label it in a notebook:
    #   import sys; sys.path.insert(0, 'src'); from review_tool import run_voice; run_voice()
    python src/validate_voice.py                 # report precision / recall of the flag

The sample is drawn only from articles with a full text (the ones the flag is computed on),
and the reader does not see the flag's answer, so the labels are not anchored by it.
"""
import argparse

import pandas as pd

from settings import DATA_DIR, PROCESSED_DIR

VALIDATION_FILE = DATA_DIR / "voice_validation.csv"


def archived_rounds() -> list:
    return sorted(DATA_DIR.glob("voice_validation_round*.csv"))


def draw(n: int, seed: int = 42):
    q = pd.read_csv(PROCESSED_DIR / "quake_articles.csv")
    q = q[q["measurable"].astype(str).str.lower() == "true"].copy()
    if VALIDATION_FILE.exists():
        old = pd.read_csv(VALIDATION_FILE, dtype=str).fillna("")
        if (old["manual"].str.strip() != "").any():
            archived = DATA_DIR / f"voice_validation_round{len(archived_rounds()) + 1}.csv"
            VALIDATION_FILE.rename(archived)
            print(f"Labelled sample archived as {archived.name}")
    seen = set()
    for f in archived_rounds():
        seen |= set(pd.read_csv(f, dtype=str)["article_id"])
    q = q[~q["article_id"].isin(seen)]
    seed += len(archived_rounds())
    q["flag"] = q["chevron_statement"].astype(str).str.lower() == "true"
    half = n // 2
    pos = q[q.flag].sample(min(half, int(q.flag.sum())), random_state=seed)
    neg = q[~q.flag].sample(min(n - len(pos), int((~q.flag).sum())), random_state=seed)
    s = pd.concat([pos, neg]).sample(frac=1, random_state=seed)          # shuffle: flag order hidden
    out = s[["article_id", "flag", "published_ts", "domain", "title", "url"]].assign(manual="")
    out.to_csv(VALIDATION_FILE, index=False)
    print(f"Sample of {len(out)} articles ({len(pos)} flagged, {len(neg)} not) -> {VALIDATION_FILE}")


def score(v: pd.DataFrame, current: pd.Series, label: str):
    v = v[v["manual"].str.strip().isin(["yes", "no"])].copy()
    if v.empty:
        return
    flag = v["article_id"].map(current).eq(True)
    man = v["manual"] == "yes"
    tp, fp, fn = int((flag & man).sum()), int((flag & ~man).sum()), int((~flag & man).sum())
    prec = tp / (tp + fp) if tp + fp else float("nan")
    rec = tp / (tp + fn) if tp + fn else float("nan")
    print(f"  {label}: {len(v)} labelled, precision {prec:.0%}, recall in sample {rec:.0%} "
          f"(missed {fn} of {tp + fn} statements)")


def report():
    q_all = pd.read_csv(PROCESSED_DIR / "quake_articles.csv")
    current = q_all.set_index("article_id")["chevron_statement"].astype(str).str.lower().eq("true")
    print("Every round scored with the CURRENT rule (earlier rounds are in-sample, so optimistic):")
    for f in archived_rounds():
        score(pd.read_csv(f, dtype=str).fillna(""), current, f.stem)
    v = pd.read_csv(VALIDATION_FILE, dtype=str).fillna("")
    v = v[v["manual"].str.strip().isin(["yes", "no"])]
    if v.empty:
        raise SystemExit("No labels in the current sample yet: run review_tool.run_voice() in the notebook.")
    print("\nCurrent sample (the honest estimate):")
    flag = v["flag"].str.lower() == "true"
    man = v["manual"] == "yes"
    tp, fp, fn, tn = int((flag & man).sum()), int((flag & ~man).sum()), int((~flag & man).sum()), int((~flag & ~man).sum())
    precision = tp / (tp + fp) if tp + fp else float("nan")
    recall_in_sample = tp / (tp + fn) if tp + fn else float("nan")
    miss_rate_unflagged = fn / (fn + tn) if fn + tn else float("nan")
    print(f"Labelled: {len(v)}  |  flag yes & reader yes {tp}, flag yes & reader no {fp}, "
          f"flag no & reader yes {fn}, flag no & reader no {tn}")
    print(f"Precision (a flagged article really carries Chevron's position): {precision:.0%}")
    print(f"Statements missed among unflagged articles: {miss_rate_unflagged:.0%}")

    # The sample is half flagged / half not, so recall must be re-weighted to the real mix.
    q = pd.read_csv(PROCESSED_DIR / "quake_articles.csv")
    q = q[q["measurable"].astype(str).str.lower() == "true"]
    n_flag = int((q["chevron_statement"].astype(str).str.lower() == "true").sum())
    n_unflag = len(q) - n_flag
    true_pos = n_flag * precision
    true_missed = n_unflag * miss_rate_unflagged
    recall = true_pos / (true_pos + true_missed) if true_pos + true_missed else float("nan")
    flagged_share = n_flag / len(q)
    corrected = (true_pos + true_missed) / len(q)
    print(f"Recall, re-weighted to all {len(q)} judgeable articles: {recall:.0%} (unweighted sample: {recall_in_sample:.0%})")
    print(f"Chevron-voice share: flag {flagged_share:.0%}, corrected by the check {corrected:.0%}")
    pd.DataFrame([{"labelled": len(v), "tp": tp, "fp": fp, "fn": fn, "tn": tn,
                   "precision": round(precision, 3), "missed_among_unflagged": round(miss_rate_unflagged, 3),
                   "recall_weighted": round(recall, 3), "share_flag": round(flagged_share, 3),
                   "share_corrected": round(corrected, 3)}]) \
        .to_csv(PROCESSED_DIR / "voice_validation_summary.csv", index=False)


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--sample", type=int, help="draw a new sample of this size")
    a = p.parse_args()
    draw(a.sample) if a.sample else report()


if __name__ == "__main__":
    main()
