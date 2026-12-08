# aegis-lib-telecom-outage (Python 版)

通信障害情報 (通信事業者3社: NTTドコモ / 楽天モバイル / ソフトバンク
の公開ページ) の取り込みライブラリの Python 版。
Node 版 `aegis-lib-telecom-outage` の移植で、外部の開発者が自分の
プログラムへ解析処理を組み込めるよう、両言語で同じ挙動を提供する
(二言語方針は `https://github.com/aegis-app/aegis-lib-core/blob/main/SPLIT-PLAN.md` 参照)。

- 変換 (`convert`): 事業者ごとの公開ページ・JSON の構造化解釈。
  ドコモは地域別ステータスページを47都道府県 × 状態アイコンで、
  楽天モバイルは障害情報の一覧と詳細の番号付きセクションを、
  ソフトバンクは重要なお知らせ JSON API と詳細を解釈する。
  解釈健全性 (parse-health) を満たさない応答は `ok=False` で返す
- 巡回 (`source`): `TelecomOutageSource.fetch_snapshots()` が事業者
  ごとの下書き (TelecomOutageDraft) と、健全に取得できた事業者の
  集合 (fetched_scopes) を返す。発生→続報→復旧のライフサイクル
  (復旧の下書きは1回だけ) を追い、事業者単位で失敗を分離する
- 型 (`types`): `TelecomOutageEvent` / `TelecomOutageDraft` /
  `TelecomCarrierId` (`docomo` / `rakuten` / `softbank`) /
  `TelecomOutageStatus` (`degraded` / `down` / `recovered`)
  (dataclass。属性は snake_case、`to_dict()` が Node 版と同一の
  camelCase 辞書を返す)

依存: `aegis-lib-core` (Python 版。ログ・User-Agent)、Python 標準
ライブラリのみ (Python 3.11+)

## 使い方 (Python)

```python
from aegis_lib_telecom_outage import TelecomOutageSource

snapshots = TelecomOutageSource().fetch_snapshots()
for draft in snapshots.drafts:
    print(draft.carrier_name, draft.status, draft.areas)
```

変換だけを使う場合 (取得は自前で行う組み込み):

```python
from aegis_lib_telecom_outage import parse_docomo_status_page

parsed = parse_docomo_status_page(open("status.html", encoding="utf-8").read())
if parsed.ok:
    affected = [p for p in parsed.value if p.status != "good"]
    print([(p.name, p.status) for p in affected])
```

## 使い方 (Node 版・参考)

```ts
import { TelecomOutageSource } from "aegis-lib-telecom-outage";

const snapshots = await new TelecomOutageSource().fetchSnapshots();
for (const draft of snapshots.drafts) {
  console.log(draft.carrierName, draft.status, draft.areas);
}
```

## Node 版との契約 (言語間契約テスト)

- フィクスチャ (各社の実ページ・実 JSON) は Node 版と同一のものを
  同梱する
- `tests/fixtures/expected/` は Node 版の変換器 (dist ビルド) の
  出力そのもので、Python 版の出力が完全一致することを
  `tests/test_contract.py` で固定している。再生成手順: Node 版
  リポジトリで `npm run build` し、`dist/src/convert.js` の各
  parse 関数の戻り値 (value) を JSON 化し、本フォルダへ置く
- 表現差として意図的に残しているもの:
  - 既定の取得関数は本パッケージ内の実装 (urllib + 403 時 curl
    フォールバック + 送信プロキシ対応。Node 版 createFetchText と
    同じ作法) を使う。aegis-lib-core (Python 版) の fetch は最小
    移植のため、この段ではまだ curl フォールバックを持たない
  - ソフトバンクの当年・前年2リクエストは逐次取得する
    (Node 版は並行。結果は同一)
  - ソフトバンクの前年判定は now の UTC 年を使う
    (Node 版は実行環境のローカル年)
  - 正規表現の `\d` は JavaScript の ASCII 意味論に合わせ
    `[0-9]` と明示している

## テスト

```sh
python -m unittest discover -s tests   # 22件 (変換10 + 巡回6 + 契約6)
```

ローカル開発では未インストールでも回せるよう、テストが兄弟
リポジトリ `aegis-lib-core-py` の src を自動で参照する。配布時は
`pip install ../aegis-lib-core-py` のように依存を導入すること。
