"""放归交接领域服务：为救护档案生成放归交接卡，并受理项圈交接确认。

业务口径：
- 一张交接卡只对应一次救护，卡上的项圈必须属于这次救护的个体。
- 同一编号项圈在所有设备档案中只允许一条“有效”佩戴；并发交接由写事务串行化，
  后到的请求只能拿到“已被占用”的回执，不会叠加第二条佩戴。
- 交接与实物回收冲突时，两边的请求都停在未完成状态：救护员回执说明能否带原设备
  出发，设备管理员回执说明这笔回收何时能办完，任何一边都不虚报完成。
- 没有项圈交接的历史放归档案不改动原救护日期和救护措施，仍可原样查询。
"""
from __future__ import annotations

from datetime import datetime
from typing import Any

from app.services.base import BaseModuleService
from app.store import store

RESCUE = "rescue_record"
DEVICE = "tracking_device"
SUBMIT_ACTIONS = {"放归交接", "提交放归交接", "确认交接", "项圈交接", "登记放归交接"}
RELEASE_ACTION = "确认放归"

# 档案上的附加字段，不覆盖原字段。
RESCUE_NO_FIELD = "救护档案编号"
CARD_FIELD = "放归交接卡"
RECEIPT_FIELD = "交接回执"
WEARS_FIELD = "佩戴记录"
RECALLS_FIELD = "回收任务"

RECALL_OPEN = ("待办理", "办理中")
DEVICE_IN_FIELD = ("已部署", "信号正常", "回收中")
PENDING = "待交接"
MISSED = "未交接"


def now_text() -> str:
    return datetime.now().isoformat(timespec="seconds")


def text(value: Any) -> str:
    return str(value or "").strip()


def rescue_no(rescue: dict[str, Any]) -> str:
    """救护档案编号：优先用登记时填写的编号，历史档案按 id 生成稳定编号。"""
    explicit = text(rescue.get(RESCUE_NO_FIELD))
    return explicit or f"R{int(rescue.get('id', 0)):02d}"


def rows_with_device_no(device_no: str) -> list[dict[str, Any]]:
    expected = text(device_no)
    return [
        row for row in store.rows(DEVICE)
        if text(row.get("设备编号")) == expected
    ]


def _wears(row: dict[str, Any]) -> list[dict[str, Any]]:
    wears = row.get(WEARS_FIELD)
    if not isinstance(wears, list):
        wears = []
        row[WEARS_FIELD] = wears
    return wears


def _recalls(row: dict[str, Any]) -> list[dict[str, Any]]:
    recalls = row.get(RECALLS_FIELD)
    if not isinstance(recalls, list):
        recalls = []
        row[RECALLS_FIELD] = recalls
    return recalls


def effective_wears(device_no: str) -> list[dict[str, Any]]:
    """同一编号的项圈跨档案行只认一条生效佩戴。"""
    result: list[dict[str, Any]] = []
    for row in rows_with_device_no(device_no):
        for wear in _wears(row):
            if wear.get("state") == "有效":
                result.append({**wear, "deviceRowId": row.get("id")})
    return result


def handover_wears(device_no: str) -> list[dict[str, Any]]:
    return [wear for wear in effective_wears(device_no) if wear.get("source") == "放归交接"]


def deployment_wears(device_no: str) -> list[dict[str, Any]]:
    return [wear for wear in effective_wears(device_no) if wear.get("source") == "部署"]


def active_recall(device_no: str) -> tuple[dict[str, Any], dict[str, Any]] | None:
    for row in rows_with_device_no(device_no):
        for task in _recalls(row):
            if task.get("status") in RECALL_OPEN:
                return row, task
    return None


def completed_recall(device_no: str) -> dict[str, Any] | None:
    for row in rows_with_device_no(device_no):
        for task in _recalls(row):
            if task.get("status") == "已完成":
                return task
    return None


def recall_by_id(device_no: str, recall_id: Any) -> dict[str, Any] | None:
    expected = text(recall_id)
    if not expected:
        return None
    for row in rows_with_device_no(device_no):
        for task in _recalls(row):
            if task.get("id") == expected:
                return task
    return None


def _end_wears(row: dict[str, Any], *, source: str | None, reason: str) -> None:
    for wear in _wears(row):
        if wear.get("state") != "有效":
            continue
        if source and wear.get("source") != source:
            continue
        wear["state"] = "已结束"
        wear["endedAt"] = now_text()
        wear["endedReason"] = reason


def _end_all_wears(device_no: str, *, source: str, reason: str) -> None:
    for row in rows_with_device_no(device_no):
        _end_wears(row, source=source, reason=reason)


def _recall_host(device_no: str) -> dict[str, Any]:
    rows = rows_with_device_no(device_no)
    for row in rows:
        if any(wear.get("state") == "有效" for wear in _wears(row)):
            return row
    return rows[0]


