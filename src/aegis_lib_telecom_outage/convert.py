"""通信障害情報ページの変換 (通信事業者 → 構造化データ) (Python 版)。

Node 版 aegis-lib-telecom-outage の convert.ts の移植。公開関数・
検証規則・失敗理由の文面は Node 版と一致させ、同一フィクスチャに
対する出力の一致を tests/test_contract.py で固定している
(言語間契約)。

📌 通信事業者の障害情報は統一形式が無く、事業者ごとに公開ページの
形が違う。本モジュールは事業者ごとのパーサを持ち、「キャリア ×
案件」の下書き材料へそろえる (判断記録 28)。
📌 解釈健全性 (parse-health) が要: ページの形が変わって基準から
外れた場合は ok=False を返し、呼び出し側 (source) はその事業者の
更新を見送る。壊れた解釈を「全復旧」と誤読させないための番人で
ある (停電情報と同じ作法)。
📌 内容の規律: イベントへ載せるのは事実 (事業者・エリア・状態・
時刻) と公式詳細 URL のみ。自由文の長文は転載せず、対象サービス・
原因などの短い抜粋だけを上限付きで持つ。

⚠️ JavaScript との表現差 (契約テストで固定している範囲外):
- 正規表現の \\d は JavaScript では ASCII 数字のみを指すため、
  本移植では [0-9] と明示して揃えている
- 日時の ISO 化は JavaScript の Date.UTC + toISOString と同じ
  計算 (JST の壁時計 → UTC) を datetime で再現している
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Generic, Literal, TypeVar

from .types import TelecomOutageStatus

T = TypeVar("T")


@dataclass
class TelecomParse(Generic[T]):
    """パース結果 (Node 版の判別共用体 {ok, value} | {ok, reason} 相当)。"""

    ok: bool
    value: T | None = None
    reason: str | None = None


def _fail(reason: str) -> TelecomParse:
    return TelecomParse(ok=False, reason=reason)


def html_to_text(html: str) -> str:
    """HTML 断片をプレーンテキストへ (タグ除去 + 実体参照の復号 +
    空白の正規化)。行の区切りは呼び出し側が <br> などを先に改行へ
    置換してから渡す前提。"""
    text = re.sub(r"<[^>]*>", "", html)
    text = (
        text.replace("&nbsp;", " ")
        .replace("&lt;", "<")
        .replace("&gt;", ">")
        .replace("&quot;", '"')
        .replace("&#39;", "'")
        .replace("&amp;", "&")
    )
    return re.sub(r"[ \t　]+", " ", text).strip()


def html_to_lines(html: str) -> list[str]:
    """HTML 全体を行の配列へ (<br> とブロック要素の閉じタグを改行
    として扱う。script / style の中身は本文ではないため先に
    取り除く)。"""
    with_breaks = re.sub(r"<script[\s\S]*?</script>", "", html, flags=re.IGNORECASE)
    with_breaks = re.sub(r"<style[\s\S]*?</style>", "", with_breaks, flags=re.IGNORECASE)
    with_breaks = re.sub(r"<br\s*/?>", "\n", with_breaks, flags=re.IGNORECASE)
    with_breaks = re.sub(r"</(p|div|h[0-9]|li|tr)>", "\n", with_breaks, flags=re.IGNORECASE)
    return [line for line in (html_to_text(raw) for raw in with_breaks.split("\n")) if line != ""]


def bound_text(text: str, max_len: int) -> str:
    """抜粋テキストの上限 (末尾は省略記号で締める)。"""
    t = re.sub(r"\s+", " ", text).strip()
    return t if len(t) <= max_len else t[: max_len - 1] + "…"


def _half_width_digits(s: str) -> str:
    """全角数字を半角へ (ソフトバンクの見出し「１．日時」対策)。"""
    return "".join(chr(ord(c) - 0xFEE0) if "０" <= c <= "９" else c for c in s)


def _to_iso_z(dt: datetime) -> str:
    """JavaScript の Date#toISOString と同じ表記 (ミリ秒3桁 + Z)。"""
    dt = dt.astimezone(timezone.utc)
    return dt.strftime("%Y-%m-%dT%H:%M:%S.") + f"{dt.microsecond // 1000:03d}Z"


# 🕐 日本語日時 (例: 2026年11月21日(土)午前7時00分頃 /
# 2026年11月24日（火）午後8時26分) を ISO 8601 (JST) へ変換する
_JP_DATETIME_RE = re.compile(
    r"([0-9]{4})年([0-9]{1,2})月([0-9]{1,2})日(?:[（(][^）)]*[）)])?\s*"
    r"(午前|午後)\s*([0-9]{1,2})時(?:\s*([0-9]{1,2})分)?"
)


