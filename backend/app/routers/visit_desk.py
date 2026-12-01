"""到访办理台 API：按片区看预约、签到、签放许可、社区接应与缩区核对。

前缀：/api/visit-desk
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.services.visit_desk import desk

router = APIRouter(prefix="/api/visit-desk", tags=["到访办理台"])


class CheckinPayload(BaseModel):
    visitor_ids: list[int] | None = None
    visitors: list[int] | None = None
    operator: str = "接待员"


class TransferPayload(BaseModel):
    target_district: str = "west"
    visitor_ids: list[int] | None = None
    visitors: list[int] | None = None
    operator: str = "接待员"


class ReleasePayload(BaseModel):
    visitor_ids: list[int] | None = None
    visitors: list[int] | None = None
    operator: str = "接待员"


class RoundPayload(BaseModel):
    application_ids: list[int] | None = None
    applications: list[int] | None = None
    prefer: str | None = None
    operator: str = "接待员"


class CapacityPayload(BaseModel):
    capacity: int | None = None
    delta: int | None = None
    date: str | None = None
    slot: str | None = None
    reason: str = ""


class ReceiptPayload(BaseModel):
    attendant: str = "社区值守员"


class ClosePayload(BaseModel):
    community_record_id: int | None = None
    reason: str = "社区共管完成执行"


class LeavePayload(BaseModel):
    operator: str = "接待员"


def _ids(*values: list[int] | None) -> list[int] | None:
    for value in values:
        if value:
            return value
    return None


@router.get("/board")
def get_board() -> dict[str, Any]:
    """接待台总览：按片区排列的预约、签到人数与待处理许可。"""
    return {"ok": True, **desk.board()}


@router.get("/reservations")
def list_reservations(district: str | None = None) -> dict[str, Any]:
    rows = desk.list_reservations(district)
    return {"ok": True, "items": rows, "total": len(rows)}


@router.get("/reservations/{reservation_id}")
def get_reservation(reservation_id: str) -> dict[str, Any]:
    detail = desk.reservation_detail(reservation_id)
    if detail is None:
        raise HTTPException(status_code=404, detail=f"预约 {reservation_id} 不存在")
    return {"ok": True, **detail}


@router.post("/reservations/{reservation_id}/checkin")
def checkin(reservation_id: str, payload: CheckinPayload) -> dict[str, Any]:
    visitors, message = desk.checkin(
        reservation_id,
        _ids(payload.visitor_ids, payload.visitors),
        operator=payload.operator,
    )
    return {"ok": visitors is not None, "message": message, "visitors": visitors}


@router.post("/reservations/{reservation_id}/transfer")
def transfer(reservation_id: str, payload: TransferPayload) -> dict[str, Any]:
    application, message = desk.create_transfer(
        reservation_id,
        payload.target_district,
        _ids(payload.visitor_ids, payload.visitors),
        operator=payload.operator,
    )
    return {
        "ok": application is not None,
        "message": message,
        "application": application,
    }


@router.get("/applications")
def list_applications(status: str | None = None) -> dict[str, Any]:
    rows = desk.list_applications(status)
    return {"ok": True, "items": rows, "total": len(rows)}


@router.post("/applications/{application_id}/release")
def release_application(application_id: int, payload: ReleasePayload) -> dict[str, Any]:
    result, message = desk.release_application(
        application_id,
        operator=payload.operator,
        visitor_ids=_ids(payload.visitor_ids, payload.visitors),
    )
    if result is None:
        return {"ok": False, "message": message, "application": None}
    return {"ok": bool(result.get("ok")), "message": message, **result}


@router.post("/release-round")
def release_round(payload: RoundPayload) -> dict[str, Any]:
    """提交一轮签放：默认按受理顺序办理所有已受理/待名额申请。"""
    result = desk.release_round(
        _ids(payload.application_ids, payload.applications),
        prefer=payload.prefer,
        operator=payload.operator,
    )
    return {"ok": True, **result}


@router.post("/release-round/applications/{application_id}")
def release_single(application_id: int, payload: ReleasePayload) -> dict[str, Any]:
    result, message = desk.release_application(
        application_id,
        operator=payload.operator,
        visitor_ids=_ids(payload.visitor_ids, payload.visitors),
    )
    if result is None:
        return {"ok": False, "message": message, "application": None}
    return {"ok": bool(result.get("ok")), "message": message, **result}


@router.post("/retry-pending")
def retry_pending(payload: RoundPayload) -> dict[str, Any]:
    """新名额放出后，从原候办申请继续办理。"""
    result = desk.retry_pending(operator=payload.operator)
    return {"ok": True, **result}


@router.get("/permits")
def list_permits(reservation_id: int | None = None) -> dict[str, Any]:
    rows = desk.list_permits(reservation_id)
    return {"ok": True, "items": rows, "total": len(rows)}


@router.get("/receipts")
def list_receipts(status: str | None = None) -> dict[str, Any]:
    rows = desk.list_receipts(status)
    return {"ok": True, "items": rows, "total": len(rows)}


@router.post("/receipts/{receipt_id}/acknowledge")
def acknowledge_receipt(receipt_id: int, payload: ReceiptPayload) -> dict[str, Any]:
    receipt, message = desk.acknowledge_receipt(receipt_id, attendant=payload.attendant)
    return {"ok": receipt is not None, "message": message, "receipt": receipt}


@router.get("/districts")
def list_districts() -> dict[str, Any]:
    board = desk.board()
    return {"ok": True, "items": board["districts"], "total": len(board["districts"])}


@router.post("/districts/{district_key}/capacity")
def set_capacity(district_key: str, payload: CapacityPayload) -> dict[str, Any]:
    quota, message = desk.set_capacity(
        district_key,
        date=payload.date or "2026-12-01",
        slot=payload.slot or "09:00-11:00",
        capacity=payload.capacity,
        delta=payload.delta,
        reason=payload.reason,
    )
    return {"ok": quota is not None, "message": message, "quota": quota}


@router.post("/districts/{district_key}/close")
def close_district(district_key: str, payload: ClosePayload) -> dict[str, Any]:
    snapshot, message = desk.close_district(
        district_key,
        community_record_id=payload.community_record_id,
        reason=payload.reason,
    )
    return {"ok": snapshot is not None, "message": message, "snapshot": snapshot}


@router.get("/visitors/{visitor_id}/leave")
def leave_info(visitor_id: int) -> dict[str, Any]:
    visitor = desk._visitor(visitor_id)
    if visitor is None:
        raise HTTPException(status_code=404, detail=f"访客 {visitor_id} 不存在")
    return {"ok": True, "visitor": visitor}


@router.post("/visitors/{visitor_id}/leave")
def leave(visitor_id: int, payload: LeavePayload) -> dict[str, Any]:
    visitor, message = desk.leave(visitor_id, operator=payload.operator)
    return {"ok": visitor is not None, "message": message, "visitor": visitor}


@router.get("/reconcile")
def reconcile(date: str = "2026-12-01", slot: str = "09:00-11:00") -> dict[str, Any]:
    """用最终去向核对缩区执行，确认两处名额与实际去向一致。"""
    return {"ok": True, **desk.reconcile(date=date, slot=slot)}


@router.get("/community/{community_record_id}/whereabouts")
def community_whereabouts(community_record_id: int) -> dict[str, Any]:
    """社区共管执行核对：读取最终去向与接应清单。"""
    snapshot = desk.community_whereabouts(community_record_id)
    return {"ok": True, **snapshot}


@router.post("/reset")
def reset_desk() -> dict[str, Any]:
    """恢复到示例初始状态，便于演示和自动化测试重复执行。"""
    desk.reset()
    return {"ok": True, "message": "到访办理台已重置为初始示例"}
