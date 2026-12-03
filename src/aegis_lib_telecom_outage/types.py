"""通信障害情報のイベント型 (Node 版 aegis-lib-telecom-outage の types の Python 版)。

📌 封筒 (A2sEventBase) を含むフィールド名・規則は Node 版と同一に
保ち、`to_dict()` は Node 版のオブジェクトと同じ camelCase の
フィールド名で辞書を返す (言語間契約。tests/test_contract.py で
Node 版の出力と一致することを固定している)。
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

# 📶 通信事業者の識別子 (キーとスコープに使う)
TelecomCarrierId = Literal["docomo", "rakuten", "softbank"]

# 📶 通信障害の状態。degraded = ご利用しづらい、down = ご利用
# いただけない、recovered = 復旧 (配信専用で保存されない)
TelecomOutageStatus = Literal["degraded", "down", "recovered"]


@dataclass
class TelecomOutageArea:
    """影響エリア (Node 版 TelecomOutageArea 相当)。

    docomo は県単位で状態が分かるため県ごとに状態を付ける。
    楽天モバイル / ソフトバンクは詳細ページのエリア表記を行単位で
    持ち、行ごとの状態は出典に無いため付けない (status=None。
    to_dict() では Node 版のオブジェクトに合わせてキーを出さない)。
    """

    # 🗾 エリア表記 (docomo は都道府県名、それ以外は詳細ページの行)
    name: str
    # 📶 県単位の状態 (docomo のみ)
    status: Literal["degraded", "down"] | None = None

    def to_dict(self) -> dict:
        out: dict = {"name": self.name}
        if self.status is not None:
            out["status"] = self.status
        return out


@dataclass
class TelecomOutageDraft:
    """通信障害イベントの下書き (封筒の id / source / sources /
    received_at / updated_at を除いたもの。Node 版
    TelecomOutageDraft 相当)。
    """

    kind: Literal["telecom-outage"]
    # 🌍 同一視キー ("telecom-outage:<事業者>:<案件/地域>")
    key: str
    # 📶 通信事業者
    carrier: TelecomCarrierId
    # 📶 事業者名 (表示用)
    carrier_name: str
    # 📶 状態 (recovered は配信専用で保存されない)
    status: TelecomOutageStatus
    # 📍 影響エリア (影響があるものだけ)
    areas: list[TelecomOutageArea]
    # 🕐 障害の発生時刻 (ISO 8601。出典に無い場合は None。docomo は
    # 出典に発生時刻が無いため、ハブが最初に検知した時刻が入る)
    started_at: str | None
    # 🕐 復旧時刻 (ISO 8601。復旧イベントでのみ。出典に無い場合は None)
    ended_at: str | None
    # 📝 概要 (対象サービス・原因など事実のみの短い抜粋。上限あり)
    detail: str
    # 🕐 出典の掲載・更新日 (ISO 8601。docomo は出典に無いため None)
    reported_at: str | None
    # 🕐 代表時刻 (= started_at。無い場合は reported_at、それも無ければ "")
    time: str
    # 🌐 出典ページの URL
    source_url: str

    def to_dict(self) -> dict:
        """Node 版のオブジェクトと同一形状 (camelCase) の辞書。"""
        return {
            "kind": self.kind,
            "key": self.key,
            "carrier": self.carrier,
            "carrierName": self.carrier_name,
            "status": self.status,
            "areas": [a.to_dict() for a in self.areas],
            "startedAt": self.started_at,
            "endedAt": self.ended_at,
            "detail": self.detail,
            "reportedAt": self.reported_at,
            "time": self.time,
            "sourceUrl": self.source_url,
        }


@dataclass
class TelecomOutageEvent(TelecomOutageDraft):
    """通信障害情報イベント (封筒つき。Node 版 TelecomOutageEvent 相当)。

    封筒フィールド (id / source / sources / received_at /
    updated_at) はハブのストアが割り当てるため、下書き
    (TelecomOutageDraft) には含まれない。
    """

    id: str = ""
    source: str = ""
    sources: tuple[str, ...] = ()
    received_at: str = ""
    updated_at: str = ""

    def to_dict(self) -> dict:
        base = super().to_dict()
        return {
            "kind": base["kind"],
            "id": self.id,
            "key": base["key"],
            "source": self.source,
            "sources": list(self.sources),
            **{k: v for k, v in base.items() if k not in ("kind", "key")},
            "receivedAt": self.received_at,
            "updatedAt": self.updated_at,
        }
