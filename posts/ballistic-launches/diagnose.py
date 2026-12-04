"""Per-article sanity checks for the launch list (offline; reads fetch.py output).

Writes data/candidate_report.csv and prints flagged rows. Flags:
  peak_off    7-day peak is not near t=0  -> release date wrong, or launch isn't the main event
  late_art    first pageview after t=-180 -> article didn't exist yet; pre-launch is missing, not zero
  redirect    title in the list is a redirect -> views are split; use canonical title
  low         median post-launch views < 1,000/day -> mostly noise
"""
from __future__ import annotations

import csv
import json
import sys
from pathlib import Path

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from fetch import read_articles  # noqa: E402


def rolling7(x: np.ndarray) -> np.ndarray:
    """Trailing 7-day mean; the first 6 values average over the days available."""
    c = np.cumsum(np.insert(x.astype(float), 0, 0.0))
    i = np.arange(1, len(x) + 1)
    return (c[i] - c[np.maximum(i - 7, 0)]) / np.minimum(i, 7)


def summarize(t: np.ndarray, v: np.ndarray) -> dict:
    r7 = rolling7(v)
    near = (t >= -14) & (t <= 60)
    i = np.flatnonzero(near)[np.argmax(r7[near])]
    peak_t, peak7 = int(t[i]), float(r7[i])
    after = np.flatnonzero((t > peak_t) & (r7 < peak7 / 2))
    early = v[(t >= 0) & (t <= 13)].sum()
    late = v[(t >= 14)].sum()
    return {
        "pre_median": float(np.median(v[t <= -31])),
        "peak7_t": peak_t,
        "peak7": round(peak7),
        "half_life_d": int(t[after[0]] - peak_t) if len(after) else None,
        "post_median": float(np.median(v[t >= 0])),
        "late_over_early": round(late / early, 2) if early else None,
    }


def main() -> int:
    arts = sys.argv[1] if len(sys.argv) > 1 else HERE / "articles.csv"
    articles = {a["title"]: a for a in read_articles(Path(arts))}
    df = pd.read_csv(HERE / "data" / "pageviews.csv")
    meta = json.loads((HERE / "data/raw/titles_meta.json").read_text())
    rows = []
    for title, g in df.groupby("title", sort=False):
        g = g.sort_values("t")
        a = articles.get(title, {})
        s = summarize(g["t"].to_numpy(), g["views"].to_numpy())
        present_t = g.loc[g["present"] == 1, "t"]
        art_t = int(present_t.min()) if len(present_t) else None
        flags = []
        if not -3 <= s["peak7_t"] <= 10:
            flags.append("peak_off")
        if art_t is not None and art_t > -180:
            flags.append("late_art")
        if meta.get(title, {}).get("redirected"):
            flags.append("redirect")
        if s["post_median"] < 1000:
            flags.append("low")
        rows.append({"title": title, "release_date": a.get("release_date"), "group": a.get("group", ""),
                     "first_view_t": art_t, **s, "flags": " ".join(flags)})
    out = pd.DataFrame(rows)
    out.to_csv(HERE / "data" / "candidate_report.csv", index=False, quoting=csv.QUOTE_MINIMAL)
    with pd.option_context("display.width", 200, "display.max_rows", 200):
        print(out.drop(columns=["release_date"]).to_string(index=False))
    return 0


if __name__ == "__main__":
    sys.exit(main())
