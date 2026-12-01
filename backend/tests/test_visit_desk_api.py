"""到访办理台 API 集成测试：覆盖接待员完整办理链路与跨模块联动。"""
from __future__ import annotations

from fastapi.testclient import TestClient
import pytest

from app.services.visit_desk import desk


@pytest.fixture(autouse=True)
def reset_desk():
    desk.reset()
    resp = TestClient(__import__("app.main", fromlist=["app"]).app).post("/api/visit-desk/reset")
    assert resp.status_code == 200
    yield
    desk.reset()


class TestBoardAPI:
    def test_board_by_district(self, client: TestClient):
        body = client.get("/api/visit-desk/board").json()
        assert body["ok"] is True
        east, west = body["districts"]
        assert east["片区"] == "湿地东岸"
        assert east["签到人数"] == 6
        assert east["待处理许可"] == 1
        assert west["quota"]["剩余名额"] == 2

    def test_reservation_detail_has_checkins_and_pending(self, client: TestClient):
        body = client.get("/api/visit-desk/reservations/RSV-EAST-001").json()
        assert body["ok"] is True
        assert body["签到人数"] == 6
        assert len(body["签到记录"]) == 6
        assert body["待处理许可"] == 1
        assert body["预约"]["未到访人数"] == 4


class TestReleaseAPI:
    def test_release_round_and_reconcile(self, client: TestClient):
        result = client.post("/api/visit-desk/release-round", json={}).json()
        assert [item["编号"] for item in result["released"]] == ["TRF-EAST-001"]
        assert [item["编号"] for item in result["waiting"]] == ["RSV-WEST-002"]

        reconcile = client.get("/api/visit-desk/reconcile").json()
        assert reconcile["balanced"] is True
        assert reconcile["totals"]["占名额人数"] == 6

    def test_waiting_pair_then_retry_after_new_slots(self, client: TestClient):
        client.post("/api/visit-desk/release-round", json={})
        capacity = client.post(
            "/api/visit-desk/districts/west/capacity", json={"delta": 2}
        ).json()
        assert capacity["ok"] is True
        assert capacity["quota"]["剩余名额"] == 2

        retried = client.post("/api/visit-desk/retry-pending", json={}).json()
        assert [item["编号"] for item in retried["released"]] == ["RSV-WEST-002"]
        detail = client.get("/api/visit-desk/reservations/RSV-WEST-002").json()
        assert detail["预约"]["已入区人数"] == 2

    def test_single_application_release_endpoint(self, client: TestClient):
        body = client.post("/api/visit-desk/applications/2/release", json={}).json()
        assert body["ok"] is True
        assert body["permit"]["名额数"] == 2
        assert body["permit"]["片区"] == "west"

    def test_duplicate_window_submission(self, client: TestClient):
        first = client.post("/api/visit-desk/applications/2/release", json={}).json()
        second = client.post("/api/visit-desk/applications/2/release", json={}).json()
        assert first["ok"] is True
        assert second["ok"] is True
        assert second["already_registered"] is True
        permits = client.get("/api/visit-desk/permits").json()["items"]
        assert len([p for p in permits if p["预约id"] == 2]) == 1


class TestClosedDistrictAPI:
    def test_close_district_via_api(self, client: TestClient):
        body = client.post(
            "/api/visit-desk/districts/east/close",
            json={"community_record_id": 4},
        ).json()
        assert body["ok"] is True
        assert body["snapshot"]["状态"] == "关闭"
        board = client.get("/api/visit-desk/board").json()
        statuses = {row["key"]: row["状态"] for row in board["districts"]}
        assert statuses == {"east": "关闭", "west": "开放"}
        # 关闭后原签到仍可查。
        detail = client.get("/api/visit-desk/reservations/RSV-EAST-001").json()
        assert len(detail["签到记录"]) == 6

    def test_closed_district_rejects_new_permit(self, client: TestClient):
        client.post("/api/visit-desk/districts/west/close", json={})
        result = client.post("/api/visit-desk/applications/2/release", json={}).json()
        assert result["ok"] is False
        assert result["reason"] == "district_closed"

    def test_capacity_change_rejected_after_close(self, client: TestClient):
        client.post("/api/visit-desk/districts/west/close", json={})
        body = client.post(
            "/api/visit-desk/districts/west/capacity", json={"delta": 2}
        ).json()
        assert body["ok"] is False
        assert "已关闭" in body["message"]


class TestCrossModuleAPI:
    def test_community_execution_closes_shrink_district(self, client: TestClient):
        body = client.post(
            "/api/community/4/actions", json={"action": "完成执行"}
        ).json()
        assert body["ok"] is True
        detail = client.get("/api/community/4").json()
        assert detail["缩区执行状态"] == "已完成"
        assert detail["最终去向"]
        board = client.get("/api/visit-desk/board").json()
        assert board["districts"][0]["状态"] == "关闭"

    def test_community_final_whereabouts_after_transfer(self, client: TestClient):
        client.post("/api/visit-desk/release-round", json={})
        client.post("/api/community/4/actions", json={"action": "完成执行"})
        body = client.get("/api/visit-desk/community/4/whereabouts").json()
        destinations = {row["姓名"]: row["最终去向"] for row in body["最终去向"]}
        assert destinations["陈小雨"] == "入区（湿地西岸）"
        assert destinations["陈建国"] == "入区（湿地西岸）"
        assert destinations["张伟"].startswith("已离场")

    def test_tourism_reads_permits(self, client: TestClient):
        detail = client.get("/api/tourism/3").json()
        assert detail["有效许可数"] == 2
        assert len(detail["入区许可"]) == 2
        assert detail["可签到"] is True

    def test_tourism_approval_reads_permits(self, client: TestClient):
        body = client.post(
            "/api/tourism/3/actions", json={"action": "审批接待"}
        ).json()
        assert body["ok"] is True
        assert "入区许可" in body["message"]


class TestReceiptAPI:
    def test_receipts_sync_and_acknowledge(self, client: TestClient):
        client.post("/api/visit-desk/release-round", json={})
        receipts = client.get("/api/visit-desk/receipts").json()["items"]
        transfer_receipt = next(
            row for row in receipts
            if "陈小雨" in row["访客"] and row["签放结果"] == "已入区"
        )
        assert transfer_receipt["位置"] == "湿地西岸入口"
        ack = client.post(
            f"/api/visit-desk/receipts/{transfer_receipt['id']}/acknowledge",
            json={"attendant": "西岸值守员"},
        ).json()
        assert ack["ok"] is True
        assert ack["receipt"]["接应状态"] == "已接应"

    def test_waiting_pair_receipt_at_west_entrance(self, client: TestClient):
        client.post("/api/visit-desk/release-round", json={})
        receipts = client.get("/api/visit-desk/receipts").json()["items"]
        waiting = next(
            row for row in receipts
            if "林小满" in row["访客"] and row["接应状态"] == "待接应"
        )
        assert waiting["签放结果"] == "待名额"
        assert waiting["位置"] == "西岸入口"