def _sync_device_status(row: dict[str, Any]) -> None:
    open_tasks = [t for t in _recalls(row) if t.get("status") in RECALL_OPEN]
    if open_tasks and row.get("status") not in ("已回收",):
        row["status"] = "回收中"


def start_recall(
    device_no: str,
    *,
    rescue: dict[str, Any] | None,
    reason: str,
    request: str = "",
) -> tuple[dict[str, Any], dict[str, Any]]:
    """安排一笔实物回收；同一项圈已有在办任务时沿用，不重复开单。"""
    found = active_recall(device_no)
    if found:
        return found
    host = _recall_host(device_no)
    task = {
        "id": f"RC-{host.get('id', 0):04d}-{len(_recalls(host)) + 1}",
        "deviceNo": text(device_no),
        "status": "办理中",
        "reason": reason,
        "rescueId": rescue.get("id") if rescue else None,
        "rescueNo": rescue_no(rescue) if rescue else "",
        "request": request,
        "createdAt": now_text(),
        "completedAt": None,
        "canComplete": True,
        "blockedBy": None,
        "expectedAt": "本次请求可办结",
    }
    _recalls(host).append(task)
    _sync_device_status(host)
    _refresh_recall(device_no)
    return host, task


def _refresh_recall(device_no: str) -> None:
    """回收能否办完，取决于是否还有放归交接留下的生效佩戴。"""
    found = active_recall(device_no)
    if not found:
        return
    _, task = found
    held = handover_wears(device_no)
    if held:
        task["canComplete"] = False
        task["blockedBy"] = (
            f"项圈仍由救护档案 {held[0].get('rescueNo')} 生效佩戴，"
            "需先解除佩戴或取消该次放归交接"
        )
        task["expectedAt"] = "解除佩戴后"
    else:
        task["canComplete"] = True
        task["blockedBy"] = None
        task["expectedAt"] = "本次请求可办结"


def _recall_view(device_no: str, task: dict[str, Any] | None) -> dict[str, Any] | None:
    if task is None:
        return None
    _refresh_recall(device_no)
    open_task = task.get("status") in RECALL_OPEN
    return {
        "id": task.get("id"),
        "deviceNo": task.get("deviceNo"),
        "status": task.get("status"),
        "completed": task.get("status") == "已完成",
        "open": open_task,
        "canComplete": bool(task.get("canComplete")) if open_task else True,
        "blockedBy": task.get("blockedBy") if open_task else None,
        "expectedAt": task.get("completedAt") if not open_task else task.get("expectedAt"),
        "reason": task.get("reason"),
        "rescueNo": task.get("rescueNo"),
        "createdAt": task.get("createdAt"),
        "completedAt": task.get("completedAt"),
    }


def get_card(rescue: dict[str, Any]) -> dict[str, Any] | None:
    card = rescue.get(CARD_FIELD)
    return card if isinstance(card, dict) else None


