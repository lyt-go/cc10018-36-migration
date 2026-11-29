"""预警区划领域：区划注册表、旧海域文本解析与站点值班范围。

区划编号是赤潮事件的明确管辖区身份；存量记录的「发生海域」是任意文本，
本模块负责把旧文本解析为：
- 明确归属（唯一区划）：可按区划编号查询与值班办理；
- 歧义（同简称命中多个区划）：保留原文本回查并标记待确认；
- 未知：同样保留原文本、标记待确认，等待归属核对。

本模块不经过通用资源路由（不计入 18 个业务模块），由专属路由暴露。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass(frozen=True)
class WarningZone:
    code: str                     # 区划编号，明确管辖区身份
    name: str                     # 区划显示名称
    sea: str                      # 所属大海域名
    aliases: tuple[str, ...]      # 旧文本可命中的别名（含区划名与海域名）
    station_codes: tuple[str, ...]  # 在本区划值班、可处理事件的站点编号


# 预警区划注册表：黄海按监测责任区拆为北部/南部，
# 因此「黄海湾」这类重复简称会同时命中两个区划，构成需要人工核对的歧义。
ZONES: tuple[WarningZone, ...] = (
    WarningZone(
        code="WARN-BH-01", name="渤海预警区", sea="渤海",
        aliases=("渤海预警区", "渤海", "渤海湾"),
        station_codes=("BH-004",),
    ),
    WarningZone(
        code="WARN-HH-01", name="黄海北部预警区", sea="黄海",
        aliases=("黄海北部预警区", "黄海北部", "黄海", "黄海湾"),
        station_codes=("BH-001",),
    ),
    WarningZone(
        code="WARN-HH-02", name="黄海南部预警区", sea="黄海",
        aliases=("黄海南部预警区", "黄海南部", "黄海湾"),
        station_codes=("BH-006",),
    ),
    WarningZone(
        code="WARN-DH-01", name="东海预警区", sea="东海",
        aliases=("东海预警区", "东海"),
        station_codes=("BH-002",),
    ),
    WarningZone(
        code="WARN-NH-01", name="南海预警区", sea="南海",
        aliases=("南海预警区", "南海"),
        station_codes=("BH-003",),
    ),
    WarningZone(
        code="WARN-BBW-01", name="北部湾预警区", sea="北部湾",
        aliases=("北部湾预警区", "北部湾"),
        station_codes=("BH-005",),
    ),
)

ZONE_BY_CODE: dict[str, WarningZone] = {zone.code: zone for zone in ZONES}

# 解析结果三态
RESOLVED = "resolved"
AMBIGUOUS = "ambiguous"
UNKNOWN = "unknown"


@dataclass(frozen=True)
class Resolution:
    status: str
    zone_code: str | None = None
    candidates: tuple[str, ...] = field(default_factory=tuple)
    reason: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "status": self.status,
            "zone_code": self.zone_code,
            "candidates": list(self.candidates),
            "reason": self.reason,
        }


def _normalize(text: Any) -> str:
    return str(text or "").strip()


def resolve_zone_text(text: Any) -> Resolution:
    """把任意旧海域文本解析成明确区划、歧义候选或未知。

    匹配顺序：区划编号 → 别名精确相等 → 子串包含。
    别名可能重复（如「黄海湾」同属黄海北部/南部），重复命中即判歧义，
    绝不在多个真实管辖区之间猜测一个。
    """
    raw = _normalize(text)
    if not raw:
        return Resolution(UNKNOWN, reason="海域文本为空，无法归属")

    if raw in ZONE_BY_CODE:
        zone = ZONE_BY_CODE[raw]
        return Resolution(RESOLVED, zone_code=zone.code, reason="按区划编号精确命中")

    # 精确别名匹配
    exact_hits: list[WarningZone] = []
    for zone in ZONES:
        if raw in zone.aliases:
            exact_hits.append(zone)
    if len(exact_hits) == 1:
        zone = exact_hits[0]
        return Resolution(RESOLVED, zone_code=zone.code, reason=f"旧文本「{raw}」唯一命中{zone.name}")
    if len(exact_hits) > 1:
        codes = tuple(z.code for z in exact_hits)
        return Resolution(
            AMBIGUOUS, candidates=codes,
            reason=f"旧文本「{raw}」同时命中{len(exact_hits)}个区划，需人工归属核对",
        )

    # 子串包含（旧文本可能写作「黄海南部近岸」这类带修饰的说法）
    fuzzy_hits: list[WarningZone] = []
    for zone in ZONES:
        if any(alias and alias in raw for alias in zone.aliases):
            fuzzy_hits.append(zone)
    # 去重保持顺序
    seen: set[str] = set()
    unique_hits = [z for z in fuzzy_hits if not (z.code in seen or seen.add(z.code))]
    if len(unique_hits) == 1:
        zone = unique_hits[0]
        return Resolution(
            RESOLVED, zone_code=zone.code,
            reason=f"旧文本「{raw}」包含{zone.name}别名，唯一归属",
        )
    if len(unique_hits) > 1:
        codes = tuple(z.code for z in unique_hits)
        return Resolution(
            AMBIGUOUS, candidates=codes,
            reason=f"旧文本「{raw}」可归入多个区划，需人工归属核对",
        )

    return Resolution(UNKNOWN, reason=f"旧文本「{raw}」未命中任何预警区划，需人工归属核对")


def zone_of_station(station_code: Any) -> WarningZone | None:
    """返回站点登记所关联的预警区划（站点值班使用者的可处理范围）。"""
    code = _normalize(station_code)
    if not code:
        return None
    for zone in ZONES:
        if code in zone.station_codes:
            return zone
    return None


def stations_for_zone(zone_code: str) -> tuple[str, ...]:
    zone = ZONE_BY_CODE.get(zone_code)
    return zone.station_codes if zone else ()


def zone_catalog() -> list[dict[str, Any]]:
    return [
        {
            "code": zone.code,
            "name": zone.name,
            "sea": zone.sea,
            "aliases": list(zone.aliases),
            "station_codes": list(zone.station_codes),
        }
        for zone in ZONES
    ]
