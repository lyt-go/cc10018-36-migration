"""预警区划与赤潮归属迁移的集成测试。

覆盖需求：
- 存量任意文本海域迁移为区划身份（明确/歧义/未知三态），幂等且不覆盖活动状态；
- 录入与查询同时兼容旧文本与区划编号；
- 新增事件必须有明确管辖区；
- 跨区域操作拦截、重复简称不能办理另一海域事件；
- 确认消散幂等、保留实际办理区域身份（响应丢失重提场景）；
- 站点值班按区划关联获取可处理事件；
- 黄海湾两条同名活跃事件迁移并关联两地站号。
"""
from __future__ import annotations

from fastapi.testclient import TestClient

from app.main import app
from app.store import store

client = TestClient(app)


def red_tide_rows():
    return store.rows("red_tide_alert")


def find_alert(entry_id: int):
    return store.find("red_tide_alert", entry_id)


def make_ambiguous_huanghaiwan() -> int:
    """造一条归属待确认的黄海湾事件（绕过登记校验，模拟迁移后的存量数据）。"""
    rows = red_tide_rows()
    entry = {
        "id": max(int(r.get("id", 0)) for r in rows) + 1,
        "status": "持续中", "pending": True, "abnormal": True,
        "区划编号": "", "发生海域": "黄海湾", "原发生海域": "黄海湾",
        "归属状态": "待确认", "归属候选": ["WARN-HH-01", "WARN-HH-02"],
        "关联站点": ["BH-001", "BH-006"], "归属说明": "测试构造的歧义事件",
        "优势藻种": "链状裸甲藻", "藻密度": "20000",
    }
    rows.append(entry)
    return entry["id"]


class TestZoneCatalog:
    def test_catalog_exposes_zones_and_stations(self):
        resp = client.get("/api/warning-zones")
        assert resp.status_code == 200
        data = resp.json()
        codes = {item["code"] for item in data["items"]}
        assert {"WARN-HH-01", "WARN-HH-02", "WARN-DH-01", "WARN-NH-01", "WARN-BH-01", "WARN-BBW-01"} <= codes
        # 黄海北部/南部都登记了「黄海湾」别名，构成重复简称。
        hh01 = next(item for item in data["items"] if item["code"] == "WARN-HH-01")
        hh02 = next(item for item in data["items"] if item["code"] == "WARN-HH-02")
        assert "黄海湾" in hh01["aliases"] and "黄海湾" in hh02["aliases"]
        assert "BH-001" in hh01["station_codes"]
        assert "BH-006" in hh02["station_codes"]

    def test_zone_detail_counts_active_and_texts(self):
        resp = client.get("/api/warning-zones/WARN-HH-01")
        assert resp.status_code == 200
        detail = resp.json()
        assert detail["code"] == "WARN-HH-01"
        assert detail["active_event_count"] >= 1
        assert "黄海" in detail["historical_texts"]
        assert any(s["站点编号"] == "BH-001" for s in detail["stations"])

    def test_unknown_zone_returns_404(self):
        resp = client.get("/api/warning-zones/NOPE")
        assert resp.status_code == 404


class TestLegacyMigration:
    def test_seed_records_get_zone_identity(self):
        # id=2 原文本「黄海」可明确定位到黄海北部预警区
        row = find_alert(2)
        assert row["区划编号"] == "WARN-HH-01"
        assert row["归属状态"] == "已确认"
        assert row["原发生海域"] == "黄海"  # 旧显示名称仍可读
        assert "BH-001" in row["关联站点"]
        # 活动状态与待办标记未被迁移覆盖
        assert row["status"] == "持续中"
        assert row["pending"] is True and row["abnormal"] is True

    def test_huanghaiwan_duplicate_name_events_are_ambiguous(self):
        """迁移黄海湾同名的两条活跃事件并关联两地站号。"""
        for entry_id in (6, 7):
            row = find_alert(entry_id)
            assert row["status"] == "持续中"
            assert row["归属状态"] == "待确认"
            assert row["区划编号"] == ""
            assert row["原发生海域"] == "黄海湾"
            assert set(row["归属候选"]) == {"WARN-HH-01", "WARN-HH-02"}
            # 两地站号都作为候选关联，等待归属核对
            assert set(row["关联站点"]) == {"BH-001", "BH-006"}

    def test_migration_is_idempotent_and_keeps_status(self):
        before = [dict(r) for r in red_tide_rows()]
        resp = client.post("/api/red-tide/migrate")
        assert resp.status_code == 200
        result = resp.json()
        assert result["ok"] is True
        # 再跑一次：全部跳过，没有新增记录
        resp2 = client.post("/api/red-tide/migrate")
        assert resp2.json()["migrated"] == 0
        after = red_tide_rows()
        assert len(after) == len(before)
        for old, new in zip(before, after):
            assert old["id"] == new["id"]
            assert old["status"] == new["status"]
            assert old["pending"] == new["pending"]
            assert old["abnormal"] == new["abnormal"]

    def test_dissipated_record_not_reactivated(self):
        # id=1 迁移前已是「已消散」，迁移不得把它覆盖成待上报/活动状态
        row = find_alert(1)
        assert row["status"] == "已消散"
        assert row["pending"] is False
        assert row["区划编号"] == "WARN-HH-01"


