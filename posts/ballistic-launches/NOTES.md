**問い：ローンチ後の需要は、最初の N 日の勢いでその後の軌道がどこまで決まるか？**
（宣伝の推力が切れた後は弾道飛行に入る、という仮説を検証する）

---

## 決めたこと

- t=0 は「通常版の一般発売日」。有料早期アクセスがある場合は note に記録し、peak 位置で影響を確認する。
- 窓は t ∈ [-180, +180]（361日）。Wikimedia Pageviews API、en.wikipedia、all-access、agent=user。
- API が返さない日は views=0, present=0。present=0 が t=-180 から続く場合は「記事がまだ無い」であって需要ゼロではない。
- 記事名が途中で変わった場合は `aliases` 列に旧タイトルを書き、日次で合算する。
- `data/pageviews.csv`（整形済み）はコミットする。API が5年後も同じ形で残る保証がないため。`data/raw/` は git 管理外。

## 未決（要判断）

- 記事リストの確定（`articles_candidates.csv` → `articles.csv`）。
- core（大型ゲーム）だけで評価するか、contrast（シャドウドロップ・バイラル・アプリ・ハード）を混ぜるか。
  混ぜると「類似ローンチ」モデル③の前提（似た形の減衰）が崩れるので、評価は core、本文の反例として contrast、を推奨。
- 30〜50本では conformal の較正用データを別に取る余裕がない → leave-one-launch-out（cross-conformal）にする想定。

---

## 2026-12-03

**今日の到達点**
- リポジトリ骨組み（CLAUDE.md、/index.html、README、LICENSE-content、.gitignore）。
- `fetch.py`：記事リスト＋発売日 → ±180日の日次ページビュー（タイトル存在／リダイレクト確認、旧タイトル合算、キャッシュ、429リトライ）。テスト12本。
- `diagnose.py`：候補ごとの peak 位置・半減期・記事出現日などのチェック。
- 候補 59 本（当初 core 49 / contrast 10、旧タイトル2つ含め61タイトル）を `articles_candidates.csv` に。Spider-Man 2本が改名済みと判明。
- 候補 61 タイトル取得済み → `data/candidate_report.csv`。所見：
  - core の大半は 7日平均ピークが t=+2〜+6、半減期 5〜8日。「弾道」の形はかなり綺麗。
  - **The Game Awards が第2の推力**：Alan Wake 2（日次ピーク t=42）、Astro Bot（t=98、発売時より大きい）。
    秋発売の作品は +180 日窓に TGA（12月上旬）が入る → 仮説の反例としてむしろ本文で使える。
  - Helldivers 2 はピーク t=15（口コミ型）→ 12/4 に contrast へ移動済み。
  - 記事の出現が遅い（late_art）：Mario Kart World(-64), Split Fiction(-83), DK Bananza(-106), Mario Wonder(-121),
    Dragon's Dogma 2(-106相当), Astro Bot(-85相当), Alan Wake 2(-1) → 発表が直前 or 旧タイトルに記事があった可能性。
    Alan Wake 2 / Astro Bot / Dragon's Dogma 2 は旧タイトル（aliases）を要確認（MediaWiki API が 429 で未確認）。
- Wikimedia API が共有IP＋汎用 User-Agent で強めに 429 を返す。`WIND_TUNNEL_UA` に連絡先入りの UA を設定すると改善する見込み。

**明日の最初の一手**
- 確定した `articles.csv` で `python fetch.py && python diagnose.py` を回し、flags（peak_off / late_art）が付いた記事を個別に判断する。

## 2026-12-04

**今日の到達点**
- Helldivers 2 を core → contrast に移動（候補は core 48 / contrast 11）。`data/candidate_report.csv` を再生成。

**明日の最初の一手**
- 残りの要判断（Alan Wake 2 / Astro Bot / Dragon's Dogma 2 の旧タイトル確認、早期アクセス日の扱い）を決めて `articles.csv` を確定し、ベースライン（N=1,3 で ETS をどう当てるか）の定義を決める。
