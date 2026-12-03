"""通信障害情報 (通信事業者の公開ページ) の取り込み (Python 版)。

Node 版 aegis-lib-telecom-outage の source.ts の移植。通信事業者
3社 (NTTドコモ / 楽天モバイル / ソフトバンク) の障害情報を巡回し、
事業者×案件の下書きを作る (判断記録 28)。変換は convert が担い、
本モジュールは巡回と下書き化、案件のライフサイクル追跡
(発生→続報→復旧) を行う。

📌 作法は有効集合型 (停電情報と同じ):
- 事業者をスコープとし、健全に取得できた事業者だけを
  fetched_scopes に入れる
- 取得・解釈に失敗した事業者は fetched_scopes から外し、呼び出し
  側が前回状態を保持する (障害を「全復旧」と誤読しない)
- 復旧した案件は status="recovered" の下書きを1回だけ出し、
  呼び出し側が最終内容で配信して閉じる

📌 事業者ごとの形:
- ドコモ: 地域別ステータスページ (単一 URL) の県別アイコンを
  地域ブロック単位に集約する。出典に発生時刻が無いため、開始日と
  検知時刻は本モジュールが地域ごとに保持する
- 楽天モバイル / ソフトバンク: 案件一覧 (楽天は HTML、ソフトバンク
  は一覧アプリが読む JSON API) のタイトルマーカーでライフサイクル
  を追い、詳細ページの構造化セクション (日時 / 影響エリア /
  対象サービス / 原因) から事実だけを抜く。詳細の取得失敗はその
  案件だけを見送る (一覧が取れていれば事業者スコープは健全なまま)

⚠️ Node 版との表現差:
- 既定の取得関数は本モジュール内の実装 (urllib + 403 時 curl
  フォールバック + 送信プロキシ対応。Node 版 createFetchText と
  同じ作法・同じエラーメッセージ) を使う。aegis-lib-core (Python
  版) の fetch は最小移植のため、curl フォールバックとプロキシは
  まだ持っていない (必要とする種別の段で足す方針。本パッケージは
  当面こちらで賄う)
- ソフトバンクの当年・前年の2リクエストは Node 版が並行取得する
  のに対し、本移植は逐次取得する (結果は同一)
"""

from __future__ import annotations

import os
import subprocess
import urllib.error
import urllib.request
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone
from typing import Callable

from aegis_lib_core import USER_AGENT, log_warn

from .convert import (
    DOCOMO_REGIONS,
    RAKUTEN_FAILURE_LIST_URL,
    SOFTBANK_IMPORTANT_API_URL,
    ParsedIncidentDetail,
    TelecomParse,
    bound_text,
    parse_docomo_status_page,
    parse_rakuten_failure_detail,
    parse_rakuten_failure_list,
    parse_softbank_important_detail,
    parse_softbank_important_list,
)
from .types import (
    TelecomCarrierId,
    TelecomOutageArea,
    TelecomOutageDraft,
)

FetchText = Callable[[str], str]

_LABEL = "通信障害情報ページ"
_LOG_TAG = "telecom-outage"


class _HttpStatusError(Exception):
    """HTTP ステータス起因の取得失敗 (フォールバック判定に使う)。"""

    def __init__(self, status: int, url: str):
        super().__init__(f"{_LABEL}が {status} を返しました ({url})")
        self.status = status
        self.url = url


def _fetch_text_default(url: str) -> str:
    """ページをテキストで取得する (403 のときは curl フォール
    バック。判断記録 29)。送信プロキシ (環境変数
    A2S_OUTAGE_PROXY_URL) が設定されていれば両経路ともプロキシ
    経由にする (判断記録 31)。Node 版 createFetchText と同じ作法。"""
    proxy = os.environ.get("A2S_OUTAGE_PROXY_URL", "").strip() or None
    try:
        return _fetch_text_primary(url, proxy)
    except _HttpStatusError as err:
        if err.status != 403:
            raise
        return _fetch_text_curl(url, proxy)