class TestQueryCompatibility:
    def test_query_by_zone_code(self):
        resp = client.get("/api/red_tide_alert?区划编号=WARN-DH-01")
        assert resp.status_code == 200
        items = resp.json()["items"]
        assert items and all(item["区划编号"] == "WARN-DH-01" for item in items)

    def test_query_by_legacy_text_still_works(self):
        resp = client.get("/api/red_tide_alert?keyword=黄海湾")
        data = resp.json()
        assert data["total"] == 2
        assert all(item["原发生海域"] == "黄海湾" for item in data["items"])

    def test_keyword_matches_zone_code_and_legacy_text(self):
        by_code = client.get("/api/red_tide_alert?keyword=WARN-HH-01").json()
        assert by_code["total"] >= 1
        by_text = client.get("/api/red_tide_alert?keyword=东海").json()
        assert by_text["total"] >= 1


class TestCreateRequiresJurisdiction:
    def test_create_with_zone_code_succeeds(self):
        resp = client.post("/api/red_tide_alert", json={"values": {
            "区划编号": "WARN-NH-01", "优势藻种": "角毛藻", "藻密度": "4000",
        }})
        result = resp.json()
        assert result["ok"] is True, result["message"]
        entry = result["entry"]
        assert entry["区划编号"] == "WARN-NH-01"
        assert entry["归属状态"] == "已确认"
        assert entry["status"] == "已发现"  # 新增统一进入已发现，没有待上报
        assert entry["发生海域"] == "南海预警区"  # 未填文本时回退区划名

    def test_create_with_unambiguous_legacy_text_resolves_zone(self):
        resp = client.post("/api/red_tide_alert", json={"values": {
            "发生海域": "东海外海", "优势藻种": "骨条藻", "藻密度": "3000",
        }})
        result = resp.json()
        assert result["ok"] is True, result["message"]
        assert result["entry"]["区划编号"] == "WARN-DH-01"
        assert result["entry"]["原发生海域"] == "东海外海"  # 旧文本保留可读

    def test_create_with_ambiguous_text_rejected(self):
        resp = client.post("/api/red_tide_alert", json={"values": {
            "发生海域": "黄海湾", "优势藻种": "骨条藻", "藻密度": "3000",
        }})
        result = resp.json()
        assert result["ok"] is False
        assert "明确管辖区" in result["message"]

    def test_create_with_bogus_zone_code_rejected(self):
        resp = client.post("/api/red_tide_alert", json={"values": {
            "区划编号": "FAKE-999", "优势藻种": "骨条藻", "藻密度": "3000",
        }})
        assert resp.json()["ok"] is False