def receipt(rescue: dict[str, Any]) -> dict[str, Any]:
    """按救护档案当前的真实状态实时生成回执。"""
    card = get_card(rescue) or {}
    device_no = text(card.get("device"))
    result: dict[str, Any] = {
        "rescueNo": rescue_no(rescue),
        "cardNo": card.get("cardNo", ""),
        "cardStatus": card.get("status", "未生成"),
        "request": card.get("request", ""),
        "device": device_no,
        "individual": text(rescue.get("救护对象")),
        "outcome": "未交接",
        "completed": False,
        "canTakeDevice": False,
        "wearRegistered": False,
        "effectiveWear": None,
        "recall": None,
        "nextStep": "提交放归交接",
        "message": "尚无放归交接记录",
    }
    if not card:
        return result

    # 回收回执：本卡关联的那一笔优先，其次是该设备当前在办的那一笔。
    task = recall_by_id(device_no, card.get("recallId")) if card.get("recallId") else None
    linked_task = task is not None and task.get("status") in RECALL_OPEN
    if task is None and card.get("status") == PENDING:
        active = active_recall(device_no)
        task = active[1] if active else None
        linked_task = task is not None
    if task is None:
        active = active_recall(device_no)
        task = active[1] if active else None
    result["recall"] = _recall_view(device_no, task)

    mine = next(
        (w for w in handover_wears(device_no) if w.get("rescueId") == rescue.get("id")),
        None,
    )
    other = next(
        (w for w in handover_wears(device_no) if w.get("rescueId") != rescue.get("id")),
        None,
    )
    # 只有本卡自身的交接还没生效、且回收未办完时，才拦住“能否带设备出发”。
    # 若本卡已生效，回收会被这次佩戴挡住，救护员仍可带设备，但要看到那笔回收。
    recall_holds_device = linked_task

    if mine:
        recall_open = result["recall"] is not None and result["recall"].get("open")
        result.update(
            outcome="已交接",
            completed=True,
            canTakeDevice=not recall_holds_device,
            wearRegistered=True,
            effectiveWear={
                "rescueNo": mine.get("rescueNo"),
                "individual": mine.get("individual"),
                "source": mine.get("source"),
                "at": mine.get("at"),
            },
            nextStep=(
                "可带原设备出发"
                if not recall_holds_device and not recall_open
                else "可带原设备出发；另有回收请求在办，解除佩戴后设备管理员才能办结"
                if not recall_holds_device
                else "有回收请求在办，取消回收或办结后再出发"
            ),
            message=(
                "放归交接已生效，可带原设备出发"
                if not recall_holds_device and not recall_open
                else "放归交接已生效，可带原设备出发；该设备另有回收请求在办，解除佩戴后设备管理员才能办结"
                if not recall_holds_device
                else "放归交接已生效，但该设备另有回收请求未办完，暂不能带原设备出发"
            ),
        )
        return result

    if other:
        result.update(
            outcome="未交接",
            message=(
                f"项圈 {device_no} 已由救护档案 {other.get('rescueNo')} 生效佩戴，"
                "同一项圈只允许一条生效佩戴"
            ),
            nextStep="本次交接不生效，无需重复办理",
            effectiveWear={
                "rescueNo": other.get("rescueNo"),
                "individual": other.get("individual"),
                "source": other.get("source"),
                "at": other.get("at"),
            },
        )
        return result

    if recall_holds_device:
        result.update(
            outcome="处理中",
            canTakeDevice=False,
            message="放归交接已受理，项圈回收尚未办完，佩戴登记未生效，暂不能带原设备出发",
            nextStep="等设备管理员按回收回执办结后，再次提交放归交接",
        )
        return result

    if card.get("status") == "未交接":
        result.update(
            outcome="未交接",
            message=card.get("statusReason") or "本次放归交接未生效",
            nextStep="按回执处理后再提交放归交接",
        )
        return result

    result.update(
        outcome="未交接",
        message="放归交接卡已生成，佩戴尚未生效",
        nextStep="再次提交放归交接，登记外勤佩戴",
    )
    return result


def card_view(rescue: dict[str, Any]) -> dict[str, Any]:
    """救护档案里看到的交接卡：老档案也会保留原救护日期和救护措施。"""
    card = get_card(rescue) or {}
    current = receipt(rescue)
    return {
        "cardNo": card.get("cardNo", ""),
        "request": card.get("request", ""),
        "rescueNo": rescue_no(rescue),
        "rescueId": rescue.get("id"),
        "rescueDate": rescue.get("救护日期", ""),
        "measures": rescue.get("救护措施", ""),
        "individual": text(rescue.get("救护对象")),
        "device": card.get("device", ""),
        "deviceType": card.get("deviceType", ""),
        "handler": card.get("handler", ""),
        "note": card.get("note", ""),
        "status": card.get("status", "未生成"),
        "createdAt": card.get("createdAt", ""),
        "updatedAt": card.get("updatedAt", ""),
        "confirmedAt": card.get("confirmedAt", ""),
        "confirmedBy": card.get("confirmedBy", ""),
        "recallId": card.get("recallId"),
        "receipt": current,
        "message": current["message"],
        "carded": bool(card),
    }


def decorate_rescue(rescue: dict[str, Any]) -> dict[str, Any]:
    """为救护档案补充编号、交接卡和回执，不改动原有字段。"""
    view = dict(rescue)
    current = receipt(rescue)
    view[RESCUE_NO_FIELD] = rescue_no(rescue)
    view[RECEIPT_FIELD] = current
    view["放归交接状态"] = current["outcome"]
    card = get_card(rescue)
    if card:
        view[CARD_FIELD] = card_view(rescue)
        view["放归交接卡编号"] = card.get("cardNo", "")
    else:
        view["放归交接卡编号"] = ""
    return view


def decorate_device(row: dict[str, Any]) -> dict[str, Any]:
    device_no = text(row.get("设备编号"))
    view = dict(row)
    wears = effective_wears(device_no) if device_no else []
    view["佩戴状态"] = "已佩戴" if wears else "未佩戴"
    view["生效佩戴数"] = len(wears)
    view[WEARS_FIELD] = list(_wears(row))
    view["回收任务记录"] = list(_recalls(row))
    task = next(
        (t for t in _recalls(row) if t.get("status") in RECALL_OPEN),
        None,
    )
    if task is None and device_no:
        active = active_recall(device_no)
        task = active[1] if active else None
    if task:
        view["回收状态"] = task.get("status")
        view["待办回收"] = task.get("id")
        view["回收预计完成"] = (
            "解除佩戴后" if not task.get("canComplete", True) else "本次请求可办结"
        )
    else:
        done = completed_recall(device_no) if device_no else None
        view["回收状态"] = "已完成" if done else "无回收任务"
        view["待办回收"] = None
        view["回收预计完成"] = done.get("completedAt") if done else None
    return view


