"""赤潮预警领域服务。

在通用资源骨架之上承担「预警区划」迁移与值班办理规则：

- 存量记录的「发生海域」是任意文本，启动时一次性迁移为区划身份：
  可明确定位的给出区划编号并标记已确认；存在歧义/未知的保留原文本、标记待确认。
- 迁移按记录幂等执行，重复运行不会新增记录，也绝不覆盖活动状态。
- 新增事件必须落在一个明确管辖区（区划编号）。
- 确认消散幂等且保留实际办理的区域身份：同一事件只有一份消散结果，
  响应丢失后重提只会取回前一次结果，不会二次办理。
- 跨区域操作在服务层拦截；歧义事件必须先完成归属核对。
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from app.domains.zones import (
    AMBIGUOUS,
    RESOLVED,
    UNKNOWN,
    ZONE_BY_CODE,
    Resolution,
    resolve_zone_text,
    stations_for_zone,
    zone_of_station,
)
from app.services.base import BaseModuleService
from app.store import store

CONFIRMED = "已确认"
PENDING_REVIEW = "待确认"
ACTIVE_STATUSES = ("已发现", "已上报", "持续中")
DISSIPATED = "已消散"


class RedTideAlertService(BaseModuleService):
    MODULE = "red_tide_alert"
    ENTITY = "赤潮记录"
    OPERATION_TERM = "上报赤潮"
    # 区划编号前置，使其可直接作为列表筛选与 CSV 列；原发生海域始终保留在记录中。
    LIST_FIELDS = [
        "区划编号", "发生海域", "归属状态", "优势藻种", "藻密度", "影响面积",
        "持续天数", "记录人", "发现日期", "备注说明",
    ]
    REQUIRED_FIELDS = ["区划编号", "优势藻种", "藻密度"]
    STATUS_ORDER = ["已发现", "已上报", "持续中", "已消散"]
    ACTION_RULES = {"上报赤潮": "已上报", "更新状态": "持续中", "确认消散": "已消散"}
    NEGATIVE_ACTIONS = []

    def __init__(self) -> None:
        # event_id -> 唯一一份消散凭证；进程内台账，保证重复提交不产生第二份结果
        self._dissipation: dict[int, dict[str, Any]] = {}
        # 启动即执行一次存量迁移；方法本身按记录幂等，重复调用安全。
        self.migrate_legacy_records()

    # ------------------------------------------------------------------ 迁移
    def migrate_legacy_records(self) -> dict[str, int]:
        """把存量任意文本海域迁移为区划身份，幂等且保留原文本与活动状态。"""
        rows = store.rows(self.MODULE)
        migrated = 0
        skipped = 0
        for row in rows:
            if "归属状态" in row:
                # 已迁移记录直接跳过：重复初始化不会多出记录，也不会改活动状态。
                skipped += 1
                continue
            legacy_text = str(row.get("发生海域", "") or "")
            row["原发生海域"] = legacy_text
            resolution = resolve_zone_text(legacy_text)
            self._apply_resolution(row, resolution, source="存量迁移")
            migrated += 1
        return {"migrated": migrated, "skipped": skipped, "total": len(rows)}

    @staticmethod
    def _apply_resolution(row: dict[str, Any], resolution: Resolution, *, source: str) -> None:
        if resolution.status == RESOLVED:
            row["区划编号"] = resolution.zone_code or ""
            row["归属状态"] = CONFIRMED
            row["关联站点"] = list(stations_for_zone(row["区划编号"]))
        else:
            # 歧义或未知：不猜区划，保留原文本回查并标记待确认。
            row["区划编号"] = ""
            row["归属状态"] = PENDING_REVIEW
            row["关联站点"] = sorted({
                code
                for candidate in resolution.candidates
                for code in stations_for_zone(candidate)
            })
        row["归属候选"] = list(resolution.candidates)
        row["归属说明"] = f"{source}：{resolution.reason}"

    # ------------------------------------------------------------------ 查询
    def list_entries(
        self,
        *,
        filters: dict[str, str] | None = None,
        keyword: str | None = None,
        status: str | None = None,
        page: int = 1,
        size: int = 20,
    ) -> tuple[list[dict[str, Any]], int]:
        rows = list(store.rows(self.MODULE))
        for field, expected in (filters or {}).items():
            if field in self.LIST_FIELDS:
                rows = [
                    row for row in rows
                    if expected.casefold() in str(row.get(field, "")).casefold()
                ]
        if keyword:
            # 旧文本与新区划编号都能回查：发生海域、原发生海域、区划编号任一命中即可。
            needle = keyword.casefold()
            rows = [
                row for row in rows
                if needle in str(row.get("发生海域", "")).casefold()
                or needle in str(row.get("原发生海域", "")).casefold()
                or needle in str(row.get("区划编号", "")).casefold()
            ]
        if status:
            rows = [row for row in rows if row.get("status") == status]
        total = len(rows)
        start = (page - 1) * size
        return rows[start:start + size], total

    def active_events_for_zone(self, zone_code: str) -> list[dict[str, Any]]:
        return [
            row for row in store.rows(self.MODULE)
            if row.get("区划编号") == zone_code and row.get("status") in ACTIVE_STATUSES
        ]

    def events_for_station(self, station_code: str) -> dict[str, list[dict[str, Any]]]:
        """站点值班视角：可直接处理的本区划事件，与需先核对归属的歧义事件。"""
        zone = zone_of_station(station_code)
        if zone is None:
            return {"zone": None, "processable": [], "pending_review": []}
        processable = [
            row for row in store.rows(self.MODULE)
            if row.get("区划编号") == zone.code
        ]
        pending_review = [
            row for row in store.rows(self.MODULE)
            if row.get("归属状态") == PENDING_REVIEW and zone.code in (row.get("归属候选") or [])
        ]
        return {"zone": zone, "processable": processable, "pending_review": pending_review}

    def zone_detail(self, zone_code: str) -> dict[str, Any] | None:
        zone = ZONE_BY_CODE.get(zone_code)
        if zone is None:
            return None
        zone_rows = [
            row for row in store.rows(self.MODULE)
            if row.get("区划编号") == zone_code
            or zone_code in (row.get("归属候选") or [])
        ]
        confirmed_rows = [row for row in zone_rows if row.get("区划编号") == zone_code]
        station_rows = [
            row for row in store.rows("station_register")
            if row.get("站点编号") in zone.station_codes
        ]
        return {
            "code": zone.code,
            "name": zone.name,
            "sea": zone.sea,
            "aliases": list(zone.aliases),
            "stations": [
                {"站点编号": s.get("站点编号"), "站点名称": s.get("站点名称"), "status": s.get("status")}
                for s in station_rows
            ],
            "event_total": len(confirmed_rows),
            "active_event_count": sum(1 for row in confirmed_rows if row.get("status") in ACTIVE_STATUSES),
            "pending_review_count": sum(
                1 for row in zone_rows
                if row.get("归属状态") == PENDING_REVIEW and zone_code in (row.get("归属候选") or [])
            ),
            "historical_texts": sorted({
                str(row.get("原发生海域") or row.get("发生海域") or "")
                for row in zone_rows
                if str(row.get("原发生海域") or row.get("发生海域") or "")
            }),
            "dissipations": [
                self._dissipation[row["id"]]
                for row in confirmed_rows
                if row.get("id") in self._dissipation
            ],
        }

    # ------------------------------------------------------------------ 登记
    def create_entry(self, values: dict[str, Any]) -> tuple[dict[str, Any] | None, list[str]]:
        rows = store.rows(self.MODULE)
        provided_code = str(values.get("区划编号") or "").strip()
        legacy_text = str(values.get("发生海域") or "").strip()

        if provided_code:
            zone = ZONE_BY_CODE.get(provided_code)
            if zone is None:
                return None, [f"区划编号 {provided_code} 不在预警区划注册表内，无法明确管辖区"]
            zone_code = zone.code
            resolution = Resolution(RESOLVED, zone_code=zone_code, reason="登记时直接指定区划编号")
        else:
            resolution = resolve_zone_text(legacy_text)
            if resolution.status != RESOLVED:
                hint = "、".join(resolution.candidates) if resolution.candidates else "无候选区划"
                return None, [
                    f"发生海域「{legacy_text}」无法明确定位（{hint}），"
                    "新增事件必须给出明确管辖区划编号"
                ]
            zone_code = resolution.zone_code or ""
        zone = ZONE_BY_CODE[zone_code]

        missing = [
            field for field in ("优势藻种", "藻密度")
            if not str(values.get(field) or "").strip()
        ]
        if missing:
            return None, missing

        entry: dict[str, Any] = {"id": max((int(row.get("id", 0)) for row in rows), default=0) + 1}
        entry["区划编号"] = zone_code
        # 旧显示名称仍可读：未填写海域文本时回退为区划名称，填写了则原样保留。
        entry["发生海域"] = legacy_text or zone.name
        entry["原发生海域"] = legacy_text
        entry["归属状态"] = CONFIRMED
        entry["归属候选"] = []
        entry["归属说明"] = f"新登记：{resolution.reason}"
        entry["关联站点"] = list(zone.station_codes)
        for field in self.LIST_FIELDS:
            if field not in entry:
                entry[field] = values.get(field, "")
        # 新事件统一进入「已发现」，不存在「待上报」这类被迁移覆盖的状态。
        entry["status"] = self.STATUS_ORDER[0]
        entry["pending"] = True
        entry["abnormal"] = False
        rows.append(entry)
        return entry, []

    # ------------------------------------------------------------------ 动作
    def run_action(
        self,
        entry_id: int,
        action: str,
        station_code: str | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        target = self.ACTION_RULES.get(action)
        if target is None:
            return None, f"动作「{action}」不属于{self.MODULE}可执行范围"

        operator_zone = zone_of_station(station_code) if station_code else None
        event_zone_code = str(entry.get("区划编号") or "")
        # 跨区域拦截：值班站点所属区划与事件实际区划不一致时拒绝办理。
        if operator_zone is not None and event_zone_code and operator_zone.code != event_zone_code:
            event_zone = ZONE_BY_CODE.get(event_zone_code)
            return None, (
                f"跨区域操作已拦截：站点 {station_code} 属{operator_zone.name}，"
                f"该事件归属{event_zone.name if event_zone else event_zone_code}，"
                "不能凭重复简称办理另一海域事件"
            )

        # 归属待确认的存量事件：任何处置都先做归属核对，避免处置落到无法证实的区域。
        if entry.get("归属状态") == PENDING_REVIEW or not event_zone_code:
            candidates = "、".join(entry.get("归属候选") or []) or "无候选区划"
            return None, (
                f"事件归属待确认（候选区划：{candidates}），"
                "请先完成归属核对再办理该事件"
            )

        if action == "确认消散":
            return self._confirm_dissipation(entry, operator_zone, station_code)

        if entry.get("status") == DISSIPATED:
            return None, "事件已消散并封存，不能再执行状态流转"
        entry["status"] = target
        entry["pending"] = target != self.STATUS_ORDER[-1]
        entry["abnormal"] = action in self.NEGATIVE_ACTIONS
        return entry, f"{self.ENTITY}已{action}"

    def _confirm_dissipation(
        self,
        entry: dict[str, Any],
        operator_zone: Any,
        station_code: str | None,
    ) -> tuple[dict[str, Any] | None, str]:
        entry_id = int(entry["id"])
        # 幂等：前一次办理已落账时，重提只取回同一份消散结果，绝不二次办理。
        existing = self._dissipation.get(entry_id)
        if existing is not None or entry.get("status") == DISSIPATED:
            record = existing or self._dissipation.get(entry_id) or {}
            return entry, (
                f"该事件已由前一次操作消散（办理区划：{record.get('办理区划编号', '—')}，"
                f"时间：{record.get('消散时间', '—')}），未重复办理"
            )

        event_zone = ZONE_BY_CODE[entry["区划编号"]]
        entry["status"] = DISSIPATED
        entry["pending"] = False
        entry["abnormal"] = False
        # 保留实际办理的区域身份：记录事件真实区划，而不是操作页面切换后的简称。
        record = {
            "event_id": entry_id,
            "办理区划编号": event_zone.code,
            "办理区划名称": event_zone.name,
            "值班站点": station_code or (event_zone.station_codes[0] if event_zone.station_codes else ""),
            "原发生海域": entry.get("原发生海域", ""),
            "消散时间": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }
        self._dissipation[entry_id] = record
        entry["消散凭证"] = record
        return entry, f"{self.ENTITY}已确认消散，办理区域身份：{event_zone.code} {event_zone.name}"

    def confirm_attribution(self, entry_id: int, zone_code: str) -> tuple[dict[str, Any] | None, str]:
        """人工归属核对：把待确认事件明确落到一个预警区划。"""
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        zone = ZONE_BY_CODE.get(zone_code)
        if zone is None:
            return None, f"区划编号 {zone_code} 不在预警区划注册表内"
        if entry.get("status") == DISSIPATED:
            if entry.get("区划编号") == zone_code:
                return entry, "事件已消散，区域身份与该区划一致，无需变更"
            return None, "事件已消散且区域身份已封存，不能修改实际办理区划"
        entry["区划编号"] = zone.code
        entry["归属状态"] = CONFIRMED
        entry["归属候选"] = []
        entry["关联站点"] = list(zone.station_codes)
        entry["归属说明"] = f"人工归属核对：确认归属{zone.name}（原文本「{entry.get('原发生海域', '')}」）"
        return entry, f"归属核对完成：{self.ENTITY} {entry_id} 归属{zone.code} {zone.name}"

    def dissipation_of(self, entry_id: int) -> dict[str, Any] | None:
        return self._dissipation.get(entry_id)

    def domain_snapshot(self) -> dict[str, Any]:
        snapshot = super().domain_snapshot()
        rows = store.rows(self.MODULE)
        snapshot["pending_review"] = sum(1 for row in rows if row.get("归属状态") == PENDING_REVIEW)
        snapshot["active"] = sum(1 for row in rows if row.get("status") in ACTIVE_STATUSES)
        return snapshot
