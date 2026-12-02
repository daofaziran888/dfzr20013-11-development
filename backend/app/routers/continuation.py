"""雨天彩排接续单接口：切换上报、现场接续动作和应急页待办关闭。"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query

from app.schemas import ActionResult, ContinuationActionPayload, ContinuationStartPayload
from app.services import rain_continuation as flow

router = APIRouter(prefix="/api/continuation", tags=["雨天彩排接续"])


def _resolve_seq(sheet: dict[str, Any], payload: ContinuationActionPayload) -> int:
    if payload.seq is not None:
        return int(payload.seq)
    raw_seq = (payload.model_extra or {}).get("环节序号")
    if raw_seq not in (None, ""):
        return int(raw_seq)
    name = (payload.segment or "").strip() or str(
        (payload.model_extra or {}).get("环节") or ""
    ).strip()
    if name:
        for seg in sheet["segments"]:
            if seg["name"] == name or str(seg["seq"]) == name:
                return int(seg["seq"])
        raise HTTPException(status_code=404, detail=f"接续单中没有环节「{name}」")
    raise HTTPException(status_code=422, detail="需要提供环节序号 seq 或环节名称 segment")


def _action_result(
    outcome: tuple[dict[str, Any] | None, str]
) -> ActionResult:
    sheet, message = outcome
    # 幂等场景（重复上报、重复确认）会带着单据返回 ok=True；真正的拒绝没有单据。
    return ActionResult(ok=sheet is not None, message=message, entry=sheet)


@router.get("", response_model=dict)
def list_sheets(
    active: bool | None = Query(default=None),
    status: str | None = Query(default=None),
    emergency_id: int | None = Query(default=None),
    page: int = Query(default=1, ge=1),
    size: int = Query(default=100, ge=1, le=500),
) -> dict[str, Any]:
    items, total = flow.list_sheets(
        active=active, status=status, emergency_id=emergency_id, page=page, size=size
    )
    return {"items": items, "total": total, "page": page, "size": size}


@router.get("/current", response_model=dict)
def current_sheet() -> dict[str, Any]:
    sheet = flow.current_sheet()
    if sheet is None:
        raise HTTPException(status_code=404, detail="当前没有进行中的雨天彩排接续")
    return sheet


@router.post("", response_model=ActionResult)
def start_switch(payload: ContinuationStartPayload) -> ActionResult:
    values = dict(payload.values) if payload.values else {}
    for key, value in (payload.model_extra or {}).items():
        values.setdefault(key, value)
    return _action_result(flow.start_switch(values))


@router.post("/progress", response_model=ActionResult)
def mark_progress(payload: ContinuationStartPayload) -> ActionResult:
    """室外领场在切换前点击“本段走完”，先留原地记录。"""
    values = dict(payload.values) if payload.values else {}
    for key, value in (payload.model_extra or {}).items():
        values.setdefault(key, value)
    return _action_result(flow.mark_original_done(values))


@router.get("/{sheet_id}", response_model=dict)
def get_sheet(sheet_id: int) -> dict[str, Any]:
    sheet = flow.get_sheet(sheet_id)
    if sheet is None:
        raise HTTPException(status_code=404, detail=f"彩排接续单 {sheet_id} 不存在")
    return sheet


@router.get("/{sheet_id}/checkup", response_model=dict)
def checkup(sheet_id: int, operator: str = Query(default="")) -> dict[str, Any]:
    result = flow.checkup(sheet_id, operator)
    if result is None:
        raise HTTPException(status_code=404, detail=f"彩排接续单 {sheet_id} 不存在")
    return result


@router.post("/{sheet_id}/actions", response_model=ActionResult)
def run_action(sheet_id: int, payload: ContinuationActionPayload) -> ActionResult:
    action = payload.action.strip() or str(
        (payload.model_extra or {}).get("动作") or ""
    ).strip()
    sheet = flow.get_sheet(sheet_id)
    if sheet is None:
        return ActionResult(ok=False, message=f"彩排接续单 {sheet_id} 不存在")

    operator = payload.operator.strip() or str(
        (payload.model_extra or {}).get("操作人") or ""
    ).strip()
    people = payload.people
    if people is None:
        people = (payload.model_extra or {}).get("已到位人员")
    at = payload.at or (payload.model_extra or {}).get("完成时间")
    note = payload.note or (payload.model_extra or {}).get("备注")
    owner = payload.owner or (payload.model_extra or {}).get("内厅领场")

    if action in ("重复上报", "再次上报", "上报预案"):
        return _action_result(flow.report_switch_again(sheet_id))

    if action in ("本段走完", "原地完成", "记录原地完成"):
        seq = _resolve_seq(sheet, payload)
        return _action_result(
            flow.complete_original(
                sheet_id, seq, operator=operator,
                people=people, at=at,
            )
        )

    if action in ("从头来", "重来", "跳过"):
        seq = _resolve_seq(sheet, payload)
        return _action_result(
            flow.plan_segment(
                sheet_id, seq, action=action, operator=operator,
                note=note or "",
            )
        )

    if action in ("指派内厅领场", "指派领场"):
        seq = _resolve_seq(sheet, payload)
        return _action_result(
            flow.assign_indoor_owner(
                sheet_id, seq, owner=owner or "",
                operator=operator,
            )
        )

    if action in ("接续完成", "内厅完成", "确认完成"):
        seq = _resolve_seq(sheet, payload)
        return _action_result(
            flow.confirm_indoor(
                sheet_id, seq, operator=operator,
                people=people, at=at,
            )
        )

    if action in ("原场地收尾签字", "签字", "收尾签字"):
        return _action_result(
            flow.sign_original(sheet_id, payload.seq, operator=operator)
        )

    if action in ("关闭待办", "关闭切换待办", "关闭本轮切换"):
        return _action_result(
            flow.close_switch(sheet_id, operator=operator)
        )

    return ActionResult(ok=False, message=f"动作「{action}」不属于彩排接续单可执行范围")
