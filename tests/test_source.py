"""テスト: 通信障害情報ソース (巡回・ライフサイクル・失敗分離)。

Node 版 aegis-lib-telecom-outage の tests/source.test.ts の鏡像。
取得関数は URL → 応答のスタブに差し替え、実フィクスチャと合成
ページで3事業者の作法を検証する:
- ドコモ: 地域ブロック単位の発生→復旧 (キーは発生日つき)
- 楽天モバイル / ソフトバンク: 一覧タイトルのマーカーで
  発生→訂正→復旧を追い、詳細から最終内容 (復旧時刻) を取る
- 失敗分離: 1社の取得・解釈失敗はその事業者のスコープだけを
  落とし、他社と既存の追跡状態を巻き込まない
"""

import json
import unittest
from datetime import datetime, timezone
from pathlib import Path

import _bootstrap  # noqa: F401
from aegis_lib_telecom_outage import (
    DOCOMO_STATUS_URL,
    RAKUTEN_FAILURE_DETAIL_BASE,
    RAKUTEN_FAILURE_LIST_URL,
    SOFTBANK_IMPORTANT_API_URL,
    TelecomOutageSource,
)

FIXTURES = Path(__file__).parent / "fixtures" / "telecom"


def fixture_text(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


# 🕐 2026-12-02 10:00 JST に固定 (ドコモの発生日キーの検証用)
NOW = datetime(2026, 12, 2, 1, 0, 0, tzinfo=timezone.utc)
NOW_ISO = "2026-12-02T01:00:00.000Z"
SOFTBANK_PREV_YEAR_URL = f"{SOFTBANK_IMPORTANT_API_URL}&year=2025"
EMPTY_SB_JSON = '{"total_count":0,"data":[]}'


def stub_fetch(pages: dict):
    def fetch(url: str) -> str:
        if url not in pages:
            raise Exception(f"unexpected url: {url}")
        v = pages[url]
        if isinstance(v, Exception):
            raise v
        return v

    return fetch


def base_pages() -> dict:
    """実フィクスチャで埋めた素の状態 (ドコモ全正常・楽天と
    ソフトバンクは全案件復旧済み = 下書きゼロが正解の状態)。"""
    return {
        DOCOMO_STATUS_URL: fixture_text("telecom-docomo-status.html"),
        RAKUTEN_FAILURE_LIST_URL: fixture_text("telecom-rakuten-list.html"),
        SOFTBANK_IMPORTANT_API_URL: fixture_text("telecom-softbank-list.json"),
        SOFTBANK_PREV_YEAR_URL: EMPTY_SB_JSON,
    }


def make_source(pages: dict) -> TelecomOutageSource:
    return TelecomOutageSource(fetch_text=stub_fetch(pages), now=lambda: NOW)


class BaseStateTest(unittest.TestCase):
    def test_素の状態_全事業者が健全で下書きは無い(self):
        snap = make_source(base_pages()).fetch_snapshots()
        self.assertEqual(sorted(snap.fetched_scopes), ["docomo", "rakuten", "softbank"])
        self.assertEqual(snap.failures, [])
        self.assertEqual(snap.drafts, [])


class DocomoLifecycleTest(unittest.TestCase):
    def test_地域ブロックの発生_継続_復旧を追う(self):
        pages = base_pages()
        source = make_source(pages)
        source.fetch_snapshots()

        # 📶 関東・甲信越で障害 (合成フィクスチャ: 東京 down / 神奈川 degraded)
        pages[DOCOMO_STATUS_URL] = fixture_text("telecom-docomo-status-outage.html")
        occurred = source.fetch_snapshots()
        docomo_drafts = [d for d in occurred.drafts if d.carrier == "docomo"]
        self.assertEqual(len(docomo_drafts), 1)
        draft = docomo_drafts[0]
        self.assertEqual(draft.key, "telecom-outage:docomo:kanto-koshinetsu:20261202")
        self.assertEqual(draft.status, "down")
        self.assertEqual(
            [a.to_dict() for a in draft.areas],
            [
                {"name": "東京都", "status": "down"},
                {"name": "神奈川県", "status": "degraded"},
            ],
        )
        self.assertEqual(draft.started_at, NOW_ISO)
        self.assertIn("東京都:", draft.detail)

        # 🔁 継続中は同じキー・同じ開始時刻で下書きが出続ける
        continuing = source.fetch_snapshots()
        again = [d for d in continuing.drafts if d.carrier == "docomo"]
        self.assertEqual(len(again), 1)
        self.assertEqual(again[0].key, draft.key)
        self.assertEqual(again[0].started_at, draft.started_at)

        # ✅ 全県正常へ戻ると復旧の下書きが1回だけ出る
        pages[DOCOMO_STATUS_URL] = fixture_text("telecom-docomo-status.html")
        recovered = source.fetch_snapshots()
        rec_drafts = [d for d in recovered.drafts if d.carrier == "docomo"]
        self.assertEqual(len(rec_drafts), 1)
        self.assertEqual(rec_drafts[0].status, "recovered")
        self.assertEqual(rec_drafts[0].key, draft.key)
        self.assertEqual(
            [a.to_dict() for a in rec_drafts[0].areas],
            [a.to_dict() for a in draft.areas],
        )
        after = source.fetch_snapshots()
        self.assertEqual(len([d for d in after.drafts if d.carrier == "docomo"]), 0)


# 📄 楽天モバイルの合成ページ (実ページと同じ構造)
RAKUTEN_DETAIL_URL = f"{RAKUTEN_FAILURE_DETAIL_BASE}5001/"


def rakuten_list(title: str) -> str:
    return f'<html><body><a href="/information/failure/5001/">{title}</a></body></html>'


RAKUTEN_DETAIL_ACTIVE = """<html><body>
<p style="text-align:right;">2026年12月2日</p>
<p>1. 日時<br>2026年12月2日（水）午前9時00分頃から<br>2. 影響エリア<br>東京都の一部地域<br>3. 対象サービスと影響<br>・データ通信（4G・5G）</p>
</body></html>"""
RAKUTEN_DETAIL_RECOVERED = RAKUTEN_DETAIL_ACTIVE.replace(
    "2026年12月2日（水）午前9時00分頃から",
    "2026年12月2日（水）午前9時00分頃から2026年12月2日（水）午後3時26分まで",
)


class RakutenLifecycleTest(unittest.TestCase):
    def test_発生_訂正_復旧のライフサイクルを追う(self):
        pages = base_pages()
        pages[RAKUTEN_FAILURE_LIST_URL] = rakuten_list(
            "通信サービスがご利用できない状況について（12月2日午前10時00分時点）"
        )
        pages[RAKUTEN_DETAIL_URL] = RAKUTEN_DETAIL_ACTIVE
        source = make_source(pages)

        occurred = source.fetch_snapshots()
        drafts = [d for d in occurred.drafts if d.carrier == "rakuten"]
        self.assertEqual(len(drafts), 1)
        self.assertEqual(drafts[0].key, "telecom-outage:rakuten:5001")
        self.assertEqual(drafts[0].status, "down")
        self.assertEqual(drafts[0].started_at, "2026-12-02T00:00:00.000Z")
        self.assertIsNone(drafts[0].ended_at)
        self.assertEqual(
            [a.to_dict() for a in drafts[0].areas], [{"name": "東京都の一部地域"}]
        )
        self.assertEqual(drafts[0].reported_at, "2026-12-01T15:00:00.000Z")

        # 【訂正】でタイトルが変わると詳細を取り直す (内容は同じ)
        pages[RAKUTEN_FAILURE_LIST_URL] = rakuten_list(
            "【訂正】通信サービスがご利用できない状況について（12月2日午後1時00分時点）"
        )
        corrected = source.fetch_snapshots()
        self.assertEqual(len([d for d in corrected.drafts if d.carrier == "rakuten"]), 1)

        # 【復旧】で詳細の終了時刻つきの復旧下書きが出て、追跡が終わる
        pages[RAKUTEN_FAILURE_LIST_URL] = rakuten_list(
            "【復旧】通信サービスがご利用できない状況について（12月2日午後3時30分時点）"
        )
        pages[RAKUTEN_DETAIL_URL] = RAKUTEN_DETAIL_RECOVERED
        recovered = source.fetch_snapshots()
        rec_drafts = [d for d in recovered.drafts if d.carrier == "rakuten"]
        self.assertEqual(len(rec_drafts), 1)
        self.assertEqual(rec_drafts[0].status, "recovered")
        self.assertEqual(rec_drafts[0].ended_at, "2026-12-02T06:26:00.000Z")
        after = source.fetch_snapshots()
        self.assertEqual(len([d for d in after.drafts if d.carrier == "rakuten"]), 0)


# 📄 ソフトバンクの合成ページ (実 API / 実詳細と同じ構造)
SB_DETAIL_URL = "https://www.softbank.jp/mobile/info/personal/important/20261202-01/"


def sb_list(title: str) -> str:
    return json.dumps(
        {
            "total_count": 1,
            "data": [
                {
                    "month": "202612",
                    "list": [
                        {
                            "date": "20261202",
                            "display_date": "2026年12月2日",
                            "title": title,
                            "url": "/mobile/info/personal/important/20261202-01/",
                            "target": "",
                            "size": "",
                            "is_new": True,
                            "is_top": True,
                        }
                    ],
                }
            ],
        },
        ensure_ascii=False,
    )


SB_DETAIL_ACTIVE = '<html><body><p>掲載日：2026年12月2日</p><div class="h3_wrap"><h3>１．日時 </h3></div><br>2026年12月2日(水)午前8時30分頃から<br><div class="h3_wrap"><h3>２．影響エリア </h3></div><br>以下エリアの一部で影響が発生しております。<br>大阪府　　大阪市<br><div class="h3_wrap"><h3>３．対象サービスと影響 </h3></div><br>・ソフトバンクの携帯電話サービス<br><div class="h3_wrap"><h3>５．原因 </h3></div><br>設備故障</body></html>'
SB_DETAIL_RECOVERED = SB_DETAIL_ACTIVE.replace(
    "午前8時30分頃から",
    "午前8時30分頃から2026年12月2日(水)午後2時15分",
)


class SoftbankLifecycleTest(unittest.TestCase):
    def test_一覧jsonと詳細で発生_復旧を追う(self):
        pages = base_pages()
        pages[SOFTBANK_IMPORTANT_API_URL] = sb_list(
            "携帯電話サービスがご利用しづらい状況について（12月2日午前10時00分時点）"
        )
        pages[SB_DETAIL_URL] = SB_DETAIL_ACTIVE
        source = make_source(pages)

        occurred = source.fetch_snapshots()
        drafts = [d for d in occurred.drafts if d.carrier == "softbank"]
        self.assertEqual(len(drafts), 1)
        self.assertEqual(drafts[0].key, "telecom-outage:softbank:20261202-01")
        self.assertEqual(drafts[0].status, "degraded")
        self.assertEqual(drafts[0].started_at, "2026-12-01T23:30:00.000Z")
        self.assertEqual(
            [a.to_dict() for a in drafts[0].areas], [{"name": "大阪府 大阪市"}]
        )
        self.assertIn("原因: 設備故障", drafts[0].detail)

        pages[SOFTBANK_IMPORTANT_API_URL] = sb_list(
            "【復旧】携帯電話サービスがご利用しづらい状況について（12月2日午後2時30分時点）"
        )
        pages[SB_DETAIL_URL] = SB_DETAIL_RECOVERED
        recovered = source.fetch_snapshots()
        rec_drafts = [d for d in recovered.drafts if d.carrier == "softbank"]
        self.assertEqual(len(rec_drafts), 1)
        self.assertEqual(rec_drafts[0].status, "recovered")
        self.assertEqual(rec_drafts[0].ended_at, "2026-12-02T05:15:00.000Z")


class FailureIsolationTest(unittest.TestCase):
    def test_1社の失敗はそのスコープだけを落とし他社を巻き込まない(self):
        pages = base_pages()
        pages[DOCOMO_STATUS_URL] = Exception("fetch failed")
        pages[RAKUTEN_FAILURE_LIST_URL] = "<html><body>形の変わったページ</body></html>"
        pages[SOFTBANK_PREV_YEAR_URL] = Exception("fetch failed")
        snap = make_source(pages).fetch_snapshots()
        self.assertEqual(snap.fetched_scopes, [])
        self.assertEqual(
            sorted(f.scope for f in snap.failures), ["docomo", "rakuten", "softbank"]
        )
        self.assertEqual(snap.drafts, [])

    def test_新規案件の詳細が取れなくても事業者スコープは健全なまま(self):
        pages = base_pages()
        pages[RAKUTEN_FAILURE_LIST_URL] = rakuten_list(
            "通信サービスがご利用できない状況について（12月2日午前10時00分時点）"
        )
        pages[RAKUTEN_DETAIL_URL] = Exception("fetch failed")
        snap = make_source(pages).fetch_snapshots()
        self.assertIn("rakuten", snap.fetched_scopes)
        self.assertEqual(snap.failures, [])
        # ⚠️ 詳細が無い案件は下書きを作らない (発生とも復旧とも誤読しない)
        self.assertEqual(len([d for d in snap.drafts if d.carrier == "rakuten"]), 0)


if __name__ == "__main__":
    unittest.main()
