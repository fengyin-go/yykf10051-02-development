"""车辙测量领域服务：复测评定口径。

口径要点：
- 读数按「待校验 → 已校验 → 校验已撤回 / 已作废」流转，仅已校验读数具备有效测量资格；
- 同一车道同一测线同一轮评级，并发确认只允许一笔测线依据；
- 测线依据确认后，采用结论同步到路况评级待审清单；
- 拟签后补交的读数不改写已签回执，另存补交回执，结论不一致时另开复核；
- 读数被认定作废后，历史签字记录保留原值可回查，新一轮评级只按仍合格的读数办理。
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from app.services.base import BaseModuleService
from app.store import store

# 车辙动作联动落库涉及的模块：一次写事务覆盖，保证并发与联动一致。
RUT_TX_MODULES = ("rut", "rutbasis", "gradepending", "rutreview", "grade")


def _num(value: Any) -> float | None:
    try:
        return float(str(value).strip())
    except (TypeError, ValueError):
        return None


def _fmt(value: Any) -> str:
    num = float(value)
    return str(int(num)) if num == int(num) else str(num)


def _clean(value: Any) -> float | int:
    num = float(value)
    return int(num) if num == int(num) else num


def _next_id(rows: list[dict[str, Any]]) -> int:
    return max((int(row.get("id", 0)) for row in rows), default=0) + 1


class RutService(BaseModuleService):
    MODULE = "rut"
    ENTITY = "车辙读数"
    LIST_FIELDS = ["车辙编号", "车道", "测线", "车辙深度", "读数来源", "验收值",
                   "测量日期", "负责人", "附注"]
    REQUIRED_FIELDS = ["车辙编号", "车道", "测线", "车辙深度", "读数来源", "验收值"]
    STATUS_ORDER = ["待校验", "已校验", "校验已撤回", "已作废"]
    ACTION_RULES = {"校验合格": "已校验", "撤回校验": "校验已撤回", "认定作废": "已作废"}
    NEGATIVE_ACTIONS = ["撤回校验", "认定作废"]
    BASIS_ACTION = "确认测线依据"

    # ---- 登记 ----

    def _create_entry(self, values: dict[str, Any]):
        missing = [
            field for field in self.REQUIRED_FIELDS
            if not str(values.get(field) or "").strip()
        ]
        if missing:
            return None, missing
        depth = _num(values.get("车辙深度"))
        limit = _num(values.get("验收值"))
        if depth is None or depth < 0:
            return None, ["车辙深度须为不小于0的数字"]
        if limit is None or limit < 0:
            return None, ["验收值须为不小于0的数字"]
        return super()._create_entry(dict(values, 车辙深度=depth, 验收值=limit))

    # ---- 动作 ----

    def run_action(self, entry_id: int, action: str, params: dict[str, Any] | None = None):
        with store.edit_many(*RUT_TX_MODULES):
            return self._run_rut_action(entry_id, action, params or {})

    def _run_rut_action(self, entry_id: int, action: str, params: dict[str, Any]):
        entry = store.find(self.MODULE, entry_id)
        if entry is None:
            return None, f"{self.ENTITY} {entry_id} 不存在或已归档"
        if action == self.BASIS_ACTION:
            return self._confirm_basis(entry, params)
        if action == "校验合格":
            return self._validate(entry)
        if action == "撤回校验":
            return self._withdraw(entry)
        if action == "认定作废":
            return self._void(entry, params)
        return None, f"动作「{action}」不属于{self.MODULE}可执行范围"

    def _validate(self, entry: dict[str, Any]):
        if entry["status"] != "待校验":
            return None, f"读数{entry['车辙编号']}当前为「{entry['status']}」，不能重复校验"
        entry["status"] = "已校验"
        entry["pending"] = True
        entry["abnormal"] = False
        entry["校验时间"] = datetime.now().isoformat(timespec="seconds")
        receipts = self._late_submission_receipts(entry)
        message = "车辙读数已校验合格"
        if receipts:
            entry["补交回执"] = receipts
            message += "；该测线存在已拟签评级，已生成补交回执"
        return entry, message

    def _withdraw(self, entry: dict[str, Any]):
        if entry["status"] != "已校验":
            return None, f"读数{entry['车辙编号']}当前为「{entry['status']}」，仅已校验读数可撤回校验"
        adopted_by = self._signed_grade_using(entry["id"])
        if adopted_by is not None:
            return None, (
                f"读数{entry['车辙编号']}已被评级{adopted_by['评级编号']}签字采用，"
                "须走认定作废并保留历史，不能撤回校验"
            )
        entry["status"] = "校验已撤回"
        entry["pending"] = False
        entry["abnormal"] = True
        entry["撤回时间"] = datetime.now().isoformat(timespec="seconds")
        self._invalidate_basis_and_pending(entry, "读数校验已撤回")
        return entry, "车辙读数校验已撤回，关联测线依据与待审凭据同步失效"

    def _void(self, entry: dict[str, Any], params: dict[str, Any]):
        if entry["status"] != "已校验":
            return None, f"读数{entry['车辙编号']}当前为「{entry['status']}」，仅已校验读数可认定作废"
        reason = str(params.get("作废原因") or "复核认定作废").strip() or "复核认定作废"
        entry["status"] = "已作废"
        entry["pending"] = False
        entry["abnormal"] = True
        entry["作废原因"] = reason
        entry["作废时间"] = datetime.now().isoformat(timespec="seconds")
        self._invalidate_basis_and_pending(entry, f"读数已作废：{reason}")
        reopened = []
        for grade in store.rows("grade"):
            if grade.get("status") not in ("拟签", "已确认"):
                continue
            receipt = grade.get("回执") or {}
            if not any(line.get("读数id") == entry["id"]
                       for line in receipt.get("测线凭据", [])):
                continue
            # 历史签字记录保留原值，只加标注并另开复核
            grade["复核标记"] = (
                f"依据读数{entry['车辙编号']}已作废（{reason}），"
                "本记录仅供历史回查，原值不予改写"
            )
            grade["abnormal"] = True
            case = self._open_review(
                entry, grade, "依据作废",
                f"评级{grade['评级编号']}签字采用的读数{entry['车辙编号']}被认定作废：{reason}")
            reopened.append(f"{grade['评级编号']}→复核{case['复核编号']}")
        message = f"车辙读数已认定作废（{reason}），历史签字记录保留原值可回查"
        if reopened:
            message += "；已另开复核：" + "、".join(reopened)
        return entry, message

    def _confirm_basis(self, entry: dict[str, Any], params: dict[str, Any]):
        if entry["status"] != "已校验":
            return None, f"读数{entry['车辙编号']}未通过校验，不具备有效测量资格"
        for case in store.rows("rutreview"):
            if (case.get("关联读数id") == entry["id"] and case.get("status") == "待复核"):
                return None, (
                    f"读数{entry['车辙编号']}已另开复核{case['复核编号']}，"
                    "结案前不得作为测线依据"
                )
        lane, line = entry["车道"], entry["测线"]
        round_no = params.get("评级轮次")
        if round_no in (None, ""):
            round_no = 1 + max(
                (int(b.get("评级轮次", 0)) for b in store.rows("rutbasis")
                 if b.get("车道") == lane and b.get("测线") == line),
                default=0,
            )
        try:
            round_no = int(round_no)
        except (TypeError, ValueError):
            return None, "评级轮次须为整数"
        for basis in store.rows("rutbasis"):
            if (basis.get("车道") == lane and basis.get("测线") == line
                    and int(basis.get("评级轮次", 0)) == round_no
                    and basis.get("status") == "有效"):
                return None, (
                    f"{lane}{line}测线第{round_no}轮已有测线依据（读数{basis['采用读数']}），"
                    "并发确认仅允许一笔"
                )
        depth = float(entry["车辙深度"])
        limit = float(entry["验收值"])
        exceeded = depth > limit
        others = [
            row for row in store.rows("rut")
            if row.get("车道") == lane and row.get("测线") == line
            and row.get("status") == "已校验" and row["id"] != entry["id"]
        ]
        reason = str(params.get("采用理由") or "").strip() or (
            f"同线合格读数共{len(others) + 1}笔，本笔经确认作为第{round_no}轮测线依据，"
            "其余读数保留资格但不重复采用"
        )
        basis_rows = store.rows("rutbasis")
        basis = {
            "id": _next_id(basis_rows),
            "依据编号": f"BAS-{_next_id(basis_rows):04d}",
            "车道": lane,
            "测线": line,
            "评级轮次": round_no,
            "采用读数": entry["车辙编号"],
            "读数id": entry["id"],
            "采用深度": depth,
            "读数来源": entry["读数来源"],
            "验收值": limit,
            "超限判定": "超限" if exceeded else "未超限",
            "采用理由": reason,
            "确认人": str(params.get("确认人") or entry.get("负责人") or ""),
            "确认时间": datetime.now().isoformat(timespec="seconds"),
            "status": "有效",
            "pending": False,
            "abnormal": False,
        }
        basis_rows.append(basis)
        # 采用结论同步到路况评级待审清单
        pending_rows = store.rows("gradepending")
        pending_rows.append({
            "id": _next_id(pending_rows),
            "凭据编号": f"CRE-{_next_id(pending_rows):04d}",
            "车道": lane,
            "测线": line,
            "评级轮次": round_no,
            "依据id": basis["id"],
            "采用读数": entry["车辙编号"],
            "读数id": entry["id"],
            "采用深度": depth,
            "验收值": limit,
            "超限判定": basis["超限判定"],
            "拟定扣分": _clean(depth - limit) if exceeded else 0,
            "同步时间": basis["确认时间"],
            "status": "待审",
            "pending": True,
            "abnormal": False,
        })
        return entry, (
            f"{lane}{line}测线第{round_no}轮依据已确认为读数{entry['车辙编号']}"
            f"（{_fmt(depth)}mm，{basis['超限判定']}），采用结论已同步评级待审清单"
        )

    # ---- 联动辅助 ----

    def _invalidate_basis_and_pending(self, entry: dict[str, Any], reason: str):
        for basis in store.rows("rutbasis"):
            if basis.get("读数id") == entry["id"] and basis.get("status") == "有效":
                basis["status"] = "已失效"
                basis["失效原因"] = reason
                for pend in store.rows("gradepending"):
                    if pend.get("依据id") == basis["id"] and pend.get("status") == "待审":
                        pend["status"] = "已失效"
                        pend["失效原因"] = reason
                        pend["pending"] = False

    def _signed_grade_using(self, reading_id: int) -> dict[str, Any] | None:
        for grade in store.rows("grade"):
            if grade.get("status") not in ("拟签", "已确认"):
                continue
            receipt = grade.get("回执") or {}
            if any(line.get("读数id") == reading_id
                   for line in receipt.get("测线凭据", [])):
                return grade
        return None

    def _late_submission_receipts(self, entry: dict[str, Any]) -> list[dict[str, Any]]:
        """拟签后补交的读数：回执写清实际采用的读数，结论不一致时另开复核。"""
        receipts = []
        depth = float(entry["车辙深度"])
        for grade in store.rows("grade"):
            if grade.get("status") not in ("拟签", "已确认"):
                continue
            if grade.get("车道") != entry["车道"]:
                continue
            receipt = grade.get("回执") or {}
            adopted = next(
                (line for line in receipt.get("测线凭据", [])
                 if line.get("测线") == entry["测线"]),
                None,
            )
            if adopted is None:
                continue
            limit = float(adopted["验收值"])
            exceeded = depth > limit
            review_opened = exceeded != bool(adopted["超限"])
            case_no = None
            if review_opened:
                case = self._open_review(
                    entry, grade, "补交读数",
                    f"补交读数{entry['车辙编号']}（{_fmt(depth)}mm）与评级"
                    f"{grade['评级编号']}已签结论不一致")
                case_no = case["复核编号"]
            note = (
                f"第{grade['评级轮次']}轮评级{grade['评级编号']}已{grade['status']}，"
                f"实际采用读数{adopted['车辙编号']}（{_fmt(adopted['采用深度'])}mm，"
                f"{adopted['超限判定']}）；补交读数{entry['车辙编号']}（{_fmt(depth)}mm，"
                f"{'超限' if exceeded else '未超限'}）"
                + (f"与已签结论不一致，已另开复核{case_no}" if review_opened
                   else "与已签结论一致，未另开复核")
            )
            receipts.append({
                "关联评级": grade["评级编号"],
                "评级轮次": grade["评级轮次"],
                "实际采用读数": adopted["车辙编号"],
                "实际采用深度": adopted["采用深度"],
                "补交读数": entry["车辙编号"],
                "补交深度": depth,
                "是否另开复核": review_opened,
                "复核编号": case_no,
                "说明": note,
                "生成时间": datetime.now().isoformat(timespec="seconds"),
            })
        return receipts

    def _open_review(self, entry: dict[str, Any], grade: dict[str, Any],
                     trigger: str, reason: str) -> dict[str, Any]:
        rows = store.rows("rutreview")
        case = {
            "id": _next_id(rows),
            "复核编号": f"REV-{_next_id(rows):04d}",
            "车道": entry["车道"],
            "测线": entry["测线"],
            "触发方式": trigger,
            "关联读数": entry["车辙编号"],
            "关联读数id": entry["id"],
            "关联评级": grade["评级编号"] if grade else "",
            "复核说明": reason,
            "负责人": "",
            "附注": "",
            "开立时间": datetime.now().isoformat(timespec="seconds"),
            "status": "待复核",
            "pending": True,
            "abnormal": False,
        }
        rows.append(case)
        return case
