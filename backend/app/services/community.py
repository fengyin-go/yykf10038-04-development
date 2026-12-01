"""__NAME__领域服务：字段、状态和动作来自业务配置，数据处理骨架由基类复用。"""
from __future__ import annotations

from typing import Any

from app.services.base import BaseModuleService
from app.services.visit_desk_cross import community_execution_view, community_finish_execution
from app.store import store


class CommunityService(BaseModuleService):
    MODULE = "community"
    ENTITY = "共管记录"
    OPERATION_TERM = "确认共识"
    LIST_FIELDS = ["社区名称", "共管区域", "共管事项", "参与户数", "协商日期", "达成共识", "共管状态", "备注说明"]
    REQUIRED_FIELDS = ["社区名称", "共管区域", "共管事项"]
    STATUS_ORDER = ["草稿", "协商中", "已共识", "执行中", "已完成"]
    ACTION_RULES = {"确认共识": "已共识", "调整事项": "协商中", "完成执行": "已完成"}
    NEGATIVE_ACTIONS = []

    def get_entry(self, entry_id: int) -> dict[str, Any] | None:
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None
        view, _ = community_execution_view(entry_id)
        if view is None:
            return entry
        # 详情页可直接读到到访办理台同步的最终去向与接应清单。
        return {
            **entry,
            "最终去向": view["最终去向"],
            "接应清单": view["接应清单"],
            "签到记录": view["签到记录"],
            "涉及片区": view["片区"],
            "缩区执行状态": view["执行状态"],
        }

    def run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        if action != "完成执行":
            return super().run_action(entry_id, action)
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        snapshot, message = community_finish_execution(entry_id)
        if snapshot is None:
            return None, message
        entry["status"] = "已完成"
        entry["pending"] = False
        entry["abnormal"] = False
        return self.get_entry(entry_id), message
