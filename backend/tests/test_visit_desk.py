"""到访办理台领域服务测试：覆盖缩区、转区、名额争抢与回包中断恢复。"""
from __future__ import annotations

import threading

import pytest

from app.services.visit_desk import desk


@pytest.fixture(autouse=True)
def reset_desk():
    desk.reset()
    yield
    desk.reset()


class TestBoard:
    def test_board_groups_reservations_by_district(self):
        board = desk.board()
        assert [item["district"] for item in board["districts"]] == ["east", "west"]
        east = board["districts"][0]
        assert east["签到人数"] == 6
        assert east["待处理许可"] == 1
        assert [row["编号"] for row in east["预约列表"]] == ["RSV-EAST-001"]

    def test_west_has_two_remaining_slots(self):
        west = desk.board()["districts"][1]
        assert west["quota"]["剩余名额"] == 2
        assert west["quota"]["已用名额"] == 4

    def test_east_reservation_shows_six_checkins_and_four_absent(self):
        detail = desk.reservation_detail("RSV-EAST-001")
        assert detail["签到人数"] == 6
        assert len(detail["签到记录"]) == 6
        assert detail["预约"]["未到访人数"] == 4
        assert detail["预约"]["已离场人数"] == 4
        assert detail["待处理许可"] == 1

    def test_reservation_detail_lists_last_checkins_after_reopen(self):
        first = desk.reservation_detail("RSV-EAST-001")
        second = desk.reservation_detail(1)
        assert [r["姓名"] for r in second["签到记录"]] == [
            r["姓名"] for r in first["签到记录"]
        ]
        assert second["访客"][4]["状态"] == "待转区"


class TestReleaseRound:
    def test_transfer_takes_slots_and_new_pair_waits(self):
        result = desk.release_round()
        assert [item["编号"] for item in result["released"]] == ["TRF-EAST-001"]
        assert [item["编号"] for item in result["waiting"]] == ["RSV-WEST-002"]
        west = desk._quota("west")
        assert west["已用名额"] == 6
        assert west["剩余名额"] == 0

    def test_waiting_pair_stays_at_west_entrance(self):
        desk.release_round()
        pair = [v for v in desk.visitors if v["预约编号"] == "RSV-WEST-002"]
        assert all(v["状态"] == "待入区" for v in pair)
        assert all(v["位置"] == "西岸入口" for v in pair)
        assert not any(v["占名额"] for v in pair)

    def test_transferred_child_and_companion_move_together(self):
        desk.release_round()
        transferred = {v["姓名"]: v for v in desk.visitors if v["id"] in (5, 6)}
        assert transferred["陈小雨"]["状态"] == "已入区"
        assert transferred["陈建国"]["状态"] == "已入区"
        assert transferred["陈小雨"]["入区片区"] == "west"
        assert transferred["陈建国"]["入区片区"] == "west"
        # 东岸名额已释放，西岸各占一个。
        assert not transferred["陈小雨"]["最终去向"].startswith("东岸")

    def test_east_quota_released_after_transfer(self):
        desk.release_round()
        assert desk._quota("east")["已用名额"] == 0

    def test_reconcile_balances_both_districts(self):
        desk.release_round()
        result = desk.reconcile()
        assert result["balanced"] is True
        assert result["totals"]["mismatches"] == []
        assert result["totals"]["已入区人数"] == 6
        assert result["totals"]["占名额人数"] == 6

    def test_retry_pending_after_new_slots(self):
        desk.release_round()
        quota, message = desk.set_capacity("west", delta=2, reason="临时放出两个名额")
        assert quota["剩余名额"] == 2
        retried = desk.retry_pending()
        assert [item["编号"] for item in retried["released"]] == ["RSV-WEST-002"]
        pair = [v for v in desk.visitors if v["预约编号"] == "RSV-WEST-002"]
        assert all(v["状态"] == "已入区" for v in pair)
        assert all(v["占名额"] for v in pair)

    def test_duplicate_release_is_idempotent(self):
        first, _ = desk.release_application(1)
        second, message = desk.release_application(1)
        assert first["ok"] is True
        assert second["already_registered"] is True
        assert "无需重复办理" in message
        assert desk._quota("west")["已用名额"] == 6