def _fetch_text_primary(url: str, proxy: str | None) -> str:
    handlers: list = []
    if proxy:
        handlers.append(urllib.request.ProxyHandler({"http": proxy, "https": proxy}))
    opener = urllib.request.build_opener(*handlers)
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    try:
        with opener.open(req, timeout=15) as res:
            body: bytes = res.read(10 * 1024 * 1024 + 1)
    except urllib.error.HTTPError as e:
        raise _HttpStatusError(e.code, url) from e
    except urllib.error.URLError as e:
        raise Exception(f"{_LABEL}の取得に失敗しました ({url}): {e.reason}") from e
    except TimeoutError as e:
        raise Exception(f"{_LABEL}の取得がタイムアウトしました ({url})") from e
    if len(body) > 10 * 1024 * 1024:
        raise Exception(f"{_LABEL}の応答が大きすぎます ({url})")
    return body.decode("utf-8")


def _fetch_text_curl(url: str, proxy: str | None) -> str:
    args = ["curl", "-sS", "-f", "--max-time", "15", "-A", USER_AGENT]
    if proxy:
        args += ["-x", proxy]
    args.append(url)
    proc = subprocess.run(args, capture_output=True, timeout=30)
    if proc.returncode != 0:
        raise Exception(
            f"{_LABEL}の取得に失敗しました ({url}): curl が終了コード "
            f"{proc.returncode} で失敗しました"
        )
    return proc.stdout.decode("utf-8")


@dataclass
class TelecomOutageFailure:
    """スコープ (事業者) 単位の失敗 (呼び出し側はこの事業者の
    前回状態を保持する)。"""

    scope: str
    message: str

    def to_dict(self) -> dict:
        return {"scope": self.scope, "message": self.message}


@dataclass
class TelecomOutageSnapshots:
    drafts: list[TelecomOutageDraft] = field(default_factory=list)
    fetched_scopes: list[str] = field(default_factory=list)
    failures: list[TelecomOutageFailure] = field(default_factory=list)


# 📶 事業者の表示名
TELECOM_CARRIER_NAMES: dict[str, str] = {
    "docomo": "NTTドコモ",
    "rakuten": "楽天モバイル",
    "softbank": "ソフトバンク",
}

DOCOMO_STATUS_URL = "https://www.docomo.ne.jp/info/status/"
# 📄 楽天モバイルの一覧の追加ページ (監視中の案件が1ページ目から
# 押し出された場合にだけ辿る)
_RAKUTEN_MAX_EXTRA_PAGES = 4


def _rakuten_list_page_url(n: int) -> str:
    return f"https://network.mobile.rakuten.co.jp/information/failure/index{n}.html"


def _to_iso_z(dt: datetime) -> str:
    """JavaScript の Date#toISOString と同じ表記 (ミリ秒3桁 + Z)。"""
    dt = dt.astimezone(timezone.utc)
    return dt.strftime("%Y-%m-%dT%H:%M:%S.") + f"{dt.microsecond // 1000:03d}Z"


def _jst_date_key(d: datetime) -> str:
    """JST の日付 (YYYYMMDD)。ドコモのキー (発生日) に使う。"""
    jst = d.astimezone(timezone.utc) + timedelta(hours=9)
    return jst.strftime("%Y%m%d")


@dataclass
class _DocomoRegionState:
    key: str
    started_at: str
    areas: list[TelecomOutageArea]
    detail: str


@dataclass
class _WatchedIncident:
    title: str
    draft: TelecomOutageDraft


@dataclass
class _IncidentListItem:
    """案件一覧の1件 (事業者間でそろえた形)。"""

    id: str
    title: str
    status: str  # "degraded" | "down" | "recovered"
    url: str


