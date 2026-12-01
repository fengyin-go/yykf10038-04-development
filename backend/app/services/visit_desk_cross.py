"""到访办理台：接待员按片区办理签到、入区许可、转区与社区接应。

与 `community`（社区共管）和 `tourism`（访客管理）联动：
- 访客管理在审批接待时读取入区许可；
- 社区共管完成执行时按最终去向核对缩区，并生成接应清单。
"""
from __future__ import annotations

from typing import Any

from app.services.visit_desk import desk
from app.store import store


def _match_reservations(entry: dict[str, Any]) -> list[dict[str, Any]]:
    """把访客管理记录匹配到当日预约：优先预约编号，其次日期 + 到访区域。

    「清水河湿地」同时覆盖东、西两岸，因此会匹配到当日全部湿地预约。
    """
    code = entry.get("预约编号")
    if code:
        reservation = desk._reservation(code)
        if reservation is not None:
            return [reservation]
    visit_date = entry.get("到访日期")
    area = str(entry.get("到访区域", ""))
    if not area or area == "全保护区":
        return [
            row for row in desk.reservations
            if not visit_date or row["日期"] == visit_date
        ]
    matched: list[dict[str, Any]] = []
    for row in desk.reservations:
        if visit_date and row["日期"] != visit_date:
            continue
        district = desk.districts[row["片区"]]
        names = [district["名称"], *district.get("别名", [])]
        if any(name in area for name in names):
            matched.append(row)
    if matched:
        return matched
    # 「清水河湿地」这类片区级写法：当日湿地范围内所有预约都算。
    if "清水河湿地" in area or "湿地" in area:
        return [
            row for row in desk.reservations
            if not visit_date or row["日期"] == visit_date
        ]
    return []


def tourism_visit_view(entry_id: int) -> tuple[dict[str, Any] | None, str]:
    """访客管理详情：读取入区许可，并给接待员签到/转区入口。"""
    entry = store.find("tourism", entry_id)
    if entry is None:
        return None, f"访客 {entry_id} 不存在或已归档"
    reservations = _match_reservations(entry)
    permits: list[dict[str, Any]] = []
    visitors: list[dict[str, Any]] = []
    reservation_views: list[dict[str, Any]] = []
    for reservation in reservations:
        permits.extend(desk.list_permits(int(reservation["id"])))
        visitors.extend([
            visitor
            for visitor in desk.visitors
            if int(visitor.get("预约id", 0)) == int(reservation["id"])
        ])
        reservation_views.append(desk._reservation_summary(reservation))
    open_permits = [permit for permit in permits if permit["状态"] in ("有效", "部分离场")]
    open_districts = [
        key for key, district in desk.districts.items() if district["状态"] == "开放"
    ]
    view = {
        "module": "tourism",
        "entry_id": entry_id,
        "访客": entry,
        "reservations": reservation_views,
        "预约": reservation_views[0] if reservation_views else None,
        "预约列表": reservation_views,
        "permits": permits,
        "入区许可": permits,
        "有效许可数": len(open_permits),
        "visitors": visitors,
        "访客明细": visitors,
        "can_checkin": bool(reservations) and any(
            desk.districts[row["片区"]]["状态"] == "开放" for row in reservations
        ),
        "可签到": bool(reservations) and any(
            desk.districts[row["片区"]]["状态"] == "开放" for row in reservations
        ),
        # 可转区 = 存在开放的片区，且该访客的预约不在其中（或原片区已关闭）。
        "can_transfer": bool(open_districts) and any(
            row["片区"] not in open_districts for row in reservations
        ),
        "可转区": bool(open_districts) and any(
            row["片区"] not in open_districts for row in reservations
        ),
    }
    return view, f"访客「{entry.get('访客姓名')}」读取到 {len(permits)} 条入区许可"


