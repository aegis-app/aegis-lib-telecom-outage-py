"""aegis-lib-telecom-outage (Python 版): 通信障害情報 (通信事業者
3社) の取り込みライブラリ。

Node 版 aegis-lib-telecom-outage の Python 移植。公開 API は
Node 版の index.ts (types / convert / source の全公開) と揃え、
同一フィクスチャに対する出力の一致を契約テストで固定している。
"""

from .convert import (
    DOCOMO_PREFECTURE_REGION,
    DOCOMO_REGIONS,
    RAKUTEN_FAILURE_DETAIL_BASE,
    RAKUTEN_FAILURE_LIST_URL,
    SOFTBANK_IMPORTANT_API_URL,
    SOFTBANK_SITE_BASE,
    DocomoPrefectureStatus,
    DocomoRegion,
    ParsedDocomoPrefecture,
    ParsedIncidentDetail,
    ParsedRakutenListItem,
    ParsedSoftbankListItem,
    TelecomParse,
    areas_from_section,
    bound_text,
    detail_from_sections,
    extract_numbered_sections,
    find_japanese_date_times,
    html_to_lines,
    html_to_text,
    parse_docomo_status_page,
    parse_japanese_date,
    parse_japanese_date_time,
    parse_rakuten_failure_detail,
    parse_rakuten_failure_list,
    parse_softbank_important_detail,
    parse_softbank_important_list,
    status_from_incident_title,
)
from .source import (
    DOCOMO_STATUS_URL,
    TELECOM_CARRIER_NAMES,
    TelecomOutageFailure,
    TelecomOutageSnapshots,
    TelecomOutageSource,
    fetch_telecom_outage_snapshots,
)
from .types import (
    TelecomCarrierId,
    TelecomOutageArea,
    TelecomOutageDraft,
    TelecomOutageEvent,
    TelecomOutageStatus,
)

__all__ = [
    "DOCOMO_PREFECTURE_REGION",
    "DOCOMO_REGIONS",
    "DOCOMO_STATUS_URL",
    "RAKUTEN_FAILURE_DETAIL_BASE",
    "RAKUTEN_FAILURE_LIST_URL",
    "SOFTBANK_IMPORTANT_API_URL",
    "SOFTBANK_SITE_BASE",
    "TELECOM_CARRIER_NAMES",
    "DocomoPrefectureStatus",
    "DocomoRegion",
    "ParsedDocomoPrefecture",
    "ParsedIncidentDetail",
    "ParsedRakutenListItem",
    "ParsedSoftbankListItem",
    "TelecomCarrierId",
    "TelecomOutageArea",
    "TelecomOutageDraft",
    "TelecomOutageEvent",
    "TelecomOutageFailure",
    "TelecomOutageSnapshots",
    "TelecomOutageSource",
    "TelecomOutageStatus",
    "TelecomParse",
    "areas_from_section",
    "bound_text",
    "detail_from_sections",
    "extract_numbered_sections",
    "fetch_telecom_outage_snapshots",
    "find_japanese_date_times",
    "html_to_lines",
    "html_to_text",
    "parse_docomo_status_page",
    "parse_japanese_date",
    "parse_japanese_date_time",
    "parse_rakuten_failure_detail",
    "parse_rakuten_failure_list",
    "parse_softbank_important_detail",
    "parse_softbank_important_list",
    "status_from_incident_title",
]

__version__ = "0.1.1"
