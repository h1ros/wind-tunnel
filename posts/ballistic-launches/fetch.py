"""Fetch daily Wikipedia pageviews around each launch date.

Input : articles.csv  (columns: title, release_date[, aliases, project, category, note])
        aliases = ';'-separated former titles. Per-article pageviews count only the exact
        title, so after a page move the earlier views sit on the old title; they are summed.
Output:
  data/raw/pageviews/<title>.json   raw Wikimedia REST API responses (git-ignored)
  data/raw/titles_meta.json         MediaWiki title check: exists? redirect? canonical title
  data/pageviews.csv                tidy long table: title, date, t, views, present

`t` is days relative to release_date (t=0 is release day), in [-WINDOW, +WINDOW].
Days the API omits are written as views=0, present=0. The API omits days with no
recorded views, but it also omits days before the article existed, so `present`
lets later code tell "zero interest" from "no article yet".

Usage:
  python fetch.py                       # uses articles.csv
  python fetch.py --articles other.csv --force

Data: Wikimedia Pageviews API (https://wikimedia.org/api/rest_v1/), CC0.
"""
from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import os
import sys
import time
from pathlib import Path
from urllib.parse import quote

import requests

HERE = Path(__file__).resolve().parent
WINDOW = 180
PAGEVIEWS_URL = (
    "https://wikimedia.org/api/rest_v1/metrics/pageviews/per-article/"
    "{project}/all-access/user/{article}/daily/{start}/{end}"
)
MEDIAWIKI_API = "https://{project}/w/api.php"
# Pageview data starts 2015-07-01; earlier windows would be silently truncated.
PAGEVIEWS_START = dt.date(2015, 7, 1)
# Wikimedia asks for a descriptive User-Agent. Set WIND_TUNNEL_UA to add contact info.
USER_AGENT = os.environ.get("WIND_TUNNEL_UA", "wind-tunnel-fetch/0.1 (pageview research script)")


# ---------------------------------------------------------------- pure helpers

def normalize_title(title: str) -> str:
    """Wikipedia titles use underscores in URLs; first letter is case-insensitive."""
    t = title.strip().replace(" ", "_")
    return t[:1].upper() + t[1:]


def encode_title(title: str) -> str:
    """Percent-encode a title for the REST path. '/' must be encoded too."""
    return quote(normalize_title(title), safe="")


def file_stem(title: str) -> str:
    """Filesystem-safe name for a title (keeps it readable, unique per title)."""
    return quote(normalize_title(title), safe="()'!,-._")


def window(release: dt.date, days: int = WINDOW) -> tuple[dt.date, dt.date]:
    return release - dt.timedelta(days=days), release + dt.timedelta(days=days)


def parse_items(items: list[dict]) -> dict[dt.date, int]:
    """API items -> {date: views}. Timestamps look like '2022022500'."""
    out = {}
    for it in items:
        ts = it["timestamp"]
        out[dt.date(int(ts[0:4]), int(ts[4:6]), int(ts[6:8]))] = int(it["views"])
    return out


def to_rows(title: str, release: dt.date, views: dict[dt.date, int], days: int = WINDOW) -> list[dict]:
    """Dense daily rows for the full window; missing days -> views=0, present=0."""
    rows = []
    for t in range(-days, days + 1):
        d = release + dt.timedelta(days=t)
        rows.append({
            "title": normalize_title(title),
            "date": d.isoformat(),
            "t": t,
            "views": views.get(d, 0),
            "present": int(d in views),
        })
    return rows


def read_articles(path: Path) -> list[dict]:
    with open(path, newline="", encoding="utf-8") as f:
        rows = [r for r in csv.DictReader(f) if r.get("title", "").strip() and not r["title"].startswith("#")]
    seen = set()
    for r in rows:
        r["title"] = normalize_title(r["title"])
        r["release_date"] = dt.date.fromisoformat(r["release_date"].strip())
        r["project"] = (r.get("project") or "en.wikipedia").strip()
        r["aliases"] = [normalize_title(x) for x in (r.get("aliases") or "").split(";") if x.strip()]
        if r["title"] in seen:
            raise ValueError(f"duplicate title: {r['title']}")
        seen.add(r["title"])
    return rows


def validate_window(release: dt.date, today: dt.date) -> str | None:
    start, end = window(release)
    if start < PAGEVIEWS_START:
        return f"window starts {start} before pageview data ({PAGEVIEWS_START})"
    if end >= today:
        return f"window ends {end}, not yet complete (today {today})"
    return None


# ---------------------------------------------------------------- network

def _get(session: requests.Session, url: str, params: dict | None = None, retries: int = 8) -> requests.Response:
    for attempt in range(retries + 1):
        r = session.get(url, params=params, timeout=30)
        if r.status_code in (429, 500, 502, 503, 504) and attempt < retries:
            ra = r.headers.get("Retry-After", "")
            time.sleep(min(int(ra), 60) if ra.isdigit() else 2 ** (attempt + 1))
            continue
        return r
    return r  # pragma: no cover


