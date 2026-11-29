"""统一资源接口：查询、导出、登记和动作按模块 key 分派到领域服务。

除通用资源路由外，放归交接还需要能从救护档案取卡、回读回执，设备侧按回执
登记佩戴或安排/确认回收，因此额外提供几条专用入口；业务判断仍在服务层。
"""
from __future__ import annotations

import csv
import io
from typing import Any

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import StreamingResponse

from app.schemas import ActionPayload, ActionResult, EntryPayload, PageResult
from app.services import release_handover, service_for
from app.store import store

router = APIRouter(prefix="/api", tags=["业务资源"])


def require_service(module: str):
    service = service_for(module)
    if service is None:
        raise HTTPException(status_code=404, detail=f"未知业务模块：{module}")
    return service


def require_rescue(entry_id: int) -> dict[str, Any]:
    entry = store.find(release_handover.RESCUE, entry_id)
    if entry is None:
        raise HTTPException(status_code=404, detail=f"救护档案 {entry_id} 不存在或已归档")
    return entry


@router.get("/{module}", response_model=PageResult[dict])
def list_entries(
    module: str,
    request: Request,
    keyword: str | None = Query(default=None),
    status: str | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=20, ge=1, le=200),
) -> PageResult[dict]:
    service = require_service(module)
    filters = {
        key: value.strip()
        for key, value in request.query_params.items()
        if key in service.LIST_FIELDS and value.strip()
    }
    items, total = service.list_entries(
        filters=filters, keyword=keyword, status=status, page=page, size=size)
    return PageResult(items=items, total=total, page=page, size=size)


@router.get("/{module}/export")
def export_entries(
    module: str,
    request: Request,
    keyword: str | None = Query(default=None),
    status: str | None = Query(default=None),
) -> StreamingResponse:
    service = require_service(module)
    filters = {
        key: value.strip()
        for key, value in request.query_params.items()
        if key in service.LIST_FIELDS and value.strip()
    }
    items, _ = service.list_entries(
        filters=filters, keyword=keyword, status=status, page=1, size=1_000_000)
    output = io.StringIO()
    output.write("﻿")
    writer = csv.writer(output, lineterminator="\n")
    writer.writerow(["id", *service.LIST_FIELDS, "status"])
    for item in items:
        values = [item.get("id"), *(item.get(field, "") for field in service.LIST_FIELDS),
                  item.get("status", "")]
        writer.writerow([
            "'" + str(value) if str(value or "").startswith(("=", "+", "-", "@")) else value
            for value in values
        ])
    return StreamingResponse(
        iter([output.getvalue()]), media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="{module}.csv"'},
    )


@router.get("/{module}/{entry_id}", response_model=dict)
def get_entry(module: str, entry_id: int) -> dict[str, Any]:
    service = require_service(module)
    entry = service.get_entry(entry_id)
    if entry is None:
        raise HTTPException(status_code=404, detail=service.not_found(entry_id))
    return entry


@router.post("/{module}", response_model=ActionResult)
def create_entry(module: str, payload: EntryPayload) -> ActionResult:
    service = require_service(module)
    entry, missing = service.create_entry(payload.values)
    if missing:
        return ActionResult(ok=False, message=f"缺少必填字段：{'、'.join(missing)}")
    return ActionResult(ok=True, message=f"{service.ENTITY}已登记", entry=entry)


@router.post("/{module}/{entry_id}/actions", response_model=ActionResult)
def run_action(module: str, entry_id: int, payload: ActionPayload) -> ActionResult:
    service = require_service(module)
    if module == release_handover.RESCUE:
        entry, message, receipt = service.run_action_handover(
            entry_id, payload.action.strip(), payload.values)
        return ActionResult(ok=entry is not None, message=message, entry=entry, receipt=receipt)
    entry, message = service.run_action(entry_id, payload.action.strip())
    return ActionResult(ok=entry is not None, message=message, entry=entry)


# ---- 放归交接：从救护档案取卡、回执与回读 ----

@router.get("/rescue_record/{entry_id}/handover")
def read_handover_card(entry_id: int) -> dict[str, Any]:
    """从救护档案查看放归交接卡；历史档案同样返回原救护日期和救护措施。"""
    require_rescue(entry_id)
    card = release_handover.read_card(entry_id)
    return card or {}


@router.get("/rescue_record/{entry_id}/handover/receipt")
def read_handover_receipt(entry_id: int) -> dict[str, Any]:
    """救护员回读回执：能否带原设备出发、回收何时办完。"""
    rescue = require_rescue(entry_id)
    return release_handover.receipt(rescue)


@router.post("/rescue_record/{entry_id}/handover", response_model=ActionResult)
def submit_handover(entry_id: int, payload: EntryPayload) -> ActionResult:
    """在救护档案上提交放归交接（项圈编号必填）。"""
    require_rescue(entry_id)
    entry, message, receipt = release_handover.submit(entry_id, payload.values)
    return ActionResult(ok=entry is not None, message=message, entry=entry, receipt=receipt)


@router.get("/tracking_device/{entry_id}/receipt")
def read_device_receipt(entry_id: int) -> dict[str, Any]:
    """设备管理员回读回收回执，可按救护档案编号核对。"""
    row = store.find(release_handover.DEVICE, entry_id)
    if row is None:
        raise HTTPException(status_code=404, detail=f"设备档案 {entry_id} 不存在或已归档")
    return release_handover.device_receipt(row) or {}


@router.get("/tracking_device/by-rescue/{rescue_no}")
def read_device_by_rescue(rescue_no: str) -> dict[str, Any]:
    """按救护档案编号回查该次放归交接涉及的设备与回收回执。"""
    rescue = next(
        (row for row in store.rows(release_handover.RESCUE)
         if release_handover.rescue_no(row) == rescue_no),
        None,
    )
    if rescue is None:
        raise HTTPException(status_code=404, detail=f"救护档案编号 {rescue_no} 不存在")
    card = release_handover.read_card(rescue["id"]) or {}
    device_no = card.get("device", "")
    devices = [
        release_handover.decorate_device(row)
        for row in store.rows(release_handover.DEVICE)
        if str(row.get("设备编号") or "").strip() == device_no
    ]
    return {
        "rescueNo": release_handover.rescue_no(rescue),
        "card": card,
        "receipt": release_handover.receipt(rescue),
        "devices": devices,
        "deviceReceipts": [
            release_handover.device_receipt(row) for row in devices
        ],
    }