def _pick_row(device_no: str, individual: str) -> tuple[dict[str, Any] | None, str]:
    """确定这次交接落在哪条设备档案；项圈必须属于本次救护的个体。"""
    rows = rows_with_device_no(device_no)
    if not rows:
        return None, f"追踪设备 {device_no} 不存在"
    owned = [row for row in rows if text(row.get("佩戴对象")) == text(individual)]
    if not owned:
        return None, f"追踪设备 {device_no} 不属于本次救护个体「{individual}」，不能交接"
    # 同一编号有多条准备档案时，优先落在已有佩戴的那条，保证佩戴记录唯一。
    for row in owned:
        if any(wear.get("state") == "有效" for wear in _wears(row)):
            return row, ""
    return owned[0], ""


def _in_field(device_no: str, row: dict[str, Any]) -> bool:
    return (
        bool(deployment_wears(device_no))
        or active_recall(device_no) is not None
        or text(row.get("status")) in DEVICE_IN_FIELD
    )


def _queued_cards(device_no: str) -> list[tuple[dict[str, Any], dict[str, Any]]]:
    """同一项圈下所有排队中的交接卡，按到达先后排序（写入更新时间保证并发时次序可复现）。"""
    queued = []
    for item in store.rows(RESCUE):
        card = get_card(item)
        if not card or text(card.get("device")) != text(device_no):
            continue
        if card.get("status") != PENDING:
            continue
        queued.append((item, card))
    queued.sort(key=lambda pair: (
        text(pair[1].get("createdAt")),
        text(pair[1].get("updatedAt")),
        text(pair[1].get("request")),
    ))
    return queued


def _queue_ahead(device_no: str, rescue_id: int) -> dict[str, Any] | None:
    queue = _queued_cards(device_no)
    for index, (item, card) in enumerate(queue):
        if item.get("id") == rescue_id:
            if index == 0:
                return None
            first = queue[0][0]
            return {"rescueId": first.get("id"), "rescueNo": rescue_no(first)}
    if queue:
        first = queue[0][0]
        return {"rescueId": first.get("id"), "rescueNo": rescue_no(first)}
    return None


def _expire_queue(device_no: str, winner_id: int) -> None:
    """项圈已有生效佩戴后，其余排队中的交接卡一律作未交接处理，避免悬空。"""
    winner = store.find(RESCUE, winner_id)
    winner_no = rescue_no(winner) if winner else ""
    for item, card in _queued_cards(device_no):
        if item.get("id") == winner_id:
            continue
        card["status"] = MISSED
        card["statusReason"] = (
            f"项圈 {device_no} 已由救护档案 {winner_no} 生效佩戴，"
            "同一项圈只允许一条有效佩戴"
        )
        card["updatedAt"] = now_text()
        item[RECEIPT_FIELD] = receipt(item)


def _write_card(
    rescue: dict[str, Any],
    *,
    device_no: str,
    row: dict[str, Any],
    handler: str,
    note: str,
    request_id: str,
    status: str,
    status_reason: str = "",
    recall_task: dict[str, Any] | None = None,
) -> dict[str, Any]:
    old = get_card(rescue) or {}
    card = {
        "cardNo": f"放归交接卡-{rescue_no(rescue)}-{device_no}",
        "request": request_id,
        "rescueId": rescue.get("id"),
        "rescueNo": rescue_no(rescue),
        "individual": text(rescue.get("救护对象")),
        "device": device_no,
        "deviceId": row.get("id"),
        "deviceType": row.get("设备类型", ""),
        "handler": handler,
        "note": note,
        "status": status,
        "statusReason": status_reason,
        "recallId": recall_task.get("id") if recall_task else None,
        "createdAt": old.get("createdAt") or now_text(),
        "updatedAt": now_text(),
        "confirmedAt": old.get("confirmedAt") if status != "已交接" else old.get("confirmedAt") or now_text(),
        "confirmedBy": old.get("confirmedBy") if status != "已交接" else handler or old.get("confirmedBy", ""),
        "receivedAt": now_text(),
    }
    rescue[CARD_FIELD] = card
    rescue[RECEIPT_FIELD] = receipt(rescue)
    row[RESCUE_NO_FIELD] = rescue_no(rescue)
    row["交接卡编号"] = card["cardNo"]
    return card


def submit(rescue_id: int, values: dict[str, Any]) -> tuple[Any, str, dict[str, Any]]:
    """提交放归交接。写事务同时锁住救护档案和设备档案，避免并发叠加佩戴。"""
    with store.edit(RESCUE, DEVICE):
        return _submit_locked(rescue_id, values)


