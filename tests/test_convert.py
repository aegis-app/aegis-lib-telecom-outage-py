"""テスト: 通信障害情報の変換 (事業者ページ → 構造化データ)。

Node 版 aegis-lib-telecom-outage の tests/convert.test.ts の鏡像。
フィクスチャは Node 版と同一 (2026-12-02 に実ページから取得した
もの。ドコモの障害ありフィクスチャだけは、実取得 (全正常) から
東京=img_bad / 神奈川=img_nogood_1 へ書き換えた合成品であること
がファイル冒頭に明記してある)。
"""

import unittest
from pathlib import Path

import _bootstrap  # noqa: F401
from aegis_lib_telecom_outage import (
    find_japanese_date_times,
    parse_docomo_status_page,
    parse_japanese_date_time,
    parse_rakuten_failure_detail,
    parse_rakuten_failure_list,
    parse_softbank_important_detail,
    parse_softbank_important_list,
    status_from_incident_title,
)

FIXTURES = Path(__file__).parent / "fixtures" / "telecom"


def fixture_text(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


class DocomoConvertTest(unittest.TestCase):
    def test_実ページ_全県正常は47都道府県がすべて_good(self):
        parsed = parse_docomo_status_page(fixture_text("telecom-docomo-status.html"))
        self.assertTrue(parsed.ok)
        assert parsed.value is not None
        self.assertEqual(len(parsed.value), 47)
        self.assertTrue(all(p.status == "good" for p in parsed.value))
        # 📌 備考は正常時にも入ることがある (石川県)。状態とは独立
        ishikawa = next(p for p in parsed.value if p.name == "石川県")
        self.assertTrue(len(ishikawa.remark) > 0)
        self.assertEqual(ishikawa.region_id, "hokuriku")

    def test_合成の障害ありページでは影響県と地域ブロックが取れる(self):
        parsed = parse_docomo_status_page(fixture_text("telecom-docomo-status-outage.html"))
        self.assertTrue(parsed.ok)
        assert parsed.value is not None
        affected = [p for p in parsed.value if p.status != "good"]
        self.assertEqual(
            [(p.name, p.status, p.region_id) for p in affected],
            [
                ("東京都", "down", "kanto-koshinetsu"),
                ("神奈川県", "degraded", "kanto-koshinetsu"),
            ],
        )
        self.assertIn("ご利用いただけない", affected[0].remark)

    def test_行が欠けたページや未知アイコンは解釈健全性で弾く(self):
        html = fixture_text("telecom-docomo-status.html")
        truncated = parse_docomo_status_page(html[:4000])
        self.assertFalse(truncated.ok)
        # 📌 ページ冒頭の凡例にも同じアイコン名が出るため、東京都の行の
        # アイコンだけを未知のものへ差し替える
        tokyo_at = html.index("東京都")
        unknown_icon = parse_docomo_status_page(
            html[:tokyo_at] + html[tokyo_at:].replace("img_good.png", "img_weird.png", 1)
        )
        self.assertFalse(unknown_icon.ok)


class RakutenConvertTest(unittest.TestCase):
    def test_実一覧は案件idと復旧マーカーが取れる(self):
        parsed = parse_rakuten_failure_list(fixture_text("telecom-rakuten-list.html"))
        self.assertTrue(parsed.ok)
        assert parsed.value is not None
        self.assertEqual(len(parsed.value), 10)
        self.assertEqual(parsed.value[0].id, "4005")
        self.assertEqual(parsed.value[0].status, "recovered")
        self.assertEqual(
            parsed.value[0].url,
            "https://network.mobile.rakuten.co.jp/information/failure/4005/",
        )
        empty = parse_rakuten_failure_list("<html><body>メンテナンス中</body></html>")
        self.assertFalse(empty.ok)

    def test_実詳細は日時範囲と掲載日と対象サービスが取れる(self):
        parsed = parse_rakuten_failure_detail(fixture_text("telecom-rakuten-detail.html"))
        self.assertTrue(parsed.ok)
        assert parsed.value is not None
        # 2026年11月20日(金)午後11時頃 → 2026年11月24日(火)午後8時26分 (JST)
        self.assertEqual(parsed.value.started_at, "2026-11-20T14:00:00.000Z")
        self.assertEqual(parsed.value.ended_at, "2026-11-24T11:26:00.000Z")
        self.assertEqual(parsed.value.published_at, "2026-11-20T15:00:00.000Z")
        self.assertTrue(parsed.value.detail.startswith("対象サービス:"))
        # 🧹 ページ共通部品 (パンくず) は概要へ混ざらない
        self.assertNotIn("障害情報のお知らせ", parsed.value.detail)
        # 📌 この案件のエリア欄は KDDI ページへの誘導のみで、エリア名の
        # 掲載が無い (パートナー回線の案件)。空が正直な解釈
        self.assertEqual(parsed.value.areas, [])
        broken = parse_rakuten_failure_detail("<html><body>not found</body></html>")
        self.assertFalse(broken.ok)


class SoftbankConvertTest(unittest.TestCase):
    def test_実jsonは案件idタイトルurlが取れる(self):
        parsed = parse_softbank_important_list(fixture_text("telecom-softbank-list.json"))
        self.assertTrue(parsed.ok)
        assert parsed.value is not None
        self.assertEqual(len(parsed.value), 9)
        self.assertEqual(parsed.value[0].id, "20261121-01")
        self.assertEqual(parsed.value[0].status, "recovered")
        self.assertEqual(
            parsed.value[0].url,
            "https://www.softbank.jp/mobile/info/personal/important/20261121-01/",
        )

    def test_件数の不一致や壊れたjsonは解釈健全性で弾く(self):
        json_text = fixture_text("telecom-softbank-list.json")
        mismatched = parse_softbank_important_list(
            json_text.replace('"total_count":9', '"total_count":3')
        )
        self.assertFalse(mismatched.ok)
        self.assertFalse(parse_softbank_important_list("{not json").ok)
        self.assertTrue(parse_softbank_important_list('{"total_count":0,"data":[]}').ok)

    def test_実詳細はエリアと日時と復旧日時と原因が取れる(self):
        parsed = parse_softbank_important_detail(fixture_text("telecom-softbank-detail.html"))
        self.assertTrue(parsed.ok)
        assert parsed.value is not None
        # 2026年11月21日(土)午前7時00分頃 → 復旧 11月25日(水)午後4時43分 (JST)
        self.assertEqual(parsed.value.started_at, "2026-11-20T22:00:00.000Z")
        self.assertEqual(parsed.value.ended_at, "2026-11-25T07:43:00.000Z")
        self.assertEqual(parsed.value.published_at, "2026-11-24T15:00:00.000Z")
        self.assertEqual(
            parsed.value.areas,
            [
                "福島県 福島市、耶麻郡（北塩原村、猪苗代町）",
                "長野県 長野市、大町市、北安曇郡白馬村、上水内郡小川村",
                "岐阜県 高山市、飛騨市、郡上市",
            ],
        )
        self.assertIn("原因: 天候不良による停電など", parsed.value.detail)
        broken = parse_softbank_important_detail("<html><body>not found</body></html>")
        self.assertFalse(broken.ok)


class JapaneseDateTimeTest(unittest.TestCase):
    def test_日本語日時の解釈_午前午後頃範囲(self):
        self.assertEqual(
            parse_japanese_date_time("2026年11月21日(土)午前7時00分頃から"),
            "2026-11-20T22:00:00.000Z",
        )
        self.assertEqual(
            parse_japanese_date_time("2026年12月2日（水）午後12時30分時点"),
            "2026-12-02T03:30:00.000Z",
        )
        self.assertEqual(
            parse_japanese_date_time("2026年12月2日（水）午前12時05分"),
            "2026-12-01T15:05:00.000Z",
        )
        self.assertIsNone(parse_japanese_date_time("日時は未定です"))
        self.assertEqual(
            find_japanese_date_times(
                "2026年11月20日（金）午後11時頃から2026年11月24日（火）午後8時26分まで"
            ),
            ["2026-11-20T14:00:00.000Z", "2026-11-24T11:26:00.000Z"],
        )

    def test_タイトルからの状態判定(self):
        self.assertEqual(
            status_from_incident_title("【復旧】通信サービスがご利用できない状況について"),
            "recovered",
        )
        self.assertEqual(
            status_from_incident_title("通信サービスがご利用できない状況について"), "down"
        )
        self.assertEqual(
            status_from_incident_title("【訂正】通信サービスがご利用いただけない状況について"),
            "down",
        )
        self.assertEqual(
            status_from_incident_title("通信サービスがご利用しづらい状況について"), "degraded"
        )


if __name__ == "__main__":
    unittest.main()