class TestCrossRegionInterception:
    def test_station_cannot_handle_other_zone_event(self):
        # id=3 归属东海 WARN-DH-01，黄海北部站点 BH-001 不能办理
        resp = client.post("/api/red_tide_alert/3/actions", json={
            "action": "确认消散", "station_code": "BH-001",
        })
        result = resp.json()
        assert result["ok"] is False
        assert "跨区域操作已拦截" in result["message"]
        # 事件未被改动
        assert find_alert(3)["status"] == "已上报"

    def test_duplicate_short_name_cannot_target_other_sea_event(self):
        # 黄海湾歧义事件未核对归属前，任何带值班站点的消散都被拦下要求先核对
        entry_id = make_ambiguous_huanghaiwan()
        resp = client.post(f"/api/red_tide_alert/{entry_id}/actions", json={
            "action": "确认消散", "station_code": "BH-001",
        })
        result = resp.json()
        assert result["ok"] is False
        assert "归属" in result["message"]

    def test_any_action_blocked_until_attribution_reviewed(self):
        # 归属待确认时，上报/更新状态等任何处置都必须先完成归属核对
        entry_id = make_ambiguous_huanghaiwan()
        for action in ("上报赤潮", "更新状态", "确认消散"):
            resp = client.post(f"/api/red_tide_alert/{entry_id}/actions", json={
                "action": action, "station_code": "BH-001",
            }).json()
            assert resp["ok"] is False
            assert "归属核对" in resp["message"]
        # 状态保持活动，未被任何动作改动
        assert find_alert(entry_id)["status"] == "持续中"
        # 核对归属后即可正常办理
        client.post(f"/api/red-tide/{entry_id}/attribution", json={"zone_code": "WARN-HH-01"})
        ok = client.post(f"/api/red_tide_alert/{entry_id}/actions", json={
            "action": "确认消散", "station_code": "BH-001",
        }).json()
        assert ok["ok"] is True

    def test_station_duty_scope_lists_processable_and_pending(self):
        resp = client.get("/api/warning-zones/by-station/BH-001")
        assert resp.status_code == 200
        data = resp.json()
        assert data["zone"]["code"] == "WARN-HH-01"
        assert data["processable_total"] >= 1
        # 两条黄海湾歧义事件都以候选身份出现在北部站点待核对列表
        pending_ids = {row["id"] for row in data["pending_review"]}
        assert {6, 7} <= pending_ids

    def test_unknown_station_scope_404(self):
        resp = client.get("/api/warning-zones/by-station/BH-999")
        assert resp.status_code == 404


class TestDissipationIdempotency:
    def _create_active_event(self, zone_code="WARN-NH-01"):
        resp = client.post("/api/red_tide_alert", json={"values": {
            "区划编号": zone_code, "优势藻种": "测试藻", "藻密度": "1000",
        }})
        return resp.json()["entry"]["id"]

    def test_confirm_dissipation_records_actual_zone_identity(self):
        entry_id = self._create_active_event()
        resp = client.post(f"/api/red_tide_alert/{entry_id}/actions", json={
            "action": "确认消散", "station_code": "BH-003",
        })
        result = resp.json()
        assert result["ok"] is True, result["message"]
        record = find_alert(entry_id)["消散凭证"]
        assert record["办理区划编号"] == "WARN-NH-01"  # 实际办理区域身份
        assert record["值班站点"] == "BH-003"
        assert record["event_id"] == entry_id

    def test_lost_response_resubmit_returns_same_result(self):
        """旧页提交后响应丢失，新页重提：不产生第二份消散结果。"""
        entry_id = self._create_active_event()
        first = client.post(f"/api/red_tide_alert/{entry_id}/actions", json={
            "action": "确认消散", "station_code": "BH-003",
        }).json()
        assert first["ok"] is True
        first_time = find_alert(entry_id)["消散凭证"]["消散时间"]

        # 模拟区划编号刚切换、新页面用同站点重提
        second = client.post(f"/api/red_tide_alert/{entry_id}/actions", json={
            "action": "确认消散", "station_code": "BH-003",
        }).json()
        assert second["ok"] is True
        assert "已由前一次操作消散" in second["message"]
        record = find_alert(entry_id)["消散凭证"]
        assert record["消散时间"] == first_time  # 同一份凭证，未二次办理
        assert find_alert(entry_id)["status"] == "已消散"

    def test_only_one_dissipation_per_event(self):
        entry_id = self._create_active_event()
        client.post(f"/api/red_tide_alert/{entry_id}/actions", json={
            "action": "确认消散", "station_code": "BH-003",
        })
        # 消散后其他状态动作也被拒绝
        follow = client.post(f"/api/red_tide_alert/{entry_id}/actions", json={
            "action": "更新状态", "station_code": "BH-003",
        }).json()
        assert follow["ok"] is False
        assert "已消散" in follow["message"]