def _submit_locked(rescue_id: int, values: dict[str, Any]) -> tuple[Any, str, dict[str, Any]]:
    rescue = store.find(RESCUE, rescue_id)
    if rescue is None:
        return None, f"救护档案 {rescue_id} 不存在或已归档", {}
    if rescue.get("status") not in ("已康复", "已放归"):
        return None, "救护档案尚未康复，不能办理放归交接", receipt(rescue)

    device_no = text(
        values.get("项圈编号")
        or values.get("设备编号")
        or values.get("device")
        or values.get("项圈")
    )
    if not device_no:
        return None, "请填写交接的项圈编号", receipt(rescue)
    individual = text(rescue.get("救护对象"))
    row, error = _pick_row(device_no, individual)
    if row is None:
        return None, error, receipt(rescue)

    handler = text(values.get("交接人") or values.get("handler"))
    note = text(values.get("备注说明") or values.get("note"))
    request_id = text(values.get("requestId") or values.get("request")) or (
        f"HO-{rescue_no(rescue)}-{device_no}"
    )

    # 本次救护已有生效佩戴：幂等回放，不再新增佩戴。
    mine = next(
        (w for w in handover_wears(device_no) if w.get("rescueId") == rescue_id),
        None,
    )
    card = get_card(rescue)
    if mine:
        return rescue, "该放归交接已生效，无需重复提交", receipt(rescue)

    # 本卡已排队：先到先得；只有排在最前且项圈可用时，才轮到它登记佩戴。
    if card and text(card.get("device")) == device_no and card.get("status") == PENDING:
        ahead = _queue_ahead(device_no, rescue_id)
        if ahead:
            card["recallId"] = card.get("recallId")
            rescue[RECEIPT_FIELD] = receipt(rescue)
            return (
                rescue,
                f"该放归交接仍在排队，前面是救护档案 {ahead['rescueNo']}，请按回执办理",
                receipt(rescue),
            )
        if _in_field(device_no, row) or active_recall(device_no):
            card["request"] = request_id
            card["handler"] = handler or card.get("handler", "")
            card["note"] = note or card.get("note", "")
            card["updatedAt"] = now_text()
            _refresh_recall(device_no)
            rescue[RECEIPT_FIELD] = receipt(rescue)
            return (
                rescue,
                "该放归交接仍在等待回收办结，已沿用原受理单，请按回执确认后再带设备出发",
                receipt(rescue),
            )
        # 回收已经办完，轮到这张卡登记佩戴。

    # 同一项圈已被其他救护生效佩戴：只回执，不再登记。
    other = next(
        (w for w in handover_wears(device_no) if w.get("rescueId") != rescue_id),
        None,
    )
    if other:
        _write_card(
            rescue, device_no=device_no, row=row, handler=handler, note=note,
            request_id=request_id, status=MISSED,
            status_reason=(
                f"项圈 {device_no} 已由救护档案 {other.get('rescueNo')} 生效佩戴，"
                "同一项圈只允许一条有效佩戴"
            ),
        )
        return (
            None,
            f"项圈 {device_no} 已由救护档案 {other.get('rescueNo')} 生效佩戴，"
            "同一项圈只允许一条有效佩戴",
            receipt(rescue),
        )

    # 同一项圈已有别人排队：先到先得，后到的只拿回执。
    ahead = _queue_ahead(device_no, rescue_id)
    if ahead:
        _write_card(
            rescue, device_no=device_no, row=row, handler=handler, note=note,
            request_id=request_id, status=MISSED,
            status_reason=(
                f"项圈 {device_no} 已有救护档案 {ahead['rescueNo']} 的交接排队，"
                "本次交接未受理"
            ),
        )
        return (
            None,
            f"项圈 {device_no} 已有救护档案 {ahead['rescueNo']} 的交接排队，本次交接未受理",
            receipt(rescue),
        )

    # 项圈仍在野外（已部署/信号正常/回收中）或已有回收请求：交接先排队并触发回收。
    if _in_field(device_no, row) or active_recall(device_no):
        host, task = start_recall(
            device_no,
            rescue=rescue,
            reason="放归交接前需先完成实物回收",
            request=request_id,
        )
        _write_card(
            rescue, device_no=device_no, row=host, handler=handler, note=note,
            request_id=request_id, status=PENDING, recall_task=task,
        )
        _refresh_recall(device_no)
        current = receipt(rescue)
        return (
            rescue,
            f"放归交接已受理，但项圈 {device_no} 正在回收，佩戴登记尚未生效，"
            "请按回执确认后再带设备出发",
            current,
        )

    # 项圈可用：轮到本卡，登记唯一一条生效佩戴。
    _end_wears(row, source="部署", reason="放归交接重新登记佩戴")
    _wears(row).append({
        "state": "有效",
        "source": "放归交接",
        "rescueId": rescue_id,
        "rescueNo": rescue_no(rescue),
        "individual": individual,
        "request": request_id,
        "at": now_text(),
    })
    row["status"] = "已部署"
    row["pending"] = False
    row["佩戴对象"] = individual
    _write_card(
        rescue, device_no=device_no, row=row, handler=handler, note=note,
        request_id=request_id, status="已交接",
    )
    rescue["status"] = "已放归"
    rescue["pending"] = False
    rescue[RECEIPT_FIELD] = receipt(rescue)
    _expire_queue(device_no, rescue_id)
    return (
        rescue,
        f"放归交接已确认，佩戴登记已生效：{device_no} → {individual}",
        receipt(rescue),
    )