def find_japanese_date_times(text: str) -> list[str]:
    """テキスト中の日本語日時をすべて ISO 8601 (JST) で返す
    (「AからBまで」の範囲表現の解釈に使う)。"""
    out: list[str] = []
    for m in _JP_DATETIME_RE.finditer(text):
        year, month, day = int(m.group(1)), int(m.group(2)), int(m.group(3))
        pm = m.group(4) == "午後"
        hour = int(m.group(5)) % 12
        if pm:
            hour += 12
        minute = int(m.group(6)) if m.group(6) else 0
        # JST (UTC+9) の壁時計を UTC へ直して ISO 化する
        wall = datetime(year, month, day, hour, minute, tzinfo=timezone.utc)
        out.append(_to_iso_z(wall - timedelta(hours=9)))
    return out


def parse_japanese_date_time(text: str) -> str | None:
    """テキスト中の最初の日本語日時を ISO 8601 (JST) で返す。
    見つからなければ None。"""
    all_ = find_japanese_date_times(text)
    return all_[0] if all_ else None


def parse_japanese_date(text: str) -> str | None:
    """日付のみ (例: 2026年11月25日) を ISO 8601 (JST 0時) へ。"""
    m = re.search(r"([0-9]{4})年([0-9]{1,2})月([0-9]{1,2})日", text)
    if not m:
        return None
    wall = datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)), tzinfo=timezone.utc)
    return _to_iso_z(wall - timedelta(hours=9))


def status_from_incident_title(title: str) -> TelecomOutageStatus:
    """タイトルからの状態判定 (楽天モバイル / ソフトバンク共通)。

    【復旧】マーカーがあれば復旧。「ご利用できない / ご利用
    いただけない」を含めば down、それ以外 (しづらい のみ等) は
    degraded とする。"""
    if "【復旧】" in title:
        return "recovered"
    if "ご利用できない" in title or "ご利用いただけない" in title:
        return "down"
    return "degraded"


def extract_numbered_sections(
    lines: list[str], wanted: tuple[str, ...] | list[str]
) -> dict[str, list[str]]:
    """詳細ページの番号付きセクション (「1. 日時」など) を見出し名
    → 本文行の配列へ分解する。対象セクション以外は捨てる。"""
    sections: dict[str, list[str]] = {}
    current: str | None = None
    for raw_line in lines:
        line = _half_width_digits(raw_line)
        m = re.match(r"^[0-9]+\s*[.．]\s*(.+)$", line)
        if m:
            name = m.group(1).strip()
            current = name if name in wanted else None
            if current and current not in sections:
                sections[current] = []
            continue
        if current:
            bucket = sections[current]
            # 📌 ページ末尾の共通部品 (パンくず等) を際限なく拾わない
            # よう、1セクションの行数に上限を設ける
            if len(bucket) < 40:
                bucket.append(raw_line)
    return sections


def areas_from_section(lines: list[str]) -> list[str]:
    """エリアセクションの行をエリア名の配列へ (導入文・注記・他社
    ページへの誘導文はエリア名ではないため除く)。"""
    kept = [
        line
        for line in lines
        if not line.startswith("以下")
        and not line.startswith("対象地域")
        and not line.startswith("※")
        and "ご確認ください" not in line
    ]
    return [t for t in (bound_text(line, 200) for line in kept) if t != ""][:30]


def detail_from_sections(
    services_lines: list[str] | None, cause_lines: list[str] | None
) -> str:
    """対象サービスセクション + 原因から概要テキストを作る
    (事実の短い抜粋のみ。ボイラープレートは含めない)。"""
    parts: list[str] = []
    if services_lines is not None:
        bullets = []
        for line in services_lines:
            if (
                line.startswith("以下")
                or line == "対象サービス："
                or line.startswith("影響：")
                or line in ("トップ", "お知らせ", "障害情報のお知らせ")
                or line.startswith("【")
                or "ご迷惑をおかけ" in line
                or "申し上げます" in line
            ):
                continue
            cleaned = re.sub(r"^・", "", line).strip()
            if cleaned != "":
                bullets.append(cleaned)
        bullets = bullets[:12]
        if bullets:
            parts.append(f"対象サービス: {'、'.join(bullets)}")
    if cause_lines:
        cause = " ".join(cause_lines).strip()
        if cause:
            parts.append(f"原因: {cause}")
    return bound_text(" / ".join(parts), 300)