def fetch_pageviews(session: requests.Session, title: str, release: dt.date, project: str) -> dict:
    start, end = window(release)
    url = PAGEVIEWS_URL.format(
        project=f"{project}.org" if not project.endswith(".org") else project,
        article=encode_title(title),
        start=start.strftime("%Y%m%d"),
        end=end.strftime("%Y%m%d"),
    )
    r = _get(session, url)
    if r.status_code == 404:  # no data at all in range (e.g. article did not exist)
        return {"items": [], "_status": 404, "_url": url}
    r.raise_for_status()
    data = r.json()
    data["_url"] = url
    return data


def fetch_titles_meta(session: requests.Session, titles: list[str], project: str) -> dict[str, dict]:
    """Check titles in batches of 50: does the article exist, is the title a redirect?

    One request per 50 titles keeps us well inside MediaWiki API rate limits.
    """
    host = f"{project}.org" if not project.endswith(".org") else project
    out = {}
    for i in range(0, len(titles), 50):
        batch = [normalize_title(t) for t in titles[i:i + 50]]
        r = _get(session, MEDIAWIKI_API.format(project=host), params={
            "action": "query", "format": "json", "formatversion": "2", "redirects": "1",
            "titles": "|".join(t.replace("_", " ") for t in batch),
        })
        r.raise_for_status()
        q = r.json().get("query", {})
        hop = {}  # requested (space form) -> final title, following normalization then redirects
        for step in ("normalized", "redirects"):
            for m in q.get(step, []):
                hop[m["from"]] = m["to"]
        redirected = {m["from"] for m in q.get("redirects", [])}
        pages = {p["title"]: p for p in q.get("pages", [])}
        for t in batch:
            name = t.replace("_", " ")
            final = name
            while final in hop:
                final = hop[final]
            page = pages.get(final, {"missing": True})
            out[t] = {
                "canonical": normalize_title(final),
                "redirected": name in redirected or hop.get(name, name) in redirected,
                "missing": bool(page.get("missing") or page.get("invalid")),
            }
        time.sleep(1.0)
    return out


# ---------------------------------------------------------------- main

def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--articles", type=Path, default=HERE / "articles.csv")
    ap.add_argument("--out", type=Path, default=HERE / "data")
    ap.add_argument("--force", action="store_true", help="re-download even if raw file exists")
    args = ap.parse_args(argv)

    articles = read_articles(args.articles)
    raw_pv = args.out / "raw" / "pageviews"
    raw_pv.mkdir(parents=True, exist_ok=True)
    meta_path = args.out / "raw" / "titles_meta.json"

    session = requests.Session()
    session.headers["User-Agent"] = USER_AGENT
    today = dt.date.today()
    all_rows, problems = [], []

    meta = {} if args.force or not meta_path.exists() else json.loads(meta_path.read_text())
    for project in sorted({a["project"] for a in articles}):
        todo = [a["title"] for a in articles if a["project"] == project and a["title"] not in meta]
        if todo:
            meta.update(fetch_titles_meta(session, todo, project))
    meta_path.write_text(json.dumps(meta, ensure_ascii=False, indent=1))

    for a in articles:
        title, release, project = a["title"], a["release_date"], a["project"]
        if err := validate_window(release, today):
            problems.append(f"{title}: {err}")
            continue

        m = meta[title]
        if m["missing"]:
            problems.append(f"{title}: no such Wikipedia article")
            continue
        if m["redirected"]:
            problems.append(f"{title}: is a redirect to {m['canonical']!r} (use the canonical title)")

        views: dict[dt.date, int] = {}
        stale = False
        for name in [title, *a["aliases"]]:  # a renamed article's old views stay on the old title
            pv_path = raw_pv / f"{file_stem(name)}.json"
            if args.force or not pv_path.exists():
                data = fetch_pageviews(session, name, release, project)
                data["_release_date"] = release.isoformat()
                pv_path.write_text(json.dumps(data))
                time.sleep(0.05)
            data = json.loads(pv_path.read_text())
            if data.get("_release_date") != release.isoformat():
                problems.append(f"{name}: cached raw file is for {data.get('_release_date')}, rerun with --force")
                stale = True
                break
            for d, v in parse_items(data.get("items", [])).items():
                views[d] = views.get(d, 0) + v
        if stale:
            continue
        all_rows.extend(to_rows(title, release, views))
        print(f"ok  {title:55s} {release}", file=sys.stderr)

    out_csv = args.out / "pageviews.csv"
    with open(out_csv, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=["title", "date", "t", "views", "present"])
        w.writeheader()
        w.writerows(all_rows)
    print(f"\nwrote {out_csv} ({len(all_rows)} rows)", file=sys.stderr)
    for p in problems:
        print(f"WARN {p}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
