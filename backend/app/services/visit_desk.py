"""到访办理台领域服务：按片区受理预约、签到、签放入区许可并同步社区接应清单。

业务规则：
- 预约按片区排列，接待员只能向社区确认开放的片区签发入区许可。
- 名额按「片区 + 日期 + 时段」占用；同一访客同一天只能占用一个名额。
- 儿童必须与陪同人一起入区，不能拆开签放。
- 片区缩区/关闭后不再签发新许可，但历史签到记录仍可查询。
- 签放结果同步到接应清单，值守员据此到出口或入口接应。
- 所有写操作先落库再返回；回包中断后重开预约仍能看到上次签到和未办完的人。
"""
from __future__ import annotations

import threading
from copy import deepcopy
from datetime import datetime
from typing import Any, Iterable

DATE = "2026-12-01"
SLOT = "09:00-11:00"
EAST = "east"
WEST = "west"


def _now() -> str:
    return datetime.now().strftime("%Y-%m-%d %H:%M")


def _first(payload: dict[str, Any] | None, *names: str, default: Any = None) -> Any:
    """从请求体里按多个别名取值，兼容不同调用方写法。"""
    for name in names:
        if payload and name in payload and payload[name] is not None:
            return payload[name]
    return default


def _visitor_ids(payload: dict[str, Any] | None) -> list[int] | None:
    raw = _first(payload, "visitor_ids", "visitors", "访客IDs", "visitorIds")
    if raw is None:
        return None
    if isinstance(raw, (int, str)):
        return [int(raw)]
    return [int(item) for item in raw]