@dataclass
class ParsedIncidentDetail:
    """詳細ページの共通解釈結果 (楽天モバイル / ソフトバンク)。"""

    # 🕐 掲載日 (ISO 8601。取れなければ None)
    published_at: str | None
    # 🕐 発生時刻 (「日時」セクションの範囲の開始。取れなければ None)
    started_at: str | None
    # 🕐 復旧時刻 (範囲の終了、または「復旧日時」セクション)
    ended_at: str | None
    # 📍 影響エリアの行
    areas: list[str]
    # 📝 概要 (対象サービス・原因の短い抜粋)
    detail: str

    def to_dict(self) -> dict:
        return {
            "publishedAt": self.published_at,
            "startedAt": self.started_at,
            "endedAt": self.ended_at,
            "areas": list(self.areas),
            "detail": self.detail,
        }


def _detail_from_lines(lines: list[str], published_at: str | None) -> ParsedIncidentDetail:
    sections = extract_numbered_sections(
        lines, ["日時", "影響エリア", "対象サービスと影響", "復旧日時", "原因"]
    )
    range_ = find_japanese_date_times(" ".join(sections.get("日時", [])))
    recovery = parse_japanese_date_time(" ".join(sections.get("復旧日時", [])))
    return ParsedIncidentDetail(
        published_at=published_at,
        started_at=range_[0] if range_ else None,
        ended_at=recovery if recovery is not None else (range_[1] if len(range_) > 1 else None),
        areas=areas_from_section(sections.get("影響エリア", [])),
        detail=detail_from_sections(sections.get("対象サービスと影響"), sections.get("原因")),
    )


# ==========================================
# 📶 NTTドコモ: 地域別ステータスページ
# ==========================================
# 📌 https://www.docomo.ne.jp/info/status/ は単一ページに
# 9地域 × 47都道府県の状態アイコン (img_good = 正常 /
# img_nogood_1・img_nogood_2 = ご利用しづらい / img_bad =
# ご利用いただけない) と備考欄を持つサーバーレンダリング。
# 解釈健全性は「47都道府県が既知のアイコンで過不足なく
# そろうこと」を基準にする (2026-12-02 に実ページで確認)。


@dataclass
class DocomoRegion:
    """地域ブロック (ページの見出し順)。"""

    id: str
    name: str
    prefectures: list[str]


DOCOMO_REGIONS: list[DocomoRegion] = [
    DocomoRegion("hokkaido", "北海道", ["北海道"]),
    DocomoRegion("tohoku", "東北", ["青森県", "岩手県", "宮城県", "秋田県", "山形県", "福島県"]),
    DocomoRegion(
        "kanto-koshinetsu",
        "関東・甲信越",
        ["茨城県", "栃木県", "群馬県", "埼玉県", "千葉県", "東京都", "神奈川県", "新潟県", "山梨県", "長野県"],
    ),
    DocomoRegion("tokai", "東海", ["岐阜県", "静岡県", "愛知県", "三重県"]),
    DocomoRegion("hokuriku", "北陸", ["富山県", "石川県", "福井県"]),
    DocomoRegion("kansai", "関西", ["滋賀県", "京都府", "大阪府", "兵庫県", "奈良県", "和歌山県"]),
    DocomoRegion("chugoku", "中国", ["鳥取県", "島根県", "岡山県", "広島県", "山口県"]),
    DocomoRegion("shikoku", "四国", ["徳島県", "香川県", "愛媛県", "高知県"]),
    DocomoRegion(
        "kyushu-okinawa",
        "九州・沖縄",
        ["福岡県", "佐賀県", "長崎県", "熊本県", "大分県", "宮崎県", "鹿児島県", "沖縄県"],
    ),
]

# 🗾 都道府県名 → 地域ブロックの逆引き
DOCOMO_PREFECTURE_REGION: dict[str, DocomoRegion] = {
    p: r for r in DOCOMO_REGIONS for p in r.prefectures
}

# 📶 県単位の状態 (good = 正常)
DocomoPrefectureStatus = Literal["good", "degraded", "down"]


@dataclass
class ParsedDocomoPrefecture:
    name: str
    region_id: str
    region_name: str
    status: DocomoPrefectureStatus
    # 📝 備考欄の自由文 (正常時でも入ることがある。障害時の
    # 下書きでは影響県分だけを短く連結して使う)
    remark: str

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "regionId": self.region_id,
            "regionName": self.region_name,
            "status": self.status,
            "remark": self.remark,
        }


_DOCOMO_ICON_STATUS: dict[str, DocomoPrefectureStatus] = {
    "img_good": "good",
    "img_nogood_1": "degraded",
    "img_nogood_2": "degraded",
    "img_bad": "down",
}