class TestConcurrentSubmission:
    def test_two_windows_same_visitor_only_take_one_slot(self):
        results: list[dict] = []

        def submit():
            result, message = desk.release_application(1)
            results.append({**(result or {}), "message": message})

        threads = [threading.Thread(target=submit) for _ in range(2)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()

        permits = [p for p in desk.permits if p.get("申请id") == 1]
        assert len(permits) == 1
        assert desk._quota("west")["已用名额"] == 6
        # 两个窗口都收到成功回执，但只有一个真正新建了许可，另一个是幂等回放。
        assert all(item["ok"] for item in results)
        assert sum(1 for item in results if not item.get("already_registered")) == 1

    def test_second_window_cannot_double_book_visitor_by_new_application(self):
        desk.release_application(1)
        # 伪造另一份针对同一对访客的申请，模拟另一个窗口提交。
        desk.applications.append({
            "id": 99,
            "编号": "TRF-DUP-099",
            "类型": "转区联",
            "预约id": 1,
            "预约编号": "RSV-EAST-001",
            "目标片区": "west",
            "访客IDs": [5, 6],
            "访客": ["陈小雨", "陈建国"],
            "状态": "已受理",
            "占位": False,
            "说明": "重复提交",
            "created_at": "2026-12-01 10:00",
        })
        result, message = desk.release_application(99)
        assert result["ok"] is False
        assert result["reason"] == "already_registered"
        assert "未重复占位" in message
        assert desk._quota("west")["已用名额"] == 6


class TestPairingRules:
    def test_child_cannot_enter_without_companion(self):
        result, message = desk.release_application(2, visitor_ids=[15])
        assert result["ok"] is False
        assert result["reason"] == "pairing"
        assert "儿童" in message
        assert desk._quota("west")["剩余名额"] == 2

    def test_split_transfer_keeps_pair_waiting(self):
        result, message = desk.create_transfer(1, "west", [5])
        assert result is None
        assert "陪同人" in message

    def test_transfer_to_closed_district_rejected(self):
        desk.close_district("west")
        application, message = desk.create_transfer(1, "west", [5, 6])
        assert application is None
        assert "已关闭" in message


class TestClosedDistrict:
    def test_close_east_blocks_new_permits_but_keeps_checkins(self):
        desk.close_district("east", community_record_id=4)
        detail = desk.reservation_detail("RSV-EAST-001")
        assert len(detail["签到记录"]) == 6
        desk.applications.append({
            "id": 88,
            "编号": "TRF-EAST-088",
            "类型": "转区联",
            "预约id": 1,
            "预约编号": "RSV-EAST-001",
            "目标片区": "east",
            "访客IDs": [7],
            "访客": ["赵磊"],
            "状态": "已受理",
            "占位": False,
            "说明": "关闭后新许可",
            "created_at": "2026-12-01 10:00",
        })
        result, message = desk.release_application(88)
        assert result["ok"] is False
        assert result["reason"] == "district_closed"
        assert "已关闭" in message

    def test_close_east_keeps_west_open(self):
        desk.close_district("east", community_record_id=4)
        assert desk.districts["east"]["状态"] == "关闭"
        assert desk.districts["west"]["状态"] == "开放"
        result, _ = desk.release_application(1)
        assert result["ok"] is True

    def test_community_receives_final_whereabouts(self):
        desk.release_round()
        desk.close_district("east", community_record_id=4)
        snapshot = desk.community_whereabouts(4)
        assert snapshot["执行状态"] == "已完成"
        destinations = {row["姓名"]: row["最终去向"] for row in snapshot["最终去向"]}
        assert destinations["陈小雨"] == "入区（湿地西岸）"
        assert destinations["张伟"].startswith("已离场")
        assert any(
            receipt["位置"] == "湿地西岸入口" for receipt in snapshot["接应清单"]
        )

    def test_receipt_acknowledge_marks_attendant(self):
        desk.release_round()
        receipt = next(r for r in desk.list_receipts() if r["签放结果"] == "已入区")
        updated, message = desk.acknowledge_receipt(receipt["id"], attendant="东岸值守员")
        assert updated["接应人"] == "东岸值守员"
        assert updated["接应状态"] == "已接应"
        assert "接应" in message


class TestRecoveryAfterInterrupt:
    def test_reopen_after_partial_round_shows_unfinished(self):
        # 模拟回包中断：只办成了第一份，第二份没拿到许可。
        desk.release_round()
        detail = desk.reservation_detail("RSV-WEST-002")
        assert detail["预约"]["待入区人数"] == 2
        assert detail["预约"]["签到人数"] == 0
        assert detail["待处理许可"] == 1
        retry = desk.retry_pending()
        assert retry["waiting"] and retry["waiting"][0]["编号"] == "RSV-WEST-002"

    def test_checkin_is_persisted_for_next_open(self):
        desk.checkin("RSV-EAST-001", [7, 8])
        detail = desk.reservation_detail("RSV-EAST-001")
        assert detail["签到人数"] == 8
        assert len(detail["签到记录"]) == 8
        # 再次打开预约仍能看到上次签到。
        assert desk.reservation_detail(1)["签到人数"] == 8

    def test_leave_releases_slot(self):
        visitor, message = desk.leave(11)
        assert visitor["占名额"] is False
        assert desk._quota("west")["剩余名额"] == 3
        assert "离场" in message

    def test_child_cannot_leave_without_companion(self):
        result, message = desk.leave(13)
        assert result is None
        assert "陪同人" in message
        assert desk._quota("west")["剩余名额"] == 2
