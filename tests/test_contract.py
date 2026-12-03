"""契約テスト: Node 版 aegis-lib-telecom-outage との出力一致
(言語間契約)。

tests/fixtures/expected/ は Node 版 (dist ビルド) の変換器を実
フィクスチャへ通して得た出力そのもの。Python 版の出力
(to_dict() の辞書) がこれと完全一致することを固定する。
期待値の再生成は Node 版リポジトリで変換器をビルドし、
dist/src/convert.js の各 parse 関数の戻り値 (value) を JSON 化
する (手順は README 参照)。

📌 表現差の扱い:
- フィールド名は Node 版と同じ camelCase (to_dict が変換する)
- エリアの status は Node 版のオブジェクトでキーが無い場合
  (undefined) は to_dict() でもキーを出さない
"""

import json
import unittest
from pathlib import Path

import _bootstrap  # noqa: F401
from aegis_lib_telecom_outage import (
    parse_docomo_status_page,
    parse_rakuten_failure_detail,
    parse_rakuten_failure_list,
    parse_softbank_important_detail,
    parse_softbank_important_list,
)

FIXTURES = Path(__file__).parent / "fixtures"
TELECOM = FIXTURES / "telecom"
EXPECTED = FIXTURES / "expected"


def load_text(base: Path, name: str) -> str:
    return (base / name).read_text(encoding="utf-8")


def load_json(base: Path, name: str):
    return json.loads(load_text(base, name))


class NodeContractTest(unittest.TestCase):
    def test_ドコモ全県正常ページが_node版と完全一致する(self):
        parsed = parse_docomo_status_page(load_text(TELECOM, "telecom-docomo-status.html"))
        self.assertTrue(parsed.ok)
        assert parsed.value is not None
        actual = [p.to_dict() for p in parsed.value]
        self.assertEqual(actual, load_json(EXPECTED, "docomo-status.json"))

    def test_ドコモ障害ありページが_node版と完全一致する(self):
        parsed = parse_docomo_status_page(
            load_text(TELECOM, "telecom-docomo-status-outage.html")
        )
        self.assertTrue(parsed.ok)
        assert parsed.value is not None
        actual = [p.to_dict() for p in parsed.value]
        self.assertEqual(actual, load_json(EXPECTED, "docomo-outage.json"))

    def test_楽天一覧が_node版と完全一致する(self):
        parsed = parse_rakuten_failure_list(load_text(TELECOM, "telecom-rakuten-list.html"))
        self.assertTrue(parsed.ok)
        assert parsed.value is not None
        actual = [i.to_dict() for i in parsed.value]
        self.assertEqual(actual, load_json(EXPECTED, "rakuten-list.json"))

    def test_楽天詳細が_node版と完全一致する(self):
        parsed = parse_rakuten_failure_detail(
            load_text(TELECOM, "telecom-rakuten-detail.html")
        )
        self.assertTrue(parsed.ok)
        assert parsed.value is not None
        self.assertEqual(parsed.value.to_dict(), load_json(EXPECTED, "rakuten-detail.json"))

    def test_ソフトバンク一覧が_node版と完全一致する(self):
        parsed = parse_softbank_important_list(
            load_text(TELECOM, "telecom-softbank-list.json")
        )
        self.assertTrue(parsed.ok)
        assert parsed.value is not None
        actual = [i.to_dict() for i in parsed.value]
        self.assertEqual(actual, load_json(EXPECTED, "softbank-list.json"))

    def test_ソフトバンク詳細が_node版と完全一致する(self):
        parsed = parse_softbank_important_detail(
            load_text(TELECOM, "telecom-softbank-detail.html")
        )
        self.assertTrue(parsed.ok)
        assert parsed.value is not None
        self.assertEqual(
            parsed.value.to_dict(), load_json(EXPECTED, "softbank-detail.json")
        )


if __name__ == "__main__":
    unittest.main()