_DOCOMO_ROW_RE = re.compile(
    r'<th headers="cell-name[0-9]+"[^>]*>([^<]+)</th>\s*'
    r'<td headers="cell-status[0-9]+"[^>]*>\s*<img[^>]*src="[^"]*?/(img_[a-z0-9_]+)\.png"[^>]*>\s*</td>\s*'
    r'<td headers="cell-remarks[0-9]+"[^>]*>([\s\S]*?)</td>'
)


def parse_docomo_status_page(html: str) -> TelecomParse[list[ParsedDocomoPrefecture]]:
    """ドコモのステータスページ全体を解釈する。"""
    by_name: dict[str, ParsedDocomoPrefecture] = {}
    for m in _DOCOMO_ROW_RE.finditer(html):
        name = m.group(1).strip()
        region = DOCOMO_PREFECTURE_REGION.get(name)
        if region is None:
            return _fail(f"未知の都道府県行です: {name}")
        status = _DOCOMO_ICON_STATUS.get(m.group(2))
        if status is None:
            return _fail(f"未知の状態アイコンです: {m.group(2)} ({name})")
        if name in by_name:
            return _fail(f"都道府県行が重複しています: {name}")
        by_name[name] = ParsedDocomoPrefecture(
            name=name,
            region_id=region.id,
            region_name=region.name,
            status=status,
            remark=html_to_text(re.sub(r"<br\s*/?>", " ", m.group(3), flags=re.IGNORECASE)),
        )
    if len(by_name) != len(DOCOMO_PREFECTURE_REGION):
        return _fail(
            f"都道府県行が {len(by_name)} 件しか取れませんでした "
            f"(基準 {len(DOCOMO_PREFECTURE_REGION)} 件)"
        )
    return TelecomParse(ok=True, value=list(by_name.values()))


# ==========================================
# 📶 楽天モバイル: 障害情報の一覧と詳細
# ==========================================
# 📌 一覧 https://network.mobile.rakuten.co.jp/information/failure/
# はサーバーレンダリングで、案件ごとの詳細ページへのリンクと
# 【復旧】【訂正】マーカー付きタイトルを持つ。詳細ページは
# 「1. 日時」「2. 影響エリア」「3. 対象サービスと影響」の
# 番号付きセクションで構造化されている (2026-12-02 に実物で確認)。


@dataclass
class ParsedRakutenListItem:
    # 🔢 案件 ID (詳細ページ URL の数値部分)
    id: str
    # 🏷️ タイトル (【復旧】【訂正】マーカーを含む)
    title: str
    # 📶 タイトルからの状態
    status: TelecomOutageStatus
    # 🌐 詳細ページの URL (絶対)
    url: str

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "title": self.title,
            "status": self.status,
            "url": self.url,
        }


RAKUTEN_FAILURE_LIST_URL = "https://network.mobile.rakuten.co.jp/information/failure/"
RAKUTEN_FAILURE_DETAIL_BASE = "https://network.mobile.rakuten.co.jp/information/failure/"

_RAKUTEN_ITEM_RE = re.compile(r'<a href="/information/failure/([0-9]+)/"[^>]*>([\s\S]*?)</a>')


def parse_rakuten_failure_list(html: str) -> TelecomParse[list[ParsedRakutenListItem]]:
    """楽天モバイルの障害情報一覧を解釈する。"""
    items: list[ParsedRakutenListItem] = []
    seen: set[str] = set()
    for m in _RAKUTEN_ITEM_RE.finditer(html):
        id_ = m.group(1)
        if id_ in seen:
            continue
        title = html_to_text(m.group(2))
        if title == "":
            continue
        seen.add(id_)
        items.append(
            ParsedRakutenListItem(
                id=id_,
                title=title,
                status=status_from_incident_title(title),
                url=f"{RAKUTEN_FAILURE_DETAIL_BASE}{id_}/",
            )
        )
    if len(items) == 0:
        return _fail("障害情報の案件が1件も取れませんでした")
    return TelecomParse(ok=True, value=items)


def parse_rakuten_failure_detail(html: str) -> TelecomParse[ParsedIncidentDetail]:
    """楽天モバイルの障害情報詳細を解釈する。"""
    lines = html_to_lines(html)
    sections = extract_numbered_sections(lines, ["日時"])
    if "日時" not in sections:
        return _fail("詳細ページに「日時」セクションがありません")
    # 📅 掲載日は右寄せの日付行 (例: 2026年11月21日)
    published_at: str | None = None
    pub_match = re.search(
        r'<p style="text-align:right;">\s*([0-9]{4}年[0-9]{1,2}月[0-9]{1,2}日)\s*</p>', html
    )
    if pub_match:
        published_at = parse_japanese_date(pub_match.group(1))
    return TelecomParse(ok=True, value=_detail_from_lines(lines, published_at))


