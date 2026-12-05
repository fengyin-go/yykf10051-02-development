"""路况评级领域服务：评级员按有效测线凭据一次请求完成评级确认。

口径要点：
- 评级确认只采用获确认的有效测量：每条测线须持有有效测线依据与待审凭据；
- 同一车道同一测线在同一次分级中最多贡献一次扣分，同一车道同一轮次只允许一次拟签；
- 拟签即保存回执：快照写清每条测线采用的读数、超限判定与扣分，事后可回查；
- 依据读数事后被作废不改写回执原值，仅加复核标记并另开复核（见车辙服务）。
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from app.services.base import BaseModuleService
from app.store import store


def _fmt(value: Any) -> str:
    num = float(value)
    return str(int(num)) if num == int(num) else str(num)


def _clean(value: Any) -> float | int:
    num = float(value)
    return int(num) if num == int(num) else num


def _parse_lines(raw: Any) -> list[str]:
    if isinstance(raw, (list, tuple)):
        return [str(item).strip() for item in raw if str(item).strip()]
    text = str(raw or "").replace("，", "、").replace(",", "、").replace(" ", "、")
    return [part for part in text.split("、") if part]


class GradeService(BaseModuleService):
    MODULE = "grade"
    ENTITY = "路况评级"
    LIST_FIELDS = ["评级编号", "车道", "评级轮次", "采用测线", "总扣分", "评定等级",
                   "评定日期", "负责人", "附注"]
    REQUIRED_FIELDS = ["评级编号", "车道", "评级轮次", "采用测线"]
    STATUS_ORDER = ["已确认", "拟签"]
    ACTION_RULES = {"评级归档": "已确认"}
    NEGATIVE_ACTIONS: list[str] = []

    def create_entry(self, values: dict[str, Any]):
        # 评级确认与待审凭据核销放在同一写事务：一次请求，要么全成要么全败。
        with store.edit_many("grade", "gradepending"):
            return self._create_entry(values)

    def _create_entry(self, values: dict[str, Any]):
        missing = [
            field for field in self.REQUIRED_FIELDS
            if not str(values.get(field) or "").strip()
        ]
        if missing:
            return None, missing
        lane = str(values["车道"]).strip()
        try:
            round_no = int(str(values["评级轮次"]).strip())
        except (TypeError, ValueError):
            return None, ["评级轮次须为整数"]
        lines = _parse_lines(values.get("采用测线"))
        if not lines:
            return None, ["采用测线"]
        if len(set(lines)) != len(lines):
            return None, ["同一车道同一测线在同一次分级中最多贡献一次扣分"]
        for grade in store.rows("grade"):
            if (grade.get("车道") == lane
                    and int(grade.get("评级轮次", 0) or 0) == round_no
                    and grade.get("status") in ("拟签", "已确认")):
                return None, [f"{lane}第{round_no}轮已存在{grade['status']}评级{grade['评级编号']}"]

        credentials = []
        total = 0.0
        for line in lines:
            basis = next(
                (row for row in store.rows("rutbasis")
                 if row.get("车道") == lane and row.get("测线") == line
                 and int(row.get("评级轮次", 0)) == round_no
                 and row.get("status") == "有效"),
                None,
            )
            if basis is None:
                return None, [f"测线{line}第{round_no}轮缺少有效测线依据，不能作为有效测量"]
            reading = store.find("rut", basis["读数id"])
            if reading is None or reading.get("status") != "已校验":
                return None, [f"测线{line}依据读数{basis['采用读数']}已不具备有效测量资格"]
            pend = next(
                (row for row in store.rows("gradepending")
                 if row.get("依据id") == basis["id"] and row.get("status") == "待审"),
                None,
            )
            if pend is None:
                return None, [f"测线{line}第{round_no}轮无待审凭据，不能重复确认"]
            depth = float(basis["采用深度"])
            limit = float(basis["验收值"])
            exceeded = depth > limit
            deduction = _clean(depth - limit) if exceeded else 0
            others = [
                row for row in store.rows("rut")
                if row.get("车道") == lane and row.get("测线") == line
                and row.get("status") == "已校验" and row["id"] != basis["读数id"]
            ]
            note = "；".join(
                f"{row['车辙编号']}（{_fmt(row['车辙深度'])}mm）保留资格未采用"
                for row in others
            ) or "无"
            credentials.append({
                "测线": line,
                "依据编号": basis["依据编号"],
                "读数id": basis["读数id"],
                "车辙编号": basis["采用读数"],
                "采用深度": depth,
                "读数来源": basis["读数来源"],
                "验收值": limit,
                "超限": exceeded,
                "超限判定": "超限" if exceeded else "未超限",
                "扣分": deduction,
                "采用理由": basis["采用理由"],
                "其余合格读数": note,
                "凭据id": pend["id"],
            })
            total += deduction

        grade_level = "A" if total <= 5 else "B" if total <= 12 else "C" if total <= 20 else "D"
        total = _clean(total)
        signed_at = datetime.now().isoformat(timespec="seconds")
        rows = store.rows("grade")
        entry = {"id": max((int(row.get("id", 0)) for row in rows), default=0) + 1}
        entry.update({field: values.get(field) for field in self.LIST_FIELDS})
        entry["评级轮次"] = round_no
        entry["采用测线"] = "、".join(lines)
        entry["总扣分"] = total
        entry["评定等级"] = grade_level
        entry["status"] = "拟签"
        entry["pending"] = True
        entry["abnormal"] = False
        entry["签字时间"] = signed_at
        entry["回执"] = {
            "评级编号": entry["评级编号"],
            "车道": lane,
            "评级轮次": round_no,
            "测线凭据": [
                {key: value for key, value in cred.items() if key != "凭据id"}
                for cred in credentials
            ],
            "总扣分": total,
            "评定等级": grade_level,
            "签字人": values.get("负责人") or "",
            "签字时间": signed_at,
        }
        rows.append(entry)
        for cred in credentials:
            pend = store.find("gradepending", cred["凭据id"])
            pend["status"] = "已确认"
            pend["pending"] = False
        return entry, []

    def receipt_of(self, entry_id: int) -> dict[str, Any] | None:
        """回查签字记录：返回拟签时保存的回执快照（含采用读数与扣分）。"""
        entry = self.get_entry(entry_id)
        if entry is None:
            return None
        return entry.get("回执")
