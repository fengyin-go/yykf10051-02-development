"""复核记录：补交读数结论不一致或依据读数作废时另开复核，结案前相关读数不得作为测线依据。"""
from __future__ import annotations

from app.services.base import BaseModuleService


class RutReviewService(BaseModuleService):
    MODULE = "rutreview"
    ENTITY = "复核"
    LIST_FIELDS = ["复核编号", "车道", "测线", "触发方式", "关联读数", "关联评级",
                   "复核说明", "负责人", "附注"]
    REQUIRED_FIELDS = ["复核编号", "车道", "测线"]
    STATUS_ORDER = ["待复核", "已结案"]
    ACTION_RULES = {"复核结案": "已结案"}
    NEGATIVE_ACTIONS: list[str] = []

    def _create_entry(self, values):
        return None, ["复核记录只能由校验补交或认定作废动作触发开立"]
