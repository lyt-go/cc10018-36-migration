"""预警区划与赤潮归属接口。

这些路径不经过通用 /api/{module} 资源路由，因此在 main.py 中提前注册，
避免被动态路径抢先匹配。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from app.domains import zones
from app.services import service_for
from app.services.red_tide_alert import RedTideAlertService

router = APIRouter(prefix="/api", tags=["预警区划"])


def red_tide_service() -> RedTideAlertService:
    service = service_for("red_tide_alert")
    assert isinstance(service, RedTideAlertService)
    return service


class AttributionPayload(BaseModel):
    zone_code: str


@router.get("/warning-zones")
def list_warning_zones() -> dict[str, Any]:
    """预警区划注册表：编号、显示名称、别名与关联值班站点。"""
    return {"items": zones.zone_catalog(), "total": len(zones.ZONES)}


@router.get("/warning-zones/{zone_code}")
def warning_zone_detail(zone_code: str) -> dict[str, Any]:
    """区划详情：关联站点、活动事件数、待确认事件数与历史文本。"""
    detail = red_tide_service().zone_detail(zone_code)
    if detail is None:
        raise HTTPException(status_code=404, detail=f"未知预警区划：{zone_code}")
    return detail


@router.get("/warning-zones/by-station/{station_code}")
def station_duty_scope(station_code: str) -> dict[str, Any]:
    """站点值班使用者的可处理范围：本区划事件 + 需先核对归属的歧义事件。"""
    zone = zones.zone_of_station(station_code)
    if zone is None:
        raise HTTPException(
            status_code=404,
            detail=f"站点 {station_code} 未关联任何预警区划，无值班办理范围",
        )
    scope = red_tide_service().events_for_station(station_code)
    return {
        "station_code": station_code,
        "zone": {
            "code": zone.code,
            "name": zone.name,
            "sea": zone.sea,
            "station_codes": list(zone.station_codes),
        },
        "processable": scope["processable"],
        "pending_review": scope["pending_review"],
        "processable_total": len(scope["processable"]),
        "pending_review_total": len(scope["pending_review"]),
    }


@router.post("/red-tide/migrate")
def run_migration() -> dict[str, Any]:
    """重复执行存量迁移：幂等，已迁移记录跳过，不新增记录、不改活动状态。"""
    result = red_tide_service().migrate_legacy_records()
    return {"ok": True, **result}


@router.post("/red-tide/{entry_id}/attribution")
def confirm_attribution(entry_id: int, payload: AttributionPayload) -> dict[str, Any]:
    """归属核对：把待确认的赤潮事件明确落到一个预警区划。"""
    entry, message = red_tide_service().confirm_attribution(entry_id, payload.zone_code.strip())
    return {"ok": entry is not None, "message": message, "entry": entry}
