# ballistic-launches

ローンチ後の需要は、最初の N 日の勢いでその後の軌道がどこまで決まるか？

## 再現

```bash
cd posts/ballistic-launches
python -m venv .venv && . .venv/bin/activate
pip install -r requirements.txt
python fetch.py          # articles.csv → data/pageviews.csv（生データは data/raw/）
python diagnose.py       # 記事ごとのチェック → data/candidate_report.csv
python -m pytest tests
```

Wikimedia の User-Agent ポリシーに従い、連絡先を含めた UA を設定することを推奨:
`export WIND_TUNNEL_UA="your-tool/1.0 (https://your.site; you@example.com)"`

## データ

Wikimedia Pageviews API（daily, all-access, agent=user）。ページビュー統計は CC0。
