"""追踪设备领域服务：设备档案、佩戴记录与回收任务。

- 部署、放归交接的佩戴都记在设备档案的佩戴记录里，同一编号只保留一条“有效”。
- 回收设备不再直接跳到“已回收”：先安排回收，确认回收时若项圈仍有放归交接的
  生效佩戴，会明确拒绝并给出预计办结口径，避免虚报。
"""
from __future__ import annotations

from typing import Any

from app.services import release_handover
from app.services.base import BaseModuleService
from app.store import store

FIELD_ACTIONS = {"登记佩戴", "记录佩戴", "外勤佩戴"}
ARRANGE_ACTIONS = {"安排回收", "发起回收", "回收登记"}
COMPLETE_ACTIONS = {"确认回收", "回收设备", "回收完成"}
RELEASE_ACTIONS = {"解除佩戴", "结束佩戴"}


class TrackingDeviceService(BaseModuleService):
    MODULE = "tracking_device"
    ENTITY = "设备档案"
    OPERATION_TERM = "确认部署"
    ACTION_HOLD = None
    LIST_FIELDS = [
        "设备编号", "设备类型", "佩戴对象", "信号频率", "电池续航",
        "部署日期", "负责人", "佩戴状态", "生效佩戴数", "回收状态",
        "待办回收", "救护档案编号", "交接卡编号", "备注说明",
    ]
    REQUIRED_FIELDS = ["设备编号", "设备类型", "佩戴对象"]
    STATUS_ORDER = ["待部署", "已部署", "信号正常", "回收中", "已回收"]
    ACTION_RULES = {
        "确认部署": "已部署",
        "标记正常": "信号正常",
        "安排回收": "回收中",
        "确认回收": "已回收",
        "回收设备": "已回收",
        "登记佩戴": "已部署",
        "解除佩戴": "待部署",
    }
    NEGATIVE_ACTIONS = []

    def list_entries(self, *, filters=None, keyword=None, status=None, page=1, size=20):
        items, total = super().list_entries(
            filters=filters, keyword=keyword, status=status, page=1, size=1_000_000)
        items = [release_handover.decorate_device(row) for row in items]
        start = (page - 1) * size
        return items[start:start + size], total

    def get_entry(self, entry_id: int) -> dict[str, Any] | None:
        entry = store.find(self.MODULE, entry_id)
        return release_handover.decorate_device(entry) if entry else None

    def run_action(self, entry_id: int, action: str, values: dict[str, Any] | None = None):
        row = store.find(self.MODULE, entry_id)
        if row is None:
            return None, self.not_found(entry_id)
        if action in FIELD_ACTIONS:
            entry, message, _ = release_handover.register_wear(row)
        elif action in ARRANGE_ACTIONS:
            entry, message, _ = release_handover.arrange_recall(row)
        elif action in COMPLETE_ACTIONS:
            entry, message, _ = release_handover.complete_recall(row)
        elif action in RELEASE_ACTIONS:
            entry, message, _ = release_handover.release_wear(row)
        elif action in ("确认部署", "标记正常"):
            entry, message = self._deploy(entry_id, action)
        else:
            entry, message = super().run_action(entry_id, action)
        if entry is not None and isinstance(entry, dict) and "佩戴记录" not in entry:
            entry = release_handover.decorate_device(entry)
        return entry, message

    def _deploy(self, entry_id: int, action: str) -> tuple[dict[str, Any] | None, str]:
        with store.edit(self.MODULE):
            row = store.find(self.MODULE, entry_id)
            if row is None:
                return None, self.not_found(entry_id)
            if row.get("status") == "已回收":
                return None, "设备已回收，不能直接部署，请先办理重新登记"
            wear = next(
                (item for item in release_handover._wears(row) if item.get("state") == "有效"),
                None,
            )
            if wear is None:
                release_handover._wears(row).append({
                    "state": "有效",
                    "source": "部署",
                    "rescueId": None,
                    "rescueNo": "",
                    "individual": str(row.get("佩戴对象") or "").strip(),
                    "request": "",
                    "at": release_handover.now_text(),
                })
            row["status"] = "已部署" if action == "确认部署" else "信号正常"
            row["pending"] = False
            return row, f"{self.ENTITY}已{action}"

    def form_policy(self) -> dict[str, Any]:
        return {
            "required": list(self.REQUIRED_FIELDS),
            "readonly": list(self.REQUIRED_FIELDS),
            "lockedWhen": [{"field": "设备编号", "status": "已回收"}],
        }