def community_execution_view(entry_id: int) -> tuple[dict[str, Any] | None, str]:
    """社区共管详情：读取到访办理台同步的最终去向与接应清单。"""
    entry = store.find("community", entry_id)
    if entry is None:
        return None, f"共管记录 {entry_id} 不存在或已归档"
    snapshot = desk.community_whereabouts(entry_id)
    return {
        "module": "community",
        "entry_id": entry_id,
        "共管记录": entry,
        "最终去向": snapshot.get("最终去向", []),
        "接应清单": snapshot.get("接应清单", []),
        "签到记录": snapshot.get("签到记录", []),
        "片区": snapshot.get("片区", []),
        "执行状态": snapshot.get("执行状态", "未关闭"),
        "community_record_id": entry_id,
    }, f"社区共管「{entry.get('社区名称')}」读取到 {len(snapshot.get('接应清单', []))} 条接应清单"


def tourism_checkin(
    entry_id: int, visitor_ids: list[int] | None = None
) -> tuple[dict[str, Any] | None, str]:
    """访客管理侧办理签到：把当日预约中的访客签到落到办理台。"""
    entry = store.find("tourism", entry_id)
    if entry is None:
        return None, f"访客 {entry_id} 不存在或已归档"
    reservations = _match_reservations(entry)
    if not reservations:
        return None, f"访客「{entry.get('访客姓名')}」当日没有对应预约，无法签到"
    checked: list[dict[str, Any]] = []
    messages: list[str] = []
    for reservation in reservations:
        if desk.districts[reservation["片区"]]["状态"] != "开放":
            messages.append(f"预约「{reservation['编号']}」所在片区已关闭，不能签到")
            continue
        rows, message = desk.checkin(reservation["编号"], visitor_ids or None)
        if rows:
            checked.extend(rows)
        messages.append(message)
    if not checked:
        return None, "；".join(messages) or "没有可签到的访客"
    return {
        "module": "tourism",
        "entry_id": entry_id,
        "checkins": checked,
        "签到记录": checked,
        "checked_in": len(checked),
    }, "；".join(messages)


def tourism_transfer(
    entry_id: int,
    target_district: str,
    visitor_ids: list[int] | None = None,
) -> tuple[dict[str, Any] | None, str]:
    """访客管理侧办理转至开放片区：生成转区联等待签放。"""
    entry = store.find("tourism", entry_id)
    if entry is None:
        return None, f"访客 {entry_id} 不存在或已归档"
    reservations = _match_reservations(entry)
    if not reservations:
        return None, f"访客「{entry.get('访客姓名')}」当日没有对应预约，无法转区"
    applications: list[dict[str, Any]] = []
    messages: list[str] = []
    for reservation in reservations:
        application, message = desk.create_transfer(
            reservation["编号"], target_district, visitor_ids or None
        )
        messages.append(message)
        if application is not None:
            applications.append(application)
    if not applications:
        return None, "；".join(messages)
    return {
        "module": "tourism",
        "entry_id": entry_id,
        "applications": applications,
        "申请": applications,
    }, "；".join(messages)


def community_finish_execution(entry_id: int) -> tuple[dict[str, Any] | None, str]:
    """社区共管完成执行：关闭片区并生成最终去向快照。"""
    entry = store.find("community", entry_id)
    if entry is None:
        return None, f"共管记录 {entry_id} 不存在或已归档"
    entry["status"] = "已完成"
    entry["pending"] = False
    entry["共管状态"] = "已结项"
    closed = []
    for key, district in desk.districts.items():
        # 只关闭本次缩区涉及的片区，保持开放的片区继续接待。
        if int(district.get("社区共管记录", 0)) == int(entry_id) and district.get("缩区"):
            snapshot, message = desk.close_district(
                key,
                community_record_id=entry_id,
                reason=f"社区共管「{entry.get('社区名称')}」完成执行",
            )
            if snapshot is not None:
                closed.append(snapshot)
    if closed:
        merged = desk.community_whereabouts(entry_id)
        merged["执行状态"] = "已完成"
        desk.community_snapshots[int(entry_id)] = merged
        return merged, f"共管记录「{entry.get('社区名称')}」已关闭 {len(closed)} 个片区，最终去向已同步"
    snapshot = desk.community_whereabouts(entry_id)
    snapshot.setdefault("缩区执行", [])
    snapshot["执行状态"] = "已完成"
    return snapshot, (
        f"共管记录「{entry.get('社区名称')}」已完成，但未找到关联片区"
    )