class TelecomOutageSource:
    """3事業者を巡回してスナップショットを作る。"""

    def __init__(
        self,
        fetch_text: FetchText | None = None,
        now: Callable[[], datetime] | None = None,
    ):
        self._fetch_text: FetchText = fetch_text if fetch_text is not None else _fetch_text_default
        self._now: Callable[[], datetime] = now if now is not None else (lambda: datetime.now(timezone.utc))
        self._docomo_regions: dict[str, _DocomoRegionState] = {}
        self._rakuten_watch: dict[str, _WatchedIncident] = {}
        self._softbank_watch: dict[str, _WatchedIncident] = {}

    def fetch_snapshots(self) -> TelecomOutageSnapshots:
        """3事業者を巡回してスナップショットを作る。事業者単位で
        失敗を分離し、1社の障害が他社を巻き込まない。"""
        drafts: list[TelecomOutageDraft] = []
        fetched_scopes: list[str] = []
        failures: list[TelecomOutageFailure] = []
        jobs: list[tuple[TelecomCarrierId, Callable[[], list[TelecomOutageDraft]]]] = [
            ("docomo", self._fetch_docomo),
            ("rakuten", self._fetch_rakuten),
            ("softbank", self._fetch_softbank),
        ]
        for carrier, job in jobs:
            try:
                drafts.extend(job())
                fetched_scopes.append(carrier)
            except Exception as err:  # noqa: BLE001 (Node 版も Error 以外を文字列化する)
                failures.append(TelecomOutageFailure(scope=carrier, message=str(err)))
        return TelecomOutageSnapshots(
            drafts=drafts, fetched_scopes=fetched_scopes, failures=failures
        )

    # 📶 ドコモ: ステータスページを地域ブロック単位へ集約する
    def _fetch_docomo(self) -> list[TelecomOutageDraft]:
        html = self._fetch_text(DOCOMO_STATUS_URL)
        parsed = parse_docomo_status_page(html)
        if not parsed.ok or parsed.value is None:
            raise Exception(
                f"ドコモのステータスページを解釈できませんでした: {parsed.reason}"
            )
        now_iso = _to_iso_z(self._now())
        drafts: list[TelecomOutageDraft] = []
        for region in DOCOMO_REGIONS:
            affected = [
                p for p in parsed.value if p.region_id == region.id and p.status != "good"
            ]
            state = self._docomo_regions.get(region.id)
            if not affected:
                if state is not None:
                    # ✅ 地域が全て正常に戻った: 復旧の下書きを1回だけ出す
                    drafts.append(
                        TelecomOutageDraft(
                            kind="telecom-outage",
                            key=state.key,
                            carrier="docomo",
                            carrier_name=TELECOM_CARRIER_NAMES["docomo"],
                            status="recovered",
                            areas=state.areas,
                            started_at=state.started_at,
                            ended_at=None,
                            detail=state.detail,
                            reported_at=None,
                            time=state.started_at,
                            source_url=DOCOMO_STATUS_URL,
                        )
                    )
                    del self._docomo_regions[region.id]
                continue
            areas = [
                TelecomOutageArea(
                    name=p.name, status="down" if p.status == "down" else "degraded"
                )
                for p in affected
            ]
            detail = bound_text(
                " / ".join(f"{p.name}: {p.remark}" for p in affected if p.remark != ""),
                300,
            )
            status = "down" if any(p.status == "down" for p in affected) else "degraded"
            if state is None:
                key = f"telecom-outage:docomo:{region.id}:{_jst_date_key(self._now())}"
                self._docomo_regions[region.id] = _DocomoRegionState(
                    key=key, started_at=now_iso, areas=areas, detail=detail
                )
                drafts.append(
                    TelecomOutageDraft(
                        kind="telecom-outage",
                        key=key,
                        carrier="docomo",
                        carrier_name=TELECOM_CARRIER_NAMES["docomo"],
                        status=status,  # type: ignore[arg-type]
                        areas=areas,
                        started_at=now_iso,
                        ended_at=None,
                        detail=detail,
                        reported_at=None,
                        time=now_iso,
                        source_url=DOCOMO_STATUS_URL,
                    )
                )
            else:
                state.areas = areas
                state.detail = detail
                drafts.append(
                    TelecomOutageDraft(
                        kind="telecom-outage",
                        key=state.key,
                        carrier="docomo",
                        carrier_name=TELECOM_CARRIER_NAMES["docomo"],
                        status=status,  # type: ignore[arg-type]
                        areas=areas,
                        started_at=state.started_at,
                        ended_at=None,
                        detail=detail,
                        reported_at=None,
                        time=state.started_at,
                        source_url=DOCOMO_STATUS_URL,
                    )
                )
        return drafts

    # 📶 楽天モバイル: 一覧 (1ページ目 + 監視中案件の押し出し分)
    def _fetch_rakuten(self) -> list[TelecomOutageDraft]:
        first_html = self._fetch_text(RAKUTEN_FAILURE_LIST_URL)
        first = parse_rakuten_failure_list(first_html)
        if not first.ok or first.value is None:
            raise Exception(
                f"楽天モバイルの障害情報一覧を解釈できませんでした: {first.reason}"
            )
        items: list[_IncidentListItem] = [
            _IncidentListItem(id=i.id, title=i.title, status=i.status, url=i.url)
            for i in first.value
        ]
        # 👀 監視中なのに1ページ目に無い案件は後続ページを辿る
        # (一覧は新しい順で、更新の無い長期案件が押し出されるため)
        seen = {i.id for i in items}

        def missing() -> list[str]:
            return [id_ for id_ in self._rakuten_watch if id_ not in seen]

        n = 2
        while n <= 1 + _RAKUTEN_MAX_EXTRA_PAGES and missing():
            try:
                extra_html = self._fetch_text(_rakuten_list_page_url(n))
            except Exception:
                break  # 後続ページの失敗は一覧全体の失敗にしない
            extra = parse_rakuten_failure_list(extra_html)
            if not extra.ok or extra.value is None:
                break
            for item in extra.value:
                if item.id not in seen and item.id in self._rakuten_watch:
                    items.append(
                        _IncidentListItem(
                            id=item.id, title=item.title, status=item.status, url=item.url
                        )
                    )
                    seen.add(item.id)
            n += 1
        return self._build_incident_drafts(
            "rakuten", items, self._rakuten_watch, parse_rakuten_failure_detail
        )

    # 📶 ソフトバンク: 一覧 JSON API (当年 + 前年を併せて読む。
    # 年替わり直後に前年発生の案件が一覧から消えて「復旧」に
    # 化けないようにするため。どちらか失敗したら事業者全体を
    # 見送る)
    def _fetch_softbank(self) -> list[TelecomOutageDraft]:
        prev_year = self._now().year - 1
        texts = [
            self._fetch_text(SOFTBANK_IMPORTANT_API_URL),
            self._fetch_text(f"{SOFTBANK_IMPORTANT_API_URL}&year={prev_year}"),
        ]
        items: list[_IncidentListItem] = []
        seen: set[str] = set()
        for text in texts:
            parsed = parse_softbank_important_list(text)
            if not parsed.ok or parsed.value is None:
                raise Exception(
                    f"ソフトバンクの重要なお知らせを解釈できませんでした: {parsed.reason}"
                )
            for item in parsed.value:
                if item.id in seen:
                    continue
                seen.add(item.id)
                items.append(
                    _IncidentListItem(
                        id=item.id, title=item.title, status=item.status, url=item.url
                    )
                )
        return self._build_incident_drafts(
            "softbank", items, self._softbank_watch, parse_softbank_important_detail
        )

    # 📶 案件型事業者の共通処理: タイトルの変化を見て詳細を取り、
    # 発生→続報→復旧のライフサイクルで下書きを作る
    def _build_incident_drafts(
        self,
        carrier: str,  # "rakuten" | "softbank"
        items: list[_IncidentListItem],
        watch: dict[str, _WatchedIncident],
        parse_detail: Callable[[str], TelecomParse[ParsedIncidentDetail]],
    ) -> list[TelecomOutageDraft]:
        drafts: list[TelecomOutageDraft] = []
        for item in items:
            watched = watch.get(item.id)
            if item.status == "recovered":
                if watched is None:
                    continue  # 追跡開始前に復旧した案件は扱わない
                detail = self._try_fetch_detail(carrier, item, parse_detail)
                base = watched.draft
                if detail is not None and detail.areas:
                    areas = [TelecomOutageArea(name=name) for name in detail.areas]
                else:
                    areas = base.areas
                started_at = (
                    detail.started_at
                    if detail is not None and detail.started_at is not None
                    else base.started_at
                )
                time_value = started_at if started_at is not None else base.time
                drafts.append(
                    replace(
                        base,
                        status="recovered",
                        areas=areas,
                        started_at=started_at,
                        ended_at=detail.ended_at if detail is not None else None,
                        detail=detail.detail if detail is not None else base.detail,
                        reported_at=(
                            detail.published_at
                            if detail is not None and detail.published_at is not None
                            else base.reported_at
                        ),
                        time=time_value,
                    )
                )
                del watch[item.id]
                continue
            if watched is not None and watched.title == item.title:
                # 🔁 変化なし: 前回の下書きをそのまま出す (呼び出し側の
                # 署名比較で無変化になる。有効集合から落とさないため
                # 毎回出す必要がある)
                drafts.append(watched.draft)
                continue
            detail = self._try_fetch_detail(carrier, item, parse_detail)
            if detail is None:
                # ⚠️ 詳細が取れない案件は今回見送る (既存の追跡があれば
                # 前回の下書きを維持し、復旧とも新規とも誤読しない)
                if watched is not None:
                    drafts.append(watched.draft)
                continue
            draft = TelecomOutageDraft(
                kind="telecom-outage",
                key=f"telecom-outage:{carrier}:{item.id}",
                carrier=carrier,  # type: ignore[arg-type]
                carrier_name=TELECOM_CARRIER_NAMES[carrier],
                status=item.status,  # type: ignore[arg-type]
                areas=[TelecomOutageArea(name=name) for name in detail.areas],
                started_at=detail.started_at,
                ended_at=None,
                detail=detail.detail,
                reported_at=detail.published_at,
                time=detail.started_at
                if detail.started_at is not None
                else (detail.published_at if detail.published_at is not None else ""),
                source_url=item.url,
            )
            watch[item.id] = _WatchedIncident(title=item.title, draft=draft)
            drafts.append(draft)
        return drafts

    # 📄 詳細ページの取得・解釈 (失敗はその案件だけ見送り、警告を残す)
    def _try_fetch_detail(
        self,
        carrier: str,
        item: _IncidentListItem,
        parse_detail: Callable[[str], TelecomParse[ParsedIncidentDetail]],
    ) -> ParsedIncidentDetail | None:
        try:
            html = self._fetch_text(item.url)
            parsed = parse_detail(html)
            if not parsed.ok or parsed.value is None:
                log_warn(
                    f"通信障害情報: {carrier} の案件 {item.id} の詳細を解釈できませんでした "
                    f"(この案件は見送ります): {parsed.reason}",
                    _LOG_TAG,
                )
                return None
            return parsed.value
        except Exception as err:  # noqa: BLE001
            log_warn(
                f"通信障害情報: {carrier} の案件 {item.id} の詳細取得に失敗しました "
                f"(この案件は見送ります): {err}",
                _LOG_TAG,
            )
            return None


# 📶 既定インスタンスでの取得 (Node 版 fetchTelecomOutageSnapshots 相当)
_default_source: TelecomOutageSource | None = None


def fetch_telecom_outage_snapshots() -> TelecomOutageSnapshots:
    """既定インスタンスでの取得。"""
    global _default_source
    if _default_source is None:
        _default_source = TelecomOutageSource()
    return _default_source.fetch_snapshots()
