"""测线依据：同一车道同一测线同一轮评级只允许一笔有效依据，由车辙读数确认生成。"""
from __future__ import annotations

from app.services.base import BaseModuleService


class RutBasisService(BaseModuleService):
    MODULE = "rutbasis"
    ENTITY = "测线依据"
    LIST_FIELDS = ["依据编号", "车道", "测线", "评级轮次", "采用读数", "采用深度",
                   "读数来源", "验收值", "超限判定", "采用理由", "确认人"]
    REQUIRED_FIELDS = ["依据编号", "车道", "测线", "评级轮次", "采用读数"]
    STATUS_ORDER = ["有效", "已失效"]
    ACTION_RULES: dict[str, str] = {}
    NEGATIVE_ACTIONS: list[str] = []

    def _create_entry(self, values):
        return None, ["测线依据只能由车辙读数的「确认测线依据」动作生成"]