# ---- 救护档案动作：确认放归（可带项圈交接） ----

def confirm_release(
    rescue_id: int,
    values: dict[str, Any],
) -> tuple[Any, str, dict[str, Any]]:
    """确认放归。未填项圈时保留原放归口径；填写项圈时同一次事务内办理交接。"""
    device_no = text(
        values.get("项圈编号")
        or values.get("设备编号")
        or values.get("device")
        or values.get("项圈")
    )
    if not device_no:
        with store.edit(RESCUE):
            rescue = store.find(RESCUE, rescue_id)
            if rescue is None:
                return None, f"救护档案 {rescue_id} 不存在或已归档", {}
            rescue["status"] = "已放归"
            rescue["pending"] = False
            current = receipt(rescue)
            current["message"] = "救护档案已放归（本次未登记项圈交接）"
            current["nextStep"] = "如需交接项圈，请再提交放归交接"
            rescue[RECEIPT_FIELD] = current
            return rescue, current["message"], current

    # 放归与交接在同一事务里完成，避免出现“已放归但交接没落盘”的中间态。
    with store.edit(RESCUE, DEVICE):
        entry, message, current = _submit_locked(rescue_id, values)
        rescue = store.find(RESCUE, rescue_id)
        if entry is None or rescue is None:
            return None, message, current
        rescue["status"] = "已放归"
        rescue["pending"] = False
        if rescue.get(CARD_FIELD):
            rescue[RECEIPT_FIELD] = receipt(rescue)
        else:
            rescue[RECEIPT_FIELD] = current
        return rescue, message, rescue[RECEIPT_FIELD]


def read_card(rescue_id: int) -> dict[str, Any] | None:
    rescue = store.find(RESCUE, rescue_id)
    if rescue is None:
        return None
    view = card_view(rescue)
    view["receipt"] = receipt(rescue)
    return view


# ---- 设备侧：按交接回执登记佩戴 / 安排与办结回收 ----

def register_wear(device_row: dict[str, Any]) -> tuple[Any, str, dict[str, Any]]:
    """设备收到交接卡后按回执登记外勤佩戴；回执不允许时绝不虚报。"""
    device_no = text(device_row.get("设备编号"))
    with store.edit(DEVICE, RESCUE):
        row = store.find(DEVICE, device_row.get("id"))
        if row is None:
            return None, "设备档案不存在或已归档", {}
        # 找到这台设备收到的、且属于本档案佩戴对象的放归交接卡。
        candidates = [
            item for item in store.rows(RESCUE)
            if get_card(item)
            and text((get_card(item) or {}).get("device")) == device_no
            and (get_card(item) or {}).get("status") in (PENDING, "已交接")
        ]
        rescue = next(
            (item for item in candidates
             if text(item.get("救护对象")) == text(row.get("佩戴对象"))),
            None,
        )
        if rescue is None:
            if candidates:
                other = candidates[0]
                return None, (
                    f"交接卡对应的救护个体是「{text(other.get('救护对象'))}」，"
                    f"该设备档案属于「{text(row.get('佩戴对象'))}」，不能在此登记佩戴"
                ), receipt(other)
            return None, "该设备尚未收到放归交接卡，不能登记外勤佩戴", {}
        individual = text(rescue.get("救护对象"))
        current = receipt(rescue)
        mine = next(
            (w for w in handover_wears(device_no) if w.get("rescueId") == rescue.get("id")),
            None,
        )
        if mine:
            return row, "外勤佩戴已登记，无需重复登记", current
        if not current["canTakeDevice"]:
            return None, f"回执显示暂不能登记佩戴：{current['message']}", current
        _wears(row).append({
            "state": "有效",
            "source": "放归交接",
            "rescueId": rescue.get("id"),
            "rescueNo": rescue_no(rescue),
            "individual": individual,
            "request": current.get("request", ""),
            "at": now_text(),
        })
        row["status"] = "已部署"
        row["pending"] = False
        card = get_card(rescue) or {}
        card["status"] = "已交接"
        card["updatedAt"] = now_text()
        card["confirmedAt"] = card.get("confirmedAt") or now_text()
        rescue[CARD_FIELD] = card
        rescue["status"] = "已放归"
        rescue["pending"] = False
        rescue[RECEIPT_FIELD] = receipt(rescue)
        _expire_queue(device_no, rescue.get("id"))
        return row, "外勤佩戴已按交接回执登记", receipt(rescue)


