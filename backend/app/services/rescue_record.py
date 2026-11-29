"""救护记录领域服务：字段、状态和动作来自业务配置，数据处理骨架由基类复用。

确认放归时可以同时提交项圈交接；没有项圈的放归保持原有口径（直接放归），
放归交接卡与回执的生成交给放归交接领域服务。
"""
from __future__ import annotations

from typing import Any

from app.services import release_handover
from app.services.base import BaseModuleService
from app.store import store


class RescueRecordService(BaseModuleService):
    MODULE = "rescue_record"
    ENTITY = "救护档案"
    OPERATION_TERM = "开始救护"
    ACTION_HOLD = None
    LIST_FIELDS = [
        "救护档案编号", "救护对象", "发现地点", "伤病情況", "救护措施",
        "康复状态", "救护人", "救护日期", "放归交接状态", "放归交接卡编号", "备注说明",
    ]
    REQUIRED_FIELDS = ["救护对象", "发现地点", "伤病情況"]
    STATUS_ORDER = ["待救护", "救护中", "已康复", "已放归"]
    ACTION_RULES = {"开始救护": "救护中", "记录康复": "已康复", "确认放归": "已放归"}
    NEGATIVE_ACTIONS = []

    def list_entries(self, *, filters=None, keyword=None, status=None, page=1, size=20):
        items, total = super().list_entries(
            filters=filters, keyword=keyword, status=status, page=1, size=1_000_000)
        items = [release_handover.decorate_rescue(row) for row in items]
        start = (page - 1) * size
        return items[start:start + size], total

    def get_entry(self, entry_id: int) -> dict[str, Any] | None:
        entry = store.find(self.MODULE, entry_id)
        return release_handover.decorate_rescue(entry) if entry else None

    def edit_scope(self):
        return store.edit(self.MODULE, release_handover.DEVICE)

    def run_action(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        entry, message, _ = self.run_action_handover(entry_id, action, {})
        return entry, message

    def run_action_handover(
        self,
        entry_id: int,
        action: str,
        values: dict[str, Any] | None = None,
    ) -> tuple[dict[str, Any] | None, str, dict[str, Any]]:
        """带项圈交接动作的结果：返回 (entry, message, receipt)。"""
        if action == release_handover.RELEASE_ACTION:
            return release_handover.confirm_release(entry_id, values or {})
        entry, message = BaseModuleService.run_action(self, entry_id, action)
        rescue = store.find(self.MODULE, entry_id)
        return entry, message, release_handover.receipt(rescue) if rescue else {}

    def form_policy(self) -> dict[str, Any]:
        return {
            "required": ["救护对象", "发现地点", "伤病情況"],
            "readonly": [],
            "handoverFields": ["项圈编号", "交接人", "备注说明"],
            "handoverAction": release_handover.RELEASE_ACTION,
        }