class TestAttributionReview:
    def test_confirm_attribution_resolves_ambiguous_event(self):
        # 黄海湾 id=6 核对归属到北部预警区
        resp = client.post("/api/red-tide/6/attribution", json={"zone_code": "WARN-HH-01"})
        result = resp.json()
        assert result["ok"] is True, result["message"]
        row = find_alert(6)
        assert row["区划编号"] == "WARN-HH-01"
        assert row["归属状态"] == "已确认"
        assert row["归属候选"] == []

        # id=7 核对归属到南部预警区，同名事件落到不同真实管辖区
        resp7 = client.post("/api/red-tide/7/attribution", json={"zone_code": "WARN-HH-02"})
        assert resp7.json()["ok"] is True
        assert find_alert(7)["区划编号"] == "WARN-HH-02"

    def test_attribution_to_unknown_zone_rejected(self):
        resp = client.post("/api/red-tide/6/attribution", json={"zone_code": "NOPE"})
        assert resp.json()["ok"] is False

    def test_dissipated_event_zone_identity_is_sealed(self):
        entry_id = client.post("/api/red_tide_alert", json={"values": {
            "区划编号": "WARN-NH-01", "优势藻种": "封存藻", "藻密度": "1000",
        }}).json()["entry"]["id"]
        client.post(f"/api/red_tide_alert/{entry_id}/actions", json={
            "action": "确认消散", "station_code": "BH-003",
        })
        # 已消散事件不能改到别的区划
        resp = client.post(f"/api/red-tide/{entry_id}/attribution", json={"zone_code": "WARN-DH-01"})
        assert resp.json()["ok"] is False
        assert find_alert(entry_id)["区划编号"] == "WARN-NH-01"


class TestEndToEndLostResponseScenario:
    """值班员从旧页面确认消散、响应丢失后新页面重提的完整链路。"""

    def test_full_flow_zone_detail_counts_and_history_text(self):
        # 构造黄海湾同名的两条活跃事件（与种子场景一致，互不依赖测试顺序）
        north_event = make_ambiguous_huanghaiwan()
        south_event = make_ambiguous_huanghaiwan()

        # 1. 迁移后两个同名活跃事件挂在两个区划候选下
        zone_north = client.get("/api/warning-zones/WARN-HH-01").json()
        zone_south = client.get("/api/warning-zones/WARN-HH-02").json()
        assert zone_north["pending_review_count"] >= 2
        assert zone_south["pending_review_count"] >= 2
        assert "黄海湾" in zone_north["historical_texts"]

        # 2. 未核对归属直接消散被拦截，提示先完成归属核对
        blocked = client.post(f"/api/red_tide_alert/{north_event}/actions", json={
            "action": "确认消散", "station_code": "BH-001",
        }).json()
        assert blocked["ok"] is False
        assert "归属核对" in blocked["message"]

        # 3. 完成归属核对：北部事件 -> 北部预警区
        client.post(f"/api/red-tide/{north_event}/attribution", json={"zone_code": "WARN-HH-01"})
        assert find_alert(north_event)["区划编号"] == "WARN-HH-01"

        # 4. 旧页提交确认消散（北部站点），随后模拟响应丢失
        first = client.post(f"/api/red_tide_alert/{north_event}/actions", json={
            "action": "确认消散", "station_code": "BH-001",
        }).json()
        assert first["ok"] is True
        first_record = dict(find_alert(north_event)["消散凭证"])

        # 5. 新页面重提：必须说明该事件已由前一次操作消散
        retry = client.post(f"/api/red_tide_alert/{north_event}/actions", json={
            "action": "确认消散", "station_code": "BH-001",
        }).json()
        assert retry["ok"] is True
        assert "已由前一次操作消散" in retry["message"]

        # 6. 区域详情、活动事件数与历史文本检查
        detail = client.get("/api/warning-zones/WARN-HH-01").json()
        active_ids = {
            row["id"] for row in red_tide_rows()
            if row.get("区划编号") == "WARN-HH-01" and row.get("status") in ("持续中", "已上报")
        }
        assert north_event not in active_ids  # 已消散，不再计入活动事件
        assert detail["active_event_count"] == len(active_ids)
        assert "黄海湾" in detail["historical_texts"]
        # 历史简称仍可在记录中读到
        assert find_alert(north_event)["原发生海域"] == "黄海湾"
        # 消散凭证只有一份，区域身份是实际办理的北部预警区
        assert find_alert(north_event)["消散凭证"] == first_record
        assert find_alert(north_event)["消散凭证"]["办理区划编号"] == "WARN-HH-01"

        # 7. 同名的另一条事件仍可独立核对到南部并办理，互不串号
        client.post(f"/api/red-tide/{south_event}/attribution", json={"zone_code": "WARN-HH-02"})
        south_action = client.post(f"/api/red_tide_alert/{south_event}/actions", json={
            "action": "确认消散", "station_code": "BH-006",
        }).json()
        assert south_action["ok"] is True
        assert find_alert(south_event)["消散凭证"]["办理区划编号"] == "WARN-HH-02"
        assert find_alert(north_event)["消散凭证"]["办理区划编号"] == "WARN-HH-01"