def arrange_recall(device_row: dict[str, Any]) -> tuple[Any, str, dict[str, Any]]:
    """设备管理员安排实物回收：只开单，不直接标记已回收。"""
    device_no = text(device_row.get("设备编号"))
    with store.edit(DEVICE, RESCUE):
        row = store.find(DEVICE, device_row.get("id"))
        if row is None:
            return None, "设备档案不存在或已归档", {}
        if row.get("status") == "已回收" and not active_recall(device_no):
            return row, "设备已回收，无需重复安排", _device_receipt(row)
        host, task = start_recall(
            device_no, rescue=None, reason="设备管理员安排实物回收", request="",
        )
        _refresh_recall(device_no)
        current = _device_receipt(host)
        return host, (
            f"回收已受理（{task.get('id')}），尚未完成；"
            + (current.get("blockedBy") or "按回执确认办结后才会记已回收")
        ), current


def complete_recall(device_row: dict[str, Any]) -> tuple[Any, str, dict[str, Any]]:
    """确认实物回收。只要还有放归交接的生效佩戴，就明确拒绝，不记完成。"""
    device_no = text(device_row.get("设备编号"))
    with store.edit(DEVICE, RESCUE):
        row = store.find(DEVICE, device_row.get("id"))
        if row is None:
            return None, "设备档案不存在或已归档", {}
        held = handover_wears(device_no)
        found = active_recall(device_no)
        if found:
            host, task = found
        else:
            host, task = row, None

        if held:
            if task is not None:
                task["canComplete"] = False
                task["blockedBy"] = (
                    f"项圈仍由救护档案 {held[0].get('rescueNo')} 生效佩戴，"
                    "需先解除佩戴或取消该次放归交接"
                )
                task["expectedAt"] = "解除佩戴后"
            current = _device_receipt(host)
            current.update(canComplete=False, status="办理中", completed=False)
            return None, (
                f"回收未完成：项圈仍由救护档案 {held[0].get('rescueNo')} 生效佩戴，"
                "需先解除佩戴或取消该次放归交接"
            ), current

        if task is None:
            done = completed_recall(device_no)
            if row.get("status") == "已回收" and done:
                return row, "设备已回收，回收任务已完成，无需重复确认", _device_receipt(row)
            host, task = start_recall(
                device_no, rescue=None, reason="设备管理员确认实物回收", request="",
            )

        task["status"] = "已完成"
        task["completedAt"] = now_text()
        task["canComplete"] = True
        task["blockedBy"] = None
        _end_all_wears(device_no, source="部署", reason="实物回收完成")
        host["status"] = "已回收"
        host["pending"] = False
        current = _device_receipt(host)
        return host, f"回收已完成（{task.get('id')}）", current


def release_wear(device_row: dict[str, Any], reason: str = "解除交接佩戴") -> tuple[Any, str, dict[str, Any]]:
    """解除佩戴。交接卡回到未交接，被它挡住的回收请求随即可以办结。"""
    device_no = text(device_row.get("设备编号"))
    with store.edit(DEVICE, RESCUE):
        row = store.find(DEVICE, device_row.get("id"))
        if row is None:
            return None, "设备档案不存在或已归档", {}
        active = [wear for wear in _wears(row) if wear.get("state") == "有效"]
        if not active:
            return row, "该设备当前没有生效佩戴，无需解除", _device_receipt(row)
        for wear in active:
            wear["state"] = "已结束"
            wear["endedAt"] = now_text()
            wear["endedReason"] = reason
            if wear.get("source") == "放归交接" and wear.get("rescueId"):
                rescue = store.find(RESCUE, wear["rescueId"])
                if rescue is not None:
                    card = get_card(rescue)
                    if card and text(card.get("device")) == device_no:
                        card["status"] = "未交接"
                        card["statusReason"] = "交接佩戴已解除，需重新提交放归交接"
                        card["updatedAt"] = now_text()
                    rescue[RECEIPT_FIELD] = receipt(rescue)
        row["status"] = "待部署"
        row["pending"] = True
        _refresh_recall(device_no)
        return row, "佩戴已解除，回收请求可按回执继续办理", _device_receipt(row)