# ==========================================
# 📶 ソフトバンク: お知らせ JSON API と重要なお知らせ詳細
# ==========================================
# 📌 障害情報の一覧ページは JS アプリ (news/v2) で、アプリ本体が
# 読む JSON API が https://www.softbank.jp/scsystem/api/CreateJson/
# (category=mobile & sub_category=important)。詳細ページ
# /mobile/info/personal/important/<発生日>-<連番>/ は
# サーバーレンダリングで「１．日時」「２．影響エリア」
# 「３．対象サービスと影響」「４．復旧日時」「５．原因」の
# 番号付きセクションを持つ (2026-12-02 に実物で確認)。

SOFTBANK_IMPORTANT_API_URL = (
    "https://www.softbank.jp/scsystem/api/CreateJson/"
    "?category=mobile&sub_category=important&label=&language=ja-JP"
)
SOFTBANK_SITE_BASE = "https://www.softbank.jp"


@dataclass
class ParsedSoftbankListItem:
    # 🔢 案件 ID (詳細ページ URL の <発生日YYYYMMDD>-<連番>)
    id: str
    # 🏷️ タイトル (【復旧】マーカーを含む)
    title: str
    # 📶 タイトルからの状態
    status: TelecomOutageStatus
    # 🕐 掲載・更新日 (YYYYMMDD。API の date フィールド)
    date: str
    # 🌐 詳細ページの URL (絶対)
    url: str

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "title": self.title,
            "status": self.status,
            "date": self.date,
            "url": self.url,
        }


def parse_softbank_important_list(json_text: str) -> TelecomParse[list[ParsedSoftbankListItem]]:
    """ソフトバンクの重要なお知らせ JSON を解釈する。"""
    try:
        root = json.loads(json_text)
    except ValueError:
        return _fail("重要なお知らせ JSON を解釈できませんでした")
    obj = root if isinstance(root, dict) else {}
    total_count = obj.get("total_count")
    data = obj.get("data")
    if (
        not isinstance(total_count, (int, float))
        or isinstance(total_count, bool)
        or not isinstance(data, list)
    ):
        return _fail("重要なお知らせ JSON の形が想定と違います (total_count / data がありません)")
    items: list[ParsedSoftbankListItem] = []
    seen: set[str] = set()
    for month_entry in data:
        lst = month_entry.get("list") if isinstance(month_entry, dict) else None
        if not isinstance(lst, list):
            return _fail("重要なお知らせ JSON の月別 list が配列ではありません")
        for raw in lst:
            item = raw if isinstance(raw, dict) else {}
            title, url = item.get("title"), item.get("url")
            if not isinstance(title, str) or not isinstance(url, str):
                return _fail("重要なお知らせ JSON の項目に title / url がありません")
            id_match = re.search(r"/important/([0-9]{8}-[0-9]+)/?$", url)
            if not id_match:
                return _fail(f"重要なお知らせの URL 形式が想定と違います: {url}")
            id_ = id_match.group(1)
            if id_ in seen:
                continue
            seen.add(id_)
            date = item.get("date")
            items.append(
                ParsedSoftbankListItem(
                    id=id_,
                    title=title,
                    status=status_from_incident_title(title),
                    date=date if isinstance(date, str) else "",
                    url=f"{SOFTBANK_SITE_BASE}{url if url.endswith('/') else url + '/'}",
                )
            )
    if len(items) != total_count:
        return _fail(
            f"重要なお知らせの件数が一致しません (total_count {total_count} / 実際 {len(items)})"
        )
    return TelecomParse(ok=True, value=items)


def parse_softbank_important_detail(html: str) -> TelecomParse[ParsedIncidentDetail]:
    """ソフトバンクの重要なお知らせ詳細を解釈する。"""
    lines = html_to_lines(html)
    sections = extract_numbered_sections(lines, ["日時"])
    if "日時" not in sections:
        return _fail("詳細ページに「日時」セクションがありません")
    pub_match = re.search(r"掲載日[：:]\s*([0-9]{4}年[0-9]{1,2}月[0-9]{1,2}日)", html_to_text(html))
    return TelecomParse(
        ok=True,
        value=_detail_from_lines(
            lines, parse_japanese_date(pub_match.group(1)) if pub_match else None
        ),
    )