class TestPipelineZoneAssociation:
    def test_analysis_chain_uses_zone_code_basis(self):
        # 自造一条归属北部预警区的活跃事件，保证链路能看到区划编号关联
        entry_id = make_ambiguous_huanghaiwan()
        client.post(f"/api/red-tide/{entry_id}/attribution", json={"zone_code": "WARN-HH-01"})
        resp = client.get("/api/pipeline/analysis-chain?station=黄海监测站")
        data = resp.json()
        red_tide_nodes = [n for n in data["chain"] if n["module"] == "red_tide_alert"]
        assert red_tide_nodes
        confirmed = [n for n in red_tide_nodes if n.get("zone_code") == "WARN-HH-01"]
        assert confirmed, "黄海监测站链路应通过区划编号关联到本区划赤潮"
        assert all(n["match_basis"] == "zone_code" for n in confirmed)
        # 区划编号与原文本都在链路数据里
        node = confirmed[0]
        assert "区划编号" in node["data"] and "原发生海域" in node["data"]

    def test_station_health_reports_duty_zone(self):
        resp = client.get("/api/pipeline/station-health?station=黄海监测站").json()
        assert resp["duty_zone_code"] == "WARN-HH-01"
        # 黄海北部有持续中的赤潮
        assert resp["red_tide_active"] is True

    def test_station_health_does_not_leak_other_zone(self):
        # 东海站点的健康视图不应把黄海事件算作自己的赤潮
        resp = client.get("/api/pipeline/station-health?station=东海监测站").json()
        assert resp["duty_zone_code"] == "WARN-DH-01"
        assert resp["red_tide_active"] is True  # 东海自己的 id=3 已上报

    def test_known_zone_station_does_not_ingest_other_zone_same_name_event(self):
        """已知值班区划后，重复简称不能把另一区划的同名事件串进分析链。"""
        # 两个黄海湾同名事件分别核对到北部、南部
        north_event = make_ambiguous_huanghaiwan()
        south_event = make_ambiguous_huanghaiwan()
        client.post(f"/api/red-tide/{north_event}/attribution", json={"zone_code": "WARN-HH-01"})
        client.post(f"/api/red-tide/{south_event}/attribution", json={"zone_code": "WARN-HH-02"})

        data = client.get("/api/pipeline/analysis-chain?station=黄海监测站").json()
        red_tide_ids = {
            n["record_id"]: n for n in data["chain"] if n["module"] == "red_tide_alert"
        }
        # 北部站点只拿到北部区划事件，南部同名事件不得出现
        assert north_event in red_tide_ids
        assert south_event not in red_tide_ids
        assert all(
            n["match_basis"] in ("zone_code", "pending_review")
            for n in red_tide_ids.values()
        )

    def test_pending_review_event_flagged_in_chain(self):
        entry_id = make_ambiguous_huanghaiwan()
        data = client.get("/api/pipeline/analysis-chain?station=黄海监测站").json()
        node = next(
            (n for n in data["chain"] if n["module"] == "red_tide_alert" and n["record_id"] == entry_id),
            None,
        )
        assert node is not None
        assert node["match_basis"] == "pending_review"
        assert node["attribution"] == "待确认"
        assert "WARN-HH-01" in node["candidate_zones"]
