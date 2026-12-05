"""评级待审清单：车辙复测的采用结论同步至此，评级员按有效测线凭据确认扣分。"""
from __future__ import annotations

from app.services.base import BaseModuleService


class GradePendingService(BaseModuleService):
    MODULE = "gradepending"
    ENTITY = "评级凭据"
    LIST_FIELDS = ["凭据编号", "车道", "测线", "评级轮次", "采用读数", "采用深度",
                   "验收值", "超限判定", "拟定扣分"]
    REQUIRED_FIELDS = ["凭据编号", "车道", "测线", "评级轮次"]
    STATUS_ORDER = ["待审", "已失效", "已确认"]
    ACTION_RULES: dict[str, str] = {}
    NEGATIVE_ACTIONS: list[str] = []

    def _create_entry(self, values):
        return None, ["评级凭据只能由测线依据确认后同步生成"]