def _device_receipt(row: dict[str, Any]) -> dict[str, Any]:
    device_no = text(row.get("设备编号"))
    found = active_recall(device_no)
    task = found[1] if found else None
    if task is None:
        task = completed_recall(device_no)
    view = _recall_view(device_no, task) or {
        "status": "无回收任务",
        "completed": False,
        "open": False,
        "canComplete": True,
        "blockedBy": None,
        "expectedAt": None,
    }
    view.update(
        deviceNo=device_no,
        rescueNo=row.get(RESCUE_NO_FIELD, ""),
        cardNo=row.get("交接卡编号", ""),
        canComplete=view.get("canComplete", True),
        abandoned=bool(handover_wears(device_no)),
        wears=[
            {
                "state": wear.get("state"),
                "source": wear.get("source"),
                "rescueNo": wear.get("rescueNo"),
                "individual": wear.get("individual"),
                "at": wear.get("at"),
            }
            for wear in _wears(row)
        ],
    )
    return view


def device_receipt(device_row: dict[str, Any]) -> dict[str, Any] | None:
    row = store.find(DEVICE, device_row.get("id"))
    return _device_receipt(row) if row else None


# ---- 交接卡模块：只读视图 + 提交动作 ----

class ReleaseHandoverService(BaseModuleService):
    MODULE = "release_handover"
    ENTITY = "放归交接卡"
    LIST_FIELDS = [
        "交接卡编号", "救护档案编号", "救护对象", "项圈编号",
        "交接状态", "交接人", "交接日期", "救护日期", "救护措施", "备注说明",
    ]
    REQUIRED_FIELDS = ["救护档案编号", "项圈编号"]
    STATUS_ORDER = ["已交接", "待交接", "未交接", "未生成"]
    ACTION_RULES = {"提交放归交接": "已交接", "确认交接": "已交接"}
    NEGATIVE_ACTIONS = []

    def _rows(self) -> list[dict[str, Any]]:
        result = []
        for rescue in store.rows(RESCUE):
            card = get_card(rescue)
            released = rescue.get("status") == "已放归"
            if card is None and not released:
                continue
            result.append(self.view(rescue))
        return result

    def list_entries(self, *, filters=None, keyword=None, status=None, page=1, size=20):
        rows = self._rows()
        for field, expected in (filters or {}).items():
            if field in self.LIST_FIELDS:
                rows = [
                    row for row in rows
                    if expected.casefold() in str(row.get(field, "")).casefold()
                ]
        if keyword:
            rows = [
                row for row in rows
                if keyword.casefold() in str(row.get("交接卡编号", "")).casefold()
                or keyword.casefold() in str(row.get("救护档案编号", "")).casefold()
            ]
        if status:
            rows = [row for row in rows if row.get("status") == status]
        total = len(rows)
        start = (page - 1) * size
        return rows[start:start + size], total

    def get_entry(self, entry_id: int):
        rescue = store.find(RESCUE, entry_id)
        if rescue is None:
            return None
        if get_card(rescue) is None and rescue.get("status") != "已放归":
            return None
        return self.view(rescue)

    def not_found(self, entry_id: int) -> str:
        return f"{self.ENTITY} {entry_id} 不存在或尚未放归"

    def create_entry(self, values):
        return None, ["放归交接卡随救护档案生成，请在救护档案提交放归交接"]

    def run_action(self, entry_id: int, action: str, values: dict[str, Any] | None = None):
        if action not in SUBMIT_ACTIONS:
            return None, f"动作「{action}」不属于{self.MODULE}可执行范围"
        rescue, message, _ = submit(entry_id, values or {})
        if rescue is None:
            return None, message
        return self.view(rescue), message

    def _run_action(self, entry_id: int, action: str):
        return self.run_action(entry_id, action)

    def view(self, rescue: dict[str, Any]) -> dict[str, Any]:
        card = card_view(rescue)
        current = receipt(rescue)
        label = {
            "已交接": "已交接",
            "待交接": "待交接",
            "未交接": "未交接",
            "未生成": "未生成",
        }.get(card["status"], card["status"])
        return {
            "id": rescue.get("id"),
            "status": label,
            "pending": label != "已交接",
            "abnormal": label == "未交接",
            "交接卡编号": card["cardNo"],
            "救护档案编号": card["rescueNo"],
            "救护对象": card["individual"],
            "项圈编号": card["device"],
            "交接状态": label,
            "交接人": card["handler"] or card["confirmedBy"],
            "交接日期": (card["confirmedAt"] or card["createdAt"] or "")[:10],
            "救护日期": card["rescueDate"],
            "救护措施": card["measures"],
            "备注说明": current["message"],
            "card": card,
            "receipt": current,
        }

    def domain_snapshot(self) -> dict[str, Any]:
        rows = self._rows()
        by_status = {
            status: sum(1 for row in rows if row.get("status") == status)
            for status in self.STATUS_ORDER
        }
        return {
            "module": self.MODULE,
            "entity": self.ENTITY,
            "artifact": "放归交接卡",
            "count": len(rows),
            "by_status": by_status,
            "abnormal": sum(1 for row in rows if row.get("abnormal")),
        }