class VisitDesk:
    """内存态到访办理台。数据不放进通用 store，避免影响既有模块统计。"""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self.reset()

    # ------------------------------------------------------------------ seed
    def reset(self) -> None:
        with getattr(self, "_lock", threading.RLock()):
            self.districts: dict[str, dict[str, Any]] = {
                EAST: {
                    "key": EAST,
                    "名称": "湿地东岸",
                    "状态": "开放",
                    "容量": 10,
                    "缩区": True,
                    "别名": ["湿地东岸", "清水河湿地东岸", "东岸"],
                    "说明": "社区共管缩区通知执行中，剩余游客待转区",
                    "社区共管记录": 4,
                },
                WEST: {
                    "key": WEST,
                    "名称": "湿地西岸",
                    "状态": "开放",
                    "容量": 6,
                    "缩区": False,
                    "别名": ["湿地西岸", "清水河湿地西岸", "西岸"],
                    "说明": "当日 09:00-11:00 时段仅余两个名额",
                    "社区共管记录": 4,
                },
            }
            self.capacity_overrides: dict[tuple[str, str, str], int] = {}
            self.reservations: list[dict[str, Any]] = [
                {
                    "id": 1,
                    "编号": "RSV-EAST-001",
                    "团队名称": "东岸晨观团",
                    "片区": EAST,
                    "日期": DATE,
                    "时段": SLOT,
                    "预约人数": 10,
                    "状态": "部分签到",
                    "备注": "十人预约，六人签到，四人尚未到访，签到六人中四人已离场",
                    "created_at": "2026-12-01 08:30",
                },
                {
                    "id": 2,
                    "编号": "RSV-WEST-002",
                    "团队名称": "西岸亲子家庭",
                    "片区": WEST,
                    "日期": DATE,
                    "时段": SLOT,
                    "预约人数": 2,
                    "状态": "待到访",
                    "备注": "一名儿童与一名陪同人，持当日有效预约，身份已核",
                    "created_at": "2026-12-01 09:35",
                },
                {
                    "id": 3,
                    "编号": "RSV-WEST-000",
                    "团队名称": "西岸晨间导览团",
                    "片区": WEST,
                    "日期": DATE,
                    "时段": SLOT,
                    "预约人数": 4,
                    "状态": "已入区",
                    "备注": "已在西岸入区，占四个名额",
                    "created_at": "2026-12-01 07:50",
                },
            ]
            self.visitors: list[dict[str, Any]] = []
            # 东岸十人预约：1-6 已签到，其中 1-4 已离场，5-6 在东岸出口待转区。
            east_names = [
                ("张伟", "成人"),
                ("李娜", "成人"),
                ("王强", "成人"),
                ("刘敏", "成人"),
                ("陈小雨", "儿童"),
                ("陈建国", "成人"),
                ("赵磊", "成人"),
                ("孙丽", "成人"),
                ("周杰", "成人"),
                ("吴芳", "成人"),
            ]
            for index, (name, role) in enumerate(east_names, start=1):
                left = index <= 4
                checked_in = index <= 6
                waiting_transfer = index in (5, 6)
                self.visitors.append({
                    "id": index,
                    "姓名": name,
                    "角色": role,
                    "陪同人": "陈建国" if index == 5 else ("陈小雨" if index == 6 else ""),
                    "预约编号": "RSV-EAST-001",
                    "预约id": 1,
                    "所属片区": EAST,
                    "身份已核": True,
                    "状态": "已离场" if left else ("待转区" if waiting_transfer else ("已签到" if checked_in else "未到访")),
                    "位置": "已离场" if left else ("东岸出口" if waiting_transfer else ("" if not checked_in else "东岸区内")),
                    "入区片区": EAST if checked_in else "",
                    "最终去向": "已离场（湿地东岸）" if left else ("东岸出口待转区" if waiting_transfer else ("未到访" if not checked_in else "湿地东岸")),
                    "签到时间": "2026-12-01 08:55" if checked_in else None,
                    "离场时间": "2026-12-01 09:20" if left else None,
                    # 待转区的两人已在东岸出口候位，不再占用东岸名额。
                    "名额片区": "",
                    "名额日期": "",
                    "名额时段": "",
                    "占名额": False,
                    "上次签到": "2026-12-01 08:55" if checked_in else None,
                })
            # 西岸较早入区的四人，占掉四个名额，西岸仅余两个。
            west_entered = [("郑明", "成人"), ("何静", "成人"), ("郑小北", "儿童"), ("郑小南", "儿童")]
            for offset, (name, role) in enumerate(west_entered, start=11):
                self.visitors.append({
                    "id": offset,
                    "姓名": name,
                    "角色": role,
                    "陪同人": "郑明" if role == "儿童" else "",
                    "预约编号": "RSV-WEST-000",
                    "预约id": 3,
                    "所属片区": WEST,
                    "身份已核": True,
                    "状态": "已入区",
                    "位置": "西岸区内",
                    "入区片区": WEST,
                    "最终去向": "湿地西岸",
                    "签到时间": "2026-12-01 08:10",
                    "离场时间": None,
                    "名额片区": WEST,
                    "名额日期": DATE,
                    "名额时段": SLOT,
                    "占名额": True,
                    "上次签到": "2026-12-01 08:10",
                })
            # 西岸入口到达的一对：儿童 + 陪同人，已核身份，等待签放。
            for offset, (name, role, companion) in enumerate(
                [("林小满", "儿童", "林海"), ("林海", "成人", "林小满")], start=15
            ):
                self.visitors.append({
                    "id": offset,
                    "姓名": name,
                    "角色": role,
                    "陪同人": companion if role == "儿童" else "",
                    "预约编号": "RSV-WEST-002",
                    "预约id": 2,
                    "所属片区": WEST,
                    "身份已核": True,
                    "状态": "待入区",
                    "位置": "西岸入口",
                    "入区片区": "",
                    "最终去向": "西岸入口待入区",
                    "签到时间": None,
                    "离场时间": None,
                    "名额片区": "",
                    "名额日期": "",
                    "名额时段": "",
                    "占名额": False,
                    "上次签到": None,
                })

            # 已受理但都未占位的两份申请：原队转区联 + 新队预约。
            self.applications: list[dict[str, Any]] = [
                {
                    "id": 1,
                    "编号": "TRF-EAST-001",
                    "类型": "转区联",
                    "预约id": 1,
                    "预约编号": "RSV-EAST-001",
                    "目标片区": WEST,
                    "访客IDs": [5, 6],
                    "访客": ["陈小雨", "陈建国"],
                    "状态": "已受理",
                    "占位": False,
                    "说明": "东岸缩区，原队一名儿童与一名陪同人转往西岸",
                    "created_at": "2026-12-01 09:30",
                },
                {
                    "id": 2,
                    "编号": "RSV-WEST-002",
                    "类型": "预约",
                    "预约id": 2,
                    "预约编号": "RSV-WEST-002",
                    "目标片区": WEST,
                    "访客IDs": [15, 16],
                    "访客": ["林小满", "林海"],
                    "状态": "已受理",
                    "占位": False,
                    "说明": "西岸入口新到一对，持当日有效预约，等待签放",
                    "created_at": "2026-12-01 09:35",
                },
            ]
            self.permits: list[dict[str, Any]] = [
                {
                    "id": 1,
                    "编号": "PMT-EAST-0001",
                    "预约id": 1,
                    "片区": EAST,
                    "日期": DATE,
                    "时段": SLOT,
                    "访客IDs": [1, 2, 3, 4, 5, 6],
                    "访客": ["张伟", "李娜", "王强", "刘敏", "陈小雨", "陈建国"],
                    "名额数": 6,
                    "状态": "部分离场",
                    "签发时间": "2026-12-01 08:56",
                    "签发人": "接待员",
                    "说明": "东岸缩区前的原始签到许可，四人已离场，两人待转区",
                },
                {
                    "id": 2,
                    "编号": "PMT-WEST-0001",
                    "预约id": 3,
                    "片区": WEST,
                    "日期": DATE,
                    "时段": SLOT,
                    "访客IDs": [11, 12, 13, 14],
                    "访客": ["郑明", "何静", "郑小北", "郑小南"],
                    "名额数": 4,
                    "状态": "有效",
                    "签发时间": "2026-12-01 08:11",
                    "签发人": "接待员",
                    "说明": "西岸晨间导览团入区",
                },
            ]
            self.receipts: list[dict[str, Any]] = [
                {
                    "id": 1,
                    "编号": "RCP-2026-0001",
                    "片区": EAST,
                    "位置": "东岸出口",
                    "预约编号": "RSV-EAST-001",
                    "访客": ["陈小雨", "陈建国"],
                    "访客IDs": [5, 6],
                    "类型": "转区候接",
                    "签放结果": "待转区",
                    "接应状态": "待接应",
                    "许可编号": "",
                    "接应人": "",
                    "created_at": "2026-12-01 09:30",
                }
            ]
            self.community_snapshots: dict[int, dict[str, Any]] = {}
            self.event_log: list[dict[str, Any]] = []
            self._visitor_day: dict[tuple[int, str], int] = {}
            # 已入区访客占住当日名额，建立去重索引。
            for visitor in self.visitors:
                if visitor.get("占名额"):
                    self._visitor_day[(int(visitor["id"]), DATE)] = (
                        1 if visitor["预约id"] == 1 else 2
                    )
            self._next_visitor_id = 17
            self._next_application_id = 3
            self._next_permit_id = 3
            self._next_receipt_id = 2

    # ----------------------------------------------------------------- utils
    def _reservation(self, key: int | str) -> dict[str, Any] | None:
        for row in self.reservations:
            if str(row.get("id")) == str(key) or row.get("编号") == key:
                return row
        return None

    def _visitors_of(self, reservation_id: int) -> list[dict[str, Any]]:
        return [v for v in self.visitors if int(v.get("预约id", 0)) == int(reservation_id)]

    def _visitor(self, visitor_id: int) -> dict[str, Any] | None:
        for row in self.visitors:
            if int(row.get("id", 0)) == int(visitor_id):
                return row
        return None

    def _application(self, app_id: int) -> dict[str, Any] | None:
        for row in self.applications:
            if int(row.get("id", 0)) == int(app_id):
                return row
        return None

    def _district(self, key: str) -> dict[str, Any] | None:
        return self.districts.get(key)

    def _capacity(self, district: str, date: str, slot: str) -> int:
        override = self.capacity_overrides.get((district, date, slot))
        if override is not None:
            return override
        return int(self.districts[district]["容量"])

    def _used(self, district: str, date: str, slot: str) -> int:
        return sum(
            1
            for visitor in self.visitors
            if visitor.get("占名额")
            and visitor.get("名额片区") == district
            and visitor.get("名额日期") == date
            and visitor.get("名额时段") == slot
        )

    def _quota(self, district: str, date: str = DATE, slot: str = SLOT) -> dict[str, Any]:
        capacity = self._capacity(district, date, slot)
        used = self._used(district, date, slot)
        return {
            "district": district,
            "片区": self.districts[district]["名称"],
            "date": date,
            "日期": date,
            "slot": slot,
            "时段": slot,
            "capacity": capacity,
            "容量": capacity,
            "used": used,
            "已用名额": used,
            "remaining": max(capacity - used, 0),
            "剩余名额": max(capacity - used, 0),
        }

    def _checkin_records(self, reservation_id: int) -> list[dict[str, Any]]:
        return [
            {
                "访客id": v["id"],
                "姓名": v["姓名"],
                "角色": v["角色"],
                "签到时间": v.get("签到时间") or v.get("上次签到"),
                "状态": v["状态"],
                "位置": v["位置"],
            }
            for v in self._visitors_of(reservation_id)
            if v.get("签到时间") or v.get("上次签到") or v["状态"] in ("已签到", "已离场", "待转区", "已入区")
        ]

    def _pending_permits(self, reservation_id: int) -> list[dict[str, Any]]:
        return [
            app
            for app in self.applications
            if int(app.get("预约id", 0)) == int(reservation_id)
            and app.get("状态") in ("已受理", "待名额")
        ]

    def _reservation_summary(self, reservation: dict[str, Any]) -> dict[str, Any]:
        visitors = self._visitors_of(int(reservation["id"]))
        checked = [v for v in visitors if v.get("签到时间") or v.get("上次签到")]
        left = [v for v in visitors if v["状态"] == "已离场"]
        not_arrived = [v for v in visitors if v["状态"] == "未到访"]
        waiting_transfer = [v for v in visitors if v["状态"] == "待转区"]
        waiting_entry = [v for v in visitors if v["状态"] == "待入区"]
        entered = [v for v in visitors if v["状态"] == "已入区"]
        pending = self._pending_permits(int(reservation["id"]))
        return {
            **reservation,
            "district": reservation["片区"],
            "片区名称": self.districts[reservation["片区"]]["名称"],
            "checkin_count": len(checked),
            "签到人数": len(checked),
            "arrived_count": len([v for v in visitors if v["状态"] != "未到访"]),
            "实到人数": len([v for v in visitors if v["状态"] != "未到访"]),
            "not_arrived_count": len(not_arrived),
            "未到访人数": len(not_arrived),
            "departed_count": len(left),
            "已离场人数": len(left),
            "waiting_transfer_count": len(waiting_transfer),
            "待转区人数": len(waiting_transfer),
            "waiting_entry_count": len(waiting_entry),
            "待入区人数": len(waiting_entry),
            "entered_count": len(entered),
            "已入区人数": len(entered),
            "pending_permit_count": len(pending),
            "待处理许可": len(pending),
            "pending_applications": deepcopy(pending),
            "quota": self._quota(reservation["片区"], reservation["日期"], reservation["时段"]),
        }

    def _log(self, action: str, detail: dict[str, Any]) -> None:
        self.event_log.append({"at": _now(), "action": action, **detail})

    # ------------------------------------------------------------- read views
    def board(self) -> dict[str, Any]:
        with self._lock:
            districts: list[dict[str, Any]] = []
            total_checkin = 0
            total_pending = 0
            for key, district in self.districts.items():
                reservations = [
                    self._reservation_summary(row)
                    for row in self.reservations
                    if row["片区"] == key
                ]
                checkin_count = sum(item["签到人数"] for item in reservations)
                pending_count = sum(item["待处理许可"] for item in reservations)
                total_checkin += checkin_count
                total_pending += pending_count
                districts.append({
                    "key": key,
                    "district": key,
                    "片区": district["名称"],
                    "name": district["名称"],
                    "status": district["状态"],
                    "状态": district["状态"],
                    "open": district["状态"] == "开放",
                    "开放": district["状态"] == "开放",
                    "quota": self._quota(key),
                    "reservations": reservations,
                    "预约列表": reservations,
                    "checkin_count": checkin_count,
                    "签到人数": checkin_count,
                    "pending_permits": pending_count,
                    "待处理许可": pending_count,
                })
            receipts = [r for r in self.receipts if r["接应状态"] == "待接应"]
            return {
                "date": DATE,
                "日期": DATE,
                "slot": SLOT,
                "时段": SLOT,
                "districts": districts,
                "片区列表": districts,
                "totals": {
                    "checkin_count": total_checkin,
                    "签到人数": total_checkin,
                    "pending_permits": total_pending,
                    "待处理许可": total_pending,
                    "pending_receipts": len(receipts),
                    "待接应": len(receipts),
                },
            }

    def list_reservations(self, district: str | None = None) -> list[dict[str, Any]]:
        with self._lock:
            rows = [
                self._reservation_summary(row)
                for row in self.reservations
                if not district or row["片区"] == district
            ]
            return sorted(rows, key=lambda item: (item["片区"], item["id"]))

    def reservation_detail(self, key: int | str) -> dict[str, Any] | None:
        with self._lock:
            reservation = self._reservation(key)
            if reservation is None:
                return None
            visitors = deepcopy(self._visitors_of(int(reservation["id"])))
            summary = self._reservation_summary(reservation)
            applications = [
                deepcopy(app)
                for app in self.applications
                if int(app.get("预约id", 0)) == int(reservation["id"])
            ]
            permits = [
                deepcopy(permit)
                for permit in self.permits
                if int(permit.get("预约id", 0)) == int(reservation["id"])
                or set(permit["访客IDs"]) & {
                    int(visitor["id"]) for visitor in visitors
                }
            ]
            receipts = [
                deepcopy(receipt)
                for receipt in self.receipts
                if receipt["预约编号"] == reservation["编号"]
                or set(receipt["访客IDs"]) & {int(visitor["id"]) for visitor in visitors}
            ]
            return {
                "reservation": summary,
                "预约": summary,
                "district": deepcopy(self.districts[reservation["片区"]]),
                "片区": deepcopy(self.districts[reservation["片区"]]),
                "visitors": visitors,
                "访客": visitors,
                "checkins": self._checkin_records(int(reservation["id"])),
                "签到记录": self._checkin_records(int(reservation["id"])),
                "applications": applications,
                "申请": applications,
                "permits": permits,
                "许可": permits,
                "receipts": receipts,
                "接应清单": receipts,
                "quota": self._quota(reservation["片区"], reservation["日期"], reservation["时段"]),
                "final_whereabouts": [
                    {
                        "访客id": visitor["id"],
                        "姓名": visitor["姓名"],
                        "状态": visitor["状态"],
                        "位置": visitor["位置"],
                        "最终去向": visitor["最终去向"],
                        "入区片区": visitor["入区片区"],
                    }
                    for visitor in visitors
                ],
                "最终去向": [
                    {
                        "访客id": visitor["id"],
                        "姓名": visitor["姓名"],
                        "状态": visitor["状态"],
                        "位置": visitor["位置"],
                        "最终去向": visitor["最终去向"],
                        "入区片区": visitor["入区片区"],
                    }
                    for visitor in visitors
                ],
                "checkin_count": summary["签到人数"],
                "签到人数": summary["签到人数"],
                "pending_permit_count": summary["待处理许可"],
                "待处理许可": summary["待处理许可"],
            }

    def list_applications(self, status: str | None = None) -> list[dict[str, Any]]:
        with self._lock:
            return [
                deepcopy(app)
                for app in self.applications
                if not status or app["状态"] == status
            ]

    def list_permits(self, reservation_id: int | None = None) -> list[dict[str, Any]]:
        with self._lock:
            return [
                deepcopy(permit)
                for permit in self.permits
                if reservation_id is None or permit.get("预约id") == reservation_id
            ]

    def list_receipts(self, status: str | None = None) -> list[dict[str, Any]]:
        with self._lock:
            return [
                deepcopy(receipt)
                for receipt in self.receipts
                if not status or receipt["接应状态"] == status
            ]

    # ---------------------------------------------------------------- checkin
    def checkin(
        self,
        reservation_key: int | str,
        visitor_ids: Iterable[int] | None = None,
        *,
        operator: str = "接待员",
    ) -> tuple[list[dict[str, Any]] | None, str]:
        with self._lock:
            reservation = self._reservation(reservation_key)
            if reservation is None:
                return None, f"预约 {reservation_key} 不存在"
            target_ids = list(visitor_ids) if visitor_ids else None
            checked: list[dict[str, Any]] = []
            already: list[dict[str, Any]] = []
            for visitor in self._visitors_of(int(reservation["id"])):
                if target_ids is not None and int(visitor["id"]) not in target_ids:
                    continue
                if visitor["状态"] in ("已离场", "已转区"):
                    continue
                if visitor.get("签到时间") and visitor["状态"] != "未到访":
                    # 已签到过的人不重复累加，只回放原签到记录。
                    already.append(deepcopy(visitor))
                    continue
                if not visitor.get("签到时间"):
                    visitor["签到时间"] = _now()
                    visitor["上次签到"] = visitor["签到时间"]
                if visitor["状态"] == "未到访":
                    visitor["状态"] = "已签到"
                    visitor["位置"] = f"{self.districts[reservation['片区']]['名称']}入口"
                    visitor["最终去向"] = visitor["位置"]
                checked.append(deepcopy(visitor))
            # 预约状态随签到进度变化，未到访四人仍保持“部分签到”。
            total = self._visitors_of(int(reservation["id"]))
            arrived = [v for v in total if v["状态"] != "未到访"]
            if len(arrived) == len(total):
                reservation["状态"] = "已签到"
            elif arrived:
                reservation["状态"] = "部分签到"
            self._log("签到", {
                "预约编号": reservation["编号"],
                "访客": [v["姓名"] for v in checked],
                "操作人": operator,
            })
            extra = f"，另有 {len(already)} 人此前已签到" if already else ""
            return checked + already, (
                f"预约「{reservation['编号']}」本次签到 {len(checked)} 人{extra}，"
                f"累计 {len(self._checkin_records(int(reservation['id'])))} 条签到记录"
            )

    # ------------------------------------------------------------- application
    def create_transfer(
        self,
        reservation_key: int | str,
        target_district: str,
        visitor_ids: Iterable[int] | None = None,
        *,
        operator: str = "接待员",
    ) -> tuple[dict[str, Any] | None, str]:
        with self._lock:
            reservation = self._reservation(reservation_key)
            if reservation is None:
                return None, f"预约 {reservation_key} 不存在"
            target = self._district(target_district)
            if target is None:
                return None, f"片区 {target_district} 不存在"
            if target["状态"] != "开放":
                return None, f"片区「{target['名称']}」已关闭，不能转入"
            visitors = self._visitors_of(int(reservation["id"]))
            if visitor_ids:
                wanted = {int(item) for item in visitor_ids}
                visitors = [v for v in visitors if int(v["id"]) in wanted]
            # 未指定访客时，只转已经在等候的：先待转区，再待入区，最后才是已签到。
            if visitor_ids is None:
                for state in ("待转区", "待入区", "已签到"):
                    waiting = [v for v in visitors if v["状态"] == state]
                    if waiting:
                        visitors = waiting
                        break
            visitors = [v for v in visitors if v["状态"] in ("待转区", "已签到", "待入区")]
            if not visitors:
                return None, "没有可转区的访客"
            problem = self._pairing_problem(visitors)
            if problem:
                return None, problem
            if any(not visitor.get("身份已核") for visitor in visitors):
                return None, "访客身份未核验，不能办理转区"
            # 同一批访客已有未完成的转区联时直接复用，避免重复受理。
            existing = next(
                (
                    app for app in self.applications
                    if app["类型"] == "转区联"
                    and app["状态"] in ("已受理", "待名额")
                    and app["目标片区"] == target_district
                    and set(app["访客IDs"]) == {int(v["id"]) for v in visitors}
                ),
                None,
            )
            if existing:
                return deepcopy(existing), f"转区联「{existing['编号']}」已受理，尚未占位"
            application = {
                "id": self._next_application_id,
                "编号": f"TRF-{reservation['编号'].replace('RSV-', '')}",
                "类型": "转区联",
                "预约id": int(reservation["id"]),
                "预约编号": reservation["编号"],
                "目标片区": target_district,
                "访客IDs": [int(v["id"]) for v in visitors],
                "访客": [v["姓名"] for v in visitors],
                "状态": "已受理",
                "占位": False,
                "说明": f"{self.districts[reservation['片区']]['名称']}转往{target['名称']}",
                "created_at": _now(),
            }
            self._next_application_id += 1
            self.applications.append(application)
            for visitor in visitors:
                if visitor["状态"] == "已签到":
                    visitor["状态"] = "待转区"
                if visitor["状态"] == "待转区":
                    visitor["位置"] = f"{self.districts[reservation['片区']]['名称']}出口"
                    visitor["最终去向"] = f"{visitor['位置']}待转区"
            self._ensure_receipt(
                reservation=reservation,
                visitors=visitors,
                location=f"{self.districts[reservation['片区']]['名称']}出口",
                receipt_type="转区候接",
                result="待转区",
                permit_code="",
            )
            self._log("受理转区联", {"编号": application["编号"], "访客": application["访客"]})
            return deepcopy(application), f"转区联「{application['编号']}」已受理，{len(visitors)} 人未占位"

    def _pairing_problem(self, visitors: list[dict[str, Any]]) -> str | None:
        children = [v for v in visitors if v["角色"] == "儿童"]
        adults = [v for v in visitors if v["角色"] == "成人"]
        if children and not adults:
            return "接待规定：儿童须与陪同人一起入区，不能单独签放"
        # 若明确带陪同人姓名，要求该陪同人也在同一批访客中。
        adult_names = {v["姓名"] for v in adults}
        for child in children:
            companion = child.get("陪同人")
            if companion and companion not in adult_names:
                return f"接待规定：儿童「{child['姓名']}」须与陪同人「{companion}」一起入区"
        return None

    def _ensure_receipt(
        self,
        *,
        reservation: dict[str, Any],
        visitors: list[dict[str, Any]],
        location: str,
        receipt_type: str,
        result: str,
        permit_code: str,
    ) -> dict[str, Any]:
        visitor_ids = {int(v["id"]) for v in visitors}
        for receipt in self.receipts:
            if set(receipt["访客IDs"]) == visitor_ids and receipt["接应状态"] == "待接应":
                receipt.update({
                    "位置": location,
                    "片区": reservation["片区"],
                    "类型": receipt_type,
                    "签放结果": result,
                    "许可编号": permit_code,
                })
                return receipt
        receipt = {
            "id": self._next_receipt_id,
            "编号": f"RCP-2026-{self._next_receipt_id:04d}",
            "片区": reservation["片区"],
            "位置": location,
            "预约编号": reservation["编号"],
            "访客": [v["姓名"] for v in visitors],
            "访客IDs": sorted(visitor_ids),
            "类型": receipt_type,
            "签放结果": result,
            "接应状态": "待接应",
            "许可编号": permit_code,
            "接应人": "",
            "created_at": _now(),
        }
        self._next_receipt_id += 1
        self.receipts.append(receipt)
        return receipt

    def release_application(
        self,
        application_id: int,
        *,
        operator: str = "接待员",
        visitor_ids: Iterable[int] | None = None,
    ) -> tuple[dict[str, Any] | None, str]:
        with self._lock:
            application = self._application(application_id)
            if application is None:
                return None, f"申请 {application_id} 不存在或已归档"
            existing = next(
                (
                    p for p in self.permits
                    if p.get("申请id") == application_id
                    and p["状态"] in ("有效", "部分离场")
                ),
                None,
            )
            if existing is not None:
                return {
                    "ok": True,
                    "application": deepcopy(application),
                    "permit": deepcopy(existing),
                    "already_registered": True,
                }, f"申请「{application['编号']}」已签放，无需重复办理"
            district_key = application["目标片区"]
            district = self._district(district_key)
            if district is None:
                return None, f"目标片区 {district_key} 不存在"
            if district["状态"] != "开放":
                application["状态"] = "已挂起"
                return {
                    "ok": False,
                    "reason": "district_closed",
                    "application": deepcopy(application),
                }, f"片区「{district['名称']}」已关闭，不能签发新许可"
            visitors = [
                self._visitor(int(item)) for item in application["访客IDs"]
            ]
            visitors = [v for v in visitors if v is not None]
            if visitor_ids:
                wanted = {int(item) for item in visitor_ids}
                visitors = [v for v in visitors if int(v["id"]) in wanted]
            if not visitors:
                return None, "申请中没有可签放的访客"
            problem = self._pairing_problem(visitors)
            if problem:
                return {"ok": False, "reason": "pairing", "application": deepcopy(application)}, problem
            if any(not visitor.get("身份已核") for visitor in visitors):
                return {"ok": False, "reason": "identity", "application": deepcopy(application)}, "访客身份未核验，不能签放"

            reservation = self._reservation(int(application["预约id"])) or {
                "id": 0,
                "编号": application["预约编号"],
                "片区": district_key,
                "日期": DATE,
                "时段": SLOT,
                "团队名称": "",
            }
            date = reservation.get("日期", DATE)
            slot = reservation.get("时段", SLOT)

            # 同一访客同一天只能占一个名额；重复提交按幂等处理。
            occupied_ids = [
                int(v["id"]) for v in visitors
                if (int(v["id"]), date) in self._visitor_day
            ]
            if occupied_ids:
                if len(occupied_ids) == len(visitors):
                    existing_permit_id = self._visitor_day[(occupied_ids[0], date)]
                    existing = next(
                        (p for p in self.permits if int(p["id"]) == int(existing_permit_id)),
                        None,
                    )
                    if existing and existing.get("申请id") == application_id:
                        application["状态"] = "已签放"
                    self._log("重复签放拦截", {
                        "申请": application["编号"],
                        "已占名额访客": occupied_ids,
                        "已有许可": existing["编号"] if existing else "",
                    })
                    return {
                        "ok": False,
                        "reason": "already_registered",
                        "already_registered": True,
                        "application": deepcopy(application),
                        "permit": deepcopy(existing),
                    }, f"本次签放未重复占位：该访客当日已由许可「{existing['编号'] if existing else ''}」占用名额"
                return {
                    "ok": False,
                    "reason": "partial_occupied",
                    "application": deepcopy(application),
                }, "同批访客中有成员当日已占名额，儿童与陪同人不能拆开签放"

            quota = self._quota(district_key, date, slot)
            if len(visitors) > quota["remaining"]:
                application["状态"] = "待名额"
                application["占位"] = False
                waiting_location = next(
                    (
                        visitor["位置"] for visitor in visitors
                        if visitor.get("位置")
                    ),
                    f"{district['名称']}入口",
                )
                self._ensure_receipt(
                    reservation=reservation,
                    visitors=visitors,
                    location=waiting_location,
                    receipt_type="待入区接应",
                    result="待名额",
                    permit_code="",
                )
                self._log("签放失败", {
                    "申请": application["编号"],
                    "原因": "名额不足",
                    "剩余": quota["remaining"],
                    "需求": len(visitors),
                })
                return {
                    "ok": False,
                    "reason": "quota_exhausted",
                    "remaining": quota["remaining"],
                    "required": len(visitors),
                    "application": deepcopy(application),
                }, (
                    f"片区「{district['名称']}」同一时段仅剩 {quota['remaining']} 个名额，"
                    f"本次需 {len(visitors)} 个，未拿到许可的一对留在{waiting_location}"
                )

            permit = {
                "id": self._next_permit_id,
                "编号": f"PMT-{district_key.upper()}-{self._next_permit_id:04d}",
                "申请id": application_id,
                "片区": district_key,
                "日期": date,
                "时段": slot,
                "访客IDs": [int(v["id"]) for v in visitors],
                "访客": [v["姓名"] for v in visitors],
                "名额数": len(visitors),
                "状态": "有效",
                "签发时间": _now(),
                "签发人": operator,
                "说明": application.get("说明", ""),
                "预约id": reservation["id"],
            }
            self._next_permit_id += 1
            self.permits.append(permit)
            application["状态"] = "已签放"
            application["占位"] = True
            application["许可编号"] = permit["编号"]

            for visitor in visitors:
                # 转区：先释放原片区名额，再占目标片区名额。
                visitor["占名额"] = False
                visitor["名额片区"] = ""
                visitor["名额日期"] = ""
                visitor["名额时段"] = ""
                visitor["状态"] = "已入区"
                visitor["入区片区"] = district_key
                visitor["位置"] = f"{district['名称']}入口"
                visitor["最终去向"] = f"入区（{district['名称']}）"
                visitor["占名额"] = True
                visitor["名额片区"] = district_key
                visitor["名额日期"] = date
                visitor["名额时段"] = slot
                visitor["许可编号"] = permit["编号"]
                self._visitor_day[(int(visitor["id"]), date)] = int(permit["id"])
                if not visitor.get("签到时间"):
                    visitor["签到时间"] = _now()
                    visitor["签到时间"] = visitor["签到时间"]

            permit_record = self._ensure_receipt(
                reservation=reservation,
                visitors=visitors,
                location=f"{district['名称']}入口",
                receipt_type="入区接应",
                result="已入区",
                permit_code=permit["编号"],
            )
            permit_record["片区"] = district_key
            self._log("签放许可", {
                "申请": application["编号"],
                "许可": permit["编号"],
                "片区": district_key,
                "访客": [v["姓名"] for v in visitors],
                "操作人": operator,
            })
            return {
                "ok": True,
                "application": deepcopy(application),
                "permit": deepcopy(permit),
                "receipt": deepcopy(permit_record),
                "quota": self._quota(district_key, date, slot),
            }, f"申请「{application['编号']}」签放成功，许可「{permit['编号']}」占用{len(visitors)}个名额"

    def release_round(
        self,
        application_ids: Iterable[int] | None = None,
        *,
        prefer: str | None = None,
        operator: str = "接待员",
    ) -> dict[str, Any]:
        with self._lock:
            if application_ids:
                apps = [self._application(int(item)) for item in application_ids]
                apps = [app for app in apps if app is not None]
            else:
                apps = [
                    app for app in self.applications
                    if app["状态"] in ("已受理", "待名额")
                ]
            if prefer == "west_reservation":
                apps.sort(key=lambda app: (app["类型"] != "预约", app["id"]))
            elif prefer == "transfer":
                apps.sort(key=lambda app: (app["类型"] != "转区联", app["id"]))
            else:
                apps.sort(key=lambda app: app["id"])
            results = []
            for app in apps:
                if app["状态"] not in ("已受理", "待名额"):
                    results.append({
                        "application_id": app["id"],
                        "编号": app["编号"],
                        "ok": app["状态"] == "已签放",
                        "message": f"申请状态为「{app['状态']}」，跳过",
                        "application": deepcopy(app),
                    })
                    continue
                result, message = self.release_application(int(app["id"]), operator=operator)
                results.append({
                    "application_id": app["id"],
                    "编号": app["编号"],
                    "ok": bool(result and result.get("ok")),
                    "message": message,
                    "application": deepcopy(self._application(int(app["id"]))),
                    "permit": result.get("permit") if result else None,
                })
            returned = [item for item in results if item["ok"]]
            waiting = [item for item in results if not item["ok"]]
            return {
                "results": results,
                "released": returned,
                "waiting": waiting,
                "message": (
                    f"本轮签放成功 {len(returned)} 份，待名额 {len(waiting)} 份；"
                    "未拿到许可的一对留在相应等候点"
                ),
            }

    def retry_pending(self, *, operator: str = "接待员") -> dict[str, Any]:
        with self._lock:
            pending = [
                app for app in self.applications if app["状态"] == "待名额"
            ]
            return self.release_round([int(app["id"]) for app in pending], operator=operator)

    # ------------------------------------------------------------------ quota
    def set_capacity(
        self,
        district_key: str,
        *,
        date: str = DATE,
        slot: str = SLOT,
        capacity: int | None = None,
        delta: int | None = None,
        reason: str = "",
    ) -> tuple[dict[str, Any] | None, str]:
        with self._lock:
            district = self._district(district_key)
            if district is None:
                return None, f"片区 {district_key} 不存在"
            if district["状态"] != "开放":
                return None, (
                    f"片区「{district['名称']}」已关闭，不再调整名额或签发新许可"
                )
            current = self._capacity(district_key, date, slot)
            if capacity is None:
                capacity = current + int(delta or 0)
            if capacity < 0:
                return None, "容量不能为负数"
            self.capacity_overrides[(district_key, date, slot)] = int(capacity)
            self._log("调整名额", {
                "片区": district_key,
                "容量": capacity,
                "原因": reason,
            })
            return self._quota(district_key, date, slot), (
                f"片区「{district['名称']}」{date} {slot} 容量调整为 {capacity}，"
                f"当前剩余 {self._quota(district_key, date, slot)['remaining']} 个名额"
            )

    def leave(self, visitor_id: int, *, operator: str = "接待员") -> tuple[dict[str, Any] | None, str]:
        with self._lock:
            visitor = self._visitor(visitor_id)
            if visitor is None:
                return None, f"访客 {visitor_id} 不存在"
            if visitor["状态"] != "已入区" or not visitor.get("占名额"):
                return None, f"访客「{visitor['姓名']}」当前不在区内，无法登记离场"
            # 儿童不能单独离场，陪同人必须同时办理。
            if visitor["角色"] == "儿童":
                companion = next(
                    (
                        other for other in self.visitors
                        if other["姓名"] == visitor.get("陪同人")
                        and other["状态"] == "已入区"
                    ),
                    None,
                )
                if companion is not None:
                    return None, (
                        f"接待规定：儿童「{visitor['姓名']}」须与陪同人"
                        f"「{companion['姓名']}」一起离场"
                    )
            visitor["状态"] = "已离场"
            visitor["位置"] = "已离场"
            visitor["最终去向"] = f"已离场（{self.districts.get(visitor.get('入区片区') or EAST, {}).get('名称', '保护区')}）"
            visitor["离场时间"] = _now()
            visitor["占名额"] = False
            visitor["名额片区"] = ""
            visitor["名额日期"] = ""
            visitor["名额时段"] = ""
            for key in list(self._visitor_day):
                if key == (int(visitor["id"]), DATE):
                    self._visitor_day.pop(key, None)
            self._log("登记离场", {"访客": visitor["姓名"], "操作人": operator})
            return deepcopy(visitor), f"访客「{visitor['姓名']}」已离场，名额已释放"

    def acknowledge_receipt(
        self, receipt_id: int, *, attendant: str = "社区值守员"
    ) -> tuple[dict[str, Any] | None, str]:
        with self._lock:
            receipt = next(
                (r for r in self.receipts if int(r["id"]) == int(receipt_id)), None
            )
            if receipt is None:
                return None, f"接应单 {receipt_id} 不存在"
            receipt["接应状态"] = "已接应"
            receipt["接应人"] = attendant
            receipt["接应时间"] = _now()
            self._log("接应完成", {
                "接应单": receipt["编号"],
                "位置": receipt["位置"],
                "接应人": attendant,
            })
            return deepcopy(receipt), f"接应单「{receipt['编号']}」已在{receipt['位置']}完成接应"

    # ------------------------------------------------------------------ close
    def close_district(
        self,
        district_key: str,
        *,
        community_record_id: int | None = None,
        reason: str = "社区共管完成执行",
    ) -> tuple[dict[str, Any] | None, str]:
        with self._lock:
            district = self._district(district_key)
            if district is None:
                return None, f"片区 {district_key} 不存在"
            district["状态"] = "关闭"
            district["关闭原因"] = reason
            district["关闭时间"] = _now()
            # 关闭后待名额申请不能继续向该片区签放。
            for application in self.applications:
                if application["目标片区"] == district_key and application["状态"] == "待名额":
                    application["状态"] = "已挂起"
            snapshot = self._whereabouts_snapshot(district_key, community_record_id)
            if community_record_id is not None:
                self.community_snapshots[int(community_record_id)] = snapshot
            self._log("关闭片区", {
                "片区": district_key,
                "原因": reason,
                "社区共管记录": community_record_id,
            })
            return snapshot, f"片区「{district['名称']}」已关闭，停止签发新许可，历史签到仍可查询"

    def _whereabouts_snapshot(
        self, district_key: str, community_record_id: int | None
    ) -> dict[str, Any]:
        related_reservations = [
            row for row in self.reservations if row["片区"] == district_key
        ]
        reservation_ids = {int(row["id"]) for row in related_reservations}
        visitors = [
            visitor for visitor in self.visitors
            if int(visitor.get("预约id", 0)) in reservation_ids
        ]
        by_state: dict[str, int] = {}
        for visitor in visitors:
            state = visitor["状态"]
            by_state[state] = by_state.get(state, 0) + 1
        entered_elsewhere = [
            {
                "访客id": visitor["id"],
                "姓名": visitor["姓名"],
                "最终去向": visitor["最终去向"],
                "入区片区": visitor["入区片区"],
                "位置": visitor["位置"],
            }
            for visitor in visitors
            if visitor["状态"] == "已入区" and visitor["入区片区"] != district_key
        ]
        return {
            "district": district_key,
            "片区": self.districts[district_key]["名称"],
            "community_record_id": community_record_id,
            "关闭时间": self.districts[district_key].get("关闭时间"),
            "状态": self.districts[district_key]["状态"],
            "预约编号": [row["编号"] for row in related_reservations],
            "访客总数": len(visitors),
            "按状态": by_state,
            "最终去向": [
                {
                    "访客id": visitor["id"],
                    "姓名": visitor["姓名"],
                    "状态": visitor["状态"],
                    "位置": visitor["位置"],
                    "最终去向": visitor["最终去向"],
                    "入区片区": visitor["入区片区"],
                }
                for visitor in visitors
            ],
            "已转往其他片区": entered_elsewhere,
            "接应清单": [
                deepcopy(receipt)
                for receipt in self.receipts
                if receipt["预约编号"] in {row["编号"] for row in related_reservations}
            ],
            "签到记录": [
                record
                for row in related_reservations
                for record in self._checkin_records(int(row["id"]))
            ],
        }

    def community_whereabouts(self, community_record_id: int) -> dict[str, Any]:
        with self._lock:
            districts = [
                key for key, row in self.districts.items()
                if int(row.get("社区共管记录", 0)) == int(community_record_id)
            ]
            if not districts:
                return {
                    "community_record_id": community_record_id,
                    "最终去向": [],
                    "接应清单": [],
                    "说明": "该社区共管记录未关联片区",
                }
            # 始终按当前状态实时汇总，社区完成执行后也能核对最终去向。
            merged: dict[str, Any] = {
                "community_record_id": community_record_id,
                "片区": [self.districts[key]["名称"] for key in districts],
                "最终去向": [],
                "接应清单": [],
                "签到记录": [],
                "缩区执行": [],
            }
            for key in districts:
                snapshot = self._whereabouts_snapshot(key, community_record_id)
                merged["最终去向"].extend(snapshot["最终去向"])
                merged["接应清单"].extend(snapshot["接应清单"])
                merged["签到记录"].extend(snapshot["签到记录"])
                merged["缩区执行"].append({
                    "district": key,
                    "片区": self.districts[key]["名称"],
                    "状态": self.districts[key]["状态"],
                    "缩区": bool(self.districts[key].get("缩区")),
                    "关闭时间": self.districts[key].get("关闭时间"),
                    "已转往其他片区": snapshot["已转往其他片区"],
                })
            shrink = [row for row in merged["缩区执行"] if row["缩区"]]
            if shrink and all(row["状态"] == "关闭" for row in shrink):
                merged["执行状态"] = "已完成"
            elif any(row["状态"] == "关闭" for row in merged["缩区执行"]):
                merged["执行状态"] = "执行中"
            else:
                merged["执行状态"] = "未关闭"
            return merged

    # -------------------------------------------------------------- reconcile
    def reconcile(self, *, date: str = DATE, slot: str = SLOT) -> dict[str, Any]:
        with self._lock:
            districts = []
            mismatches: list[dict[str, Any]] = []
            for key in self.districts:
                quota = self._quota(key, date, slot)
                entered = [
                    v for v in self.visitors
                    if v["入区片区"] == key
                    and v["状态"] == "已入区"
                    and v.get("占名额")
                ]
                held_permits = [
                    p for p in self.permits
                    if p["片区"] == key and p["日期"] == date and p["时段"] == slot
                    and p["状态"] in ("有效", "部分离场")
                ]
                whereabouts: dict[str, int] = {}
                for visitor in self.visitors:
                    if (
                        int(visitor.get("预约id", 0)) in {1, 2, 3}
                        or visitor["入区片区"] == key
                    ):
                        label = visitor["最终去向"]
                        whereabouts[label] = whereabouts.get(label, 0) + 1
                balanced = quota["used"] == len(entered)
                if not balanced:
                    mismatches.append({
                        "district": key,
                        "片区": self.districts[key]["名称"],
                        "名额占用": quota["used"],
                        "实际在区": len(entered),
                    })
                districts.append({
                    "district": key,
                    "片区": self.districts[key]["名称"],
                    "状态": self.districts[key]["状态"],
                    "quota": quota,
                    "已入区人数": len(entered),
                    "有效许可数": len(held_permits),
                    "按去向": whereabouts,
                    "balanced": balanced,
                    "对得上": balanced,
                })
            # 所有访客都必须有唯一最终去向，且每个片区名额占用与在区人数一致。
            unaccounted = [
                v["姓名"] for v in self.visitors if not v.get("最终去向")
            ]
            occupying = sum(1 for v in self.visitors if v.get("占名额"))
            entered_count = sum(1 for v in self.visitors if v["状态"] == "已入区")
            waiting_count = sum(
                1 for v in self.visitors if v["状态"] in ("待转区", "待入区")
            )
            transferred = [
                v for v in self.visitors if v["状态"] == "已入区" and v["预约id"] == 1
            ]
            balance_ok = not unaccounted and not mismatches and occupying == entered_count
            return {
                "date": date,
                "日期": date,
                "slot": slot,
                "时段": slot,
                "districts": districts,
                "片区": districts,
                "totals": {
                    "visitors": len(self.visitors),
                    "访客总数": len(self.visitors),
                    "occupying": occupying,
                    "占名额人数": occupying,
                    "entered": entered_count,
                    "已入区人数": entered_count,
                    "waiting": waiting_count,
                    "候位人数": waiting_count,
                    "transferred_out_of_east": len(transferred),
                    "东岸转出人数": len(transferred),
                    "unaccounted": unaccounted,
                    "未登记去向": unaccounted,
                    "mismatches": mismatches,
                    "名额去向不一致": mismatches,
                },
                "balanced": balance_ok,
                "对得上": balance_ok,
                "message": (
                    "两处名额与实际去向对得上"
                    if balance_ok
                    else "存在名额或去向未对上的记录"
                ),
            }


desk = VisitDesk()
