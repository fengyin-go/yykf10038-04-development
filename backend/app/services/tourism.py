"""__NAME__领域服务：字段、状态和动作来自业务配置，数据处理骨架由基类复用。"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services.visit_desk import desk
from app.services.visit_desk_cross import (
    tourism_checkin,
    tourism_transfer,
    tourism_visit_view,
)
from app.store import store


class TourismService(BaseModuleService):
    MODULE = "tourism"
    ENTITY = "访客"
    OPERATION_TERM = "审批接待"
    LIST_FIELDS = ["访客姓名", "到访日期", "到访区域", "活动类型", "接待人员", "合规情况", "访客状态", "备注说明"]
    REQUIRED_FIELDS = ["访客姓名", "到访日期", "到访区域"]
    STATUS_ORDER = ["草稿", "待审批", "已接待", "已离开"]
    ACTION_RULES = {"审批接待": "已接待", "纠正违规": "草稿", "登记离开": "已离开"}
    NEGATIVE_ACTIONS = []

    def get_entry(self, entry_id: int) -> dict[str, Any] | None:
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None
        view, _ = tourism_visit_view(entry_id)
        if view is None:
            return entry
        # 审批接待页直接展示入区许可、签到状态和可办理的转区动作。
        return {
            **entry,
            "入区许可": view["入区许可"],
            "有效许可数": view["有效许可数"],
            "关联预约": view["预约"],
            "预约列表": view["预约列表"],
            "访客明细": view["访客明细"],
            "可签到": view["可签到"],
            "可转区": view["可转区"],
        }

    def run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        if action in ("办理签到", "访客签到"):
            result, message = tourism_checkin(entry_id)
            if result is None:
                return None, message
            return self.get_entry(entry_id), message
        if action in ("转至开放片区", "办理转区"):
            view, _ = tourism_visit_view(entry_id)
            if view is None:
                return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
            origin = {row["片区"] for row in view["预约列表"]}
            target = next(
                (
                    key for key, district in sorted(desk.districts.items())
                    if district["状态"] == "开放" and key not in origin
                ),
                None,
            )
            if target is None:
                return None, "当前没有可转入的开放片区"
            result, message = tourism_transfer(entry_id, target)
            if result is None:
                return None, message
            return self.get_entry(entry_id), message
        if action != "审批接待":
            return super().run_action(entry_id, action)
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        view, _ = tourism_visit_view(entry_id)
        if view is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        # 审批前必须能读到入区许可；没有许可时按普通流程受理，不阻断。
        permits = view["入区许可"]
        entry["status"] = "已接待"
        entry["pending"] = False
        entry["abnormal"] = False
        hint = (
            f"，已读取 {len(permits)} 条入区许可"
            if permits
            else "，尚未关联入区许可，可到到访办理台办理"
        )
        return self.get_entry(entry_id), f"{self.ENTITY}已审批接待{hint}"
