"""Offline tests for fetch.py (no network: the HTTP session is faked)."""
import datetime as dt
import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import fetch  # noqa: E402

R = dt.date(2022, 2, 25)


def test_normalize_and_encode():
    assert fetch.normalize_title("elden ring") == "Elden_ring"
    assert fetch.encode_title("Pokémon Scarlet and Violet") == "Pok%C3%A9mon_Scarlet_and_Violet"
    assert fetch.encode_title("AC/DC") == "AC%2FDC"  # slash must not split the REST path


def test_window_is_symmetric_and_inclusive():
    start, end = fetch.window(R)
    assert (R - start).days == 180 and (end - R).days == 180


def test_to_rows_dense_and_zero_fill():
    views = {R: 100, R + dt.timedelta(days=1): 50}
    rows = fetch.to_rows("Elden Ring", R, views)
    assert len(rows) == 361
    assert [r["t"] for r in rows] == list(range(-180, 181))
    by_t = {r["t"]: r for r in rows}
    assert by_t[0]["views"] == 100 and by_t[0]["present"] == 1
    assert by_t[-1]["views"] == 0 and by_t[-1]["present"] == 0
    assert by_t[0]["date"] == "2022-02-25"


def test_parse_items():
    items = [{"timestamp": "2022022500", "views": 7}, {"timestamp": "2022030100", "views": 3}]
    assert fetch.parse_items(items) == {R: 7, dt.date(2022, 3, 1): 3}


def test_validate_window():
    assert fetch.validate_window(R, dt.date(2026, 1, 1)) is None
    assert "before pageview data" in fetch.validate_window(dt.date(2015, 9, 1), dt.date(2026, 1, 1))
    assert "not yet complete" in fetch.validate_window(dt.date(2026, 10, 1), dt.date(2026, 12, 3))


class FakeResp:
    def __init__(self, status, payload, headers=None):
        self.status_code, self._p, self.headers = status, payload, headers or {}

    def json(self):
        return self._p

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(self.status_code)


class FakeSession:
    def __init__(self):
        self.headers, self.calls = {}, []

    def get(self, url, params=None, timeout=None):
        self.calls.append(url)
        if "w/api.php" in url:
            return FakeResp(200, {"query": {"pages": [{"title": t} for t in params["titles"].split("|")]}})
        if "/Old_Name/" in url:
            return FakeResp(200, {"items": [{"timestamp": "2022022400", "views": 5},
                                            {"timestamp": "2022022500", "views": 8}]})
        return FakeResp(200, {"items": [{"timestamp": "2022022500", "views": 42}]})


def test_main_end_to_end(tmp_path, monkeypatch):
    arts = tmp_path / "articles.csv"
    arts.write_text("title,release_date,category\nElden Ring,2022-02-25,game\n")
    fake = FakeSession()
    monkeypatch.setattr(fetch.requests, "Session", lambda: fake)
    monkeypatch.setattr(fetch.time, "sleep", lambda s: None)

    assert fetch.main(["--articles", str(arts), "--out", str(tmp_path / "data")]) == 0
    url = fake.calls[-1]
    assert "/en.wikipedia.org/all-access/user/Elden_Ring/daily/20210829/20220824" in url

    lines = (tmp_path / "data" / "pageviews.csv").read_text().splitlines()
    assert lines[0] == "title,date,t,views,present"
    assert len(lines) == 1 + 361
    assert "Elden_Ring,2022-02-25,0,42,1" in lines

    # second run uses the cache: no new HTTP calls
    n = len(fake.calls)
    fetch.main(["--articles", str(arts), "--out", str(tmp_path / "data")])
    assert len(fake.calls) == n
    meta = json.loads((tmp_path / "data/raw/titles_meta.json").read_text())
    assert meta["Elden_Ring"] == {"canonical": "Elden_Ring", "redirected": False, "missing": False}


def test_titles_meta_follows_normalization_and_redirects(monkeypatch):
    monkeypatch.setattr(fetch.time, "sleep", lambda s: None)
    payload = {"query": {
        "normalized": [{"from": "spider-Man 2018", "to": "Spider-Man 2018"}],
        "redirects": [{"from": "Spider-Man 2018", "to": "Spider-Man (2018 video game)"}],
        "pages": [{"title": "Spider-Man (2018 video game)"}, {"title": "Elden Ring"},
                  {"title": "Nope", "missing": True}],
    }}

    class S:
        def get(self, url, params=None, timeout=None):
            return FakeResp(200, payload)

    m = fetch.fetch_titles_meta(S(), ["spider-Man 2018", "Elden Ring", "Nope"], "en.wikipedia")
    assert m["Spider-Man_2018"] == {"canonical": "Spider-Man_(2018_video_game)", "redirected": True, "missing": False}
    assert m["Elden_Ring"]["redirected"] is False and m["Elden_Ring"]["missing"] is False
    assert m["Nope"]["missing"] is True


def test_duplicate_titles_rejected(tmp_path):
    p = tmp_path / "a.csv"
    p.write_text("title,release_date\nElden Ring,2022-02-25\nElden_Ring,2022-02-25\n")
    with pytest.raises(ValueError):
        fetch.read_articles(p)


def test_retry_honors_retry_after(monkeypatch):
    slept = []
    monkeypatch.setattr(fetch.time, "sleep", slept.append)
    resps = iter([FakeResp(429, {}, {"Retry-After": "3"}), FakeResp(503, {}), FakeResp(200, {"ok": 1})])

    class S:
        def get(self, url, params=None, timeout=None):
            return next(resps)

    assert fetch._get(S(), "u").json() == {"ok": 1}
    assert slept == [3, 4]


def test_aliases_are_summed(tmp_path, monkeypatch):
    arts = tmp_path / "articles.csv"
    arts.write_text("title,release_date,aliases\nElden Ring,2022-02-25,Old Name\n")
    monkeypatch.setattr(fetch.requests, "Session", FakeSession)
    monkeypatch.setattr(fetch.time, "sleep", lambda s: None)
    fetch.main(["--articles", str(arts), "--out", str(tmp_path / "data")])
    lines = (tmp_path / "data" / "pageviews.csv").read_text().splitlines()
    assert "Elden_Ring,2022-02-25,0,50,1" in lines  # 42 + 8
    assert "Elden_Ring,2022-02-24,-1,5,1" in lines  # only on the old title
