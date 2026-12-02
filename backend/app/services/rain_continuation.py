"""雨天彩排接续领域服务。

一场室外彩排因下雨切换到备用内厅时，现场需要一张“彩排接续单”：

* 同一次切换（``switch_key``）无论预案上报多少次，只生成一张接续单；
  重复上报只追加一次上报记录，不会重复派发内厅到位任务。
* 切换前/切换瞬间已经走完的环节按原场地、当时已到位人员留档，
  切换后可以逐段复核。切换指令与“本段走完”冲突时，实际完成留档，
  内厅不再重复排这一段。
* 未走完的环节按原顺序保留，现场导演逐段安排“从头来”或“跳过”，
  每个剩余环节只指派一名内厅领场人，且只有该领场人能确认完成。
* 原场地记录由原场地收尾人签字；完成后应急页可关闭本轮切换待办。

数据放在 ``rain_continuation`` 内部工作区，不出现在工作台导航模块里。
"""
from __future__ import annotations

from copy import deepcopy
from datetime import date, datetime
from typing import Any

from app.store import store

MODULE = "rain_continuation"
PROGRESS_MODULE = "rain_continuation_progress"

SHEET_ACTIVE = "接续中"
SHEET_CLOSED = "已关闭"

SEG_PENDING = "待接续"
SEG_RESTART = "从头来"
SEG_DONE_ORIGINAL = "已完成"
SEG_DONE_INDOOR = "接续完成"
SEG_SKIPPED = "已跳过"

FINAL_STATES = {SEG_DONE_ORIGINAL, SEG_DONE_INDOOR, SEG_SKIPPED}
OPEN_STATES = {SEG_PENDING, SEG_RESTART}

RESTART_ALIASES = {"从头来", "重来", "重新开始", "restart", "redo"}
SKIP_ALIASES = {"跳过", "skip", "已走完跳过"}

DEFAULT_SEGMENTS = ["开场", "新人入场", "仪式环节", "合影", "退场"]


def _now() -> str:
    return datetime.now().astimezone().strftime("%Y-%m-%d %H:%M:%S")


def _text(value: Any) -> str:
    return str(value or "").strip()


def _people(value: Any) -> list[str]:
    """把“张三、李四”或数组统一成去重的人员列表。"""
    if value is None:
        return []
    if isinstance(value, str):
        raw = value
        for mark in ("，", ",", "、", ";", "；", "\n", "/", "|"):
            raw = raw.replace(mark, " ")
        candidates = raw.split()
    elif isinstance(value, (list, tuple, set)):
        candidates = [str(item) for item in value]
    else:
        candidates = [str(value)]
    result: list[str] = []
    for item in candidates:
        name = item.strip()
        if name and name not in result:
            result.append(name)
    return result


def _segment_list(value: Any) -> list[dict[str, Any]]:
    """接受换行/逗号文本、名称数组或 {name, seq, owner} 数组，按给定顺序整理。"""
    if value is None or value == "":
        return []
    if isinstance(value, str):
        raw = value
        for mark in ("；", ";", "，", ","):
            raw = raw.replace(mark, "\n")
        parsed: list[dict[str, Any]] = [
            {"name": line.strip(), "seq": None, "owner": ""}
            for line in raw.splitlines()
        ]
    elif isinstance(value, (list, tuple)):
        parsed = []
        for item in value:
            if isinstance(item, dict):
                name = _text(item.get("name") or item.get("环节") or item.get("环节名称"))
                parsed.append(
                    {
                        "name": name,
                        "seq": item.get("seq"),
                        "owner": _text(
                            item.get("owner") or item.get("领场人") or item.get("indoor_owner")
                        ),
                    }
                )
            else:
                parsed.append({"name": _text(item), "seq": None, "owner": ""})
    else:
        return []
    cleaned = [item for item in parsed if item["name"]]
    if cleaned and all(item["seq"] is not None for item in cleaned):
        cleaned.sort(key=lambda item: int(item["seq"]))
    return cleaned


def _fallback_segments() -> list[dict[str, Any]]:
    """未显式提供环节时，沿用仪式流程里已编排的顺序。"""
    rows = sorted(
        store.rows("ceremony_flow"),
        key=lambda row: (_text(row.get("预定时间")), int(row.get("id", 0))),
    )
    names = [_text(row.get("环节名称")) for row in rows if _text(row.get("环节名称"))]
    names = names or list(DEFAULT_SEGMENTS)
    return [
        {"name": name, "seq": index + 1, "owner": ""}
        for index, name in enumerate(names)
    ]


def _markers(value: Any) -> list[str]:
    """已完成环节可以用序号也可以写名称；统一转成字符串集合。"""
    if value is None:
        return []
    if isinstance(value, (list, tuple, set)):
        return [_text(item) for item in value if _text(item)]
    return _people(value)


def _segment(sheet: dict[str, Any], seq: int) -> dict[str, Any] | None:
    return next((seg for seg in sheet["segments"] if int(seg["seq"]) == int(seq)), None)


def _dispatch(sheet: dict[str, Any], seq: int) -> dict[str, Any] | None:
    return next(
        (task for task in sheet["dispatches"] if int(task["seq"]) == int(seq)), None
    )


def _log(sheet: dict[str, Any], action: str, operator: str, note: str = "") -> None:
    sheet["log"].append(
        {"at": _now(), "action": action, "operator": operator, "note": note}
    )


START_ALIASES = {
    "emergency_id": ("emergency_id", "应急预案", "预案ID", "emergency", "emergency_plan_id"),
    "plan": ("plan", "预案", "预案名称", "应急方案"),
    "contact": ("contact", "联系人", "预案联系人"),
    "rehearsal_date": ("rehearsal_date", "彩排日期"),
    "original_venue": ("original_venue", "原场地", "室外场地", "原场地名称"),
    "indoor_venue": ("indoor_venue", "室内场地", "备用场地", "备用内厅", "内厅"),
    "outdoor_lead": ("outdoor_lead", "原领场人", "室外领场", "领场人"),
    "indoor_lead": ("indoor_lead", "内厅领场", "室内领场"),
    "director": ("director", "现场导演", "导演"),
    "outdoor_closer": ("outdoor_closer", "原场地收尾人", "收尾人"),
    "runway_id": ("runway_id", "彩排记录ID", "彩排记录"),
    "present_people": ("present_people", "已到位人员", "在场人员", "已到位"),
    "segments": ("segments", "环节", "环节顺序", "环节列表", "彩排环节"),
    "completed_segments": (
        "completed_segments", "已走完环节", "已完成环节", "已走完", "走完的环节",
    ),
    "current_segment": (
        "current_segment", "正在进行的环节", "当前环节", "切换时环节",
        "本段", "segment", "环节名称",
    ),
    "current_completed": ("current_completed", "当前环节已走完", "本段已走完", "本段走完"),
    "reporter": ("reporter", "上报人"),
    "remark": ("remark", "备注"),
    "switch_key": ("switch_key", "切换标识", "切换编号"),
    "at": ("at", "完成时间", "点击时间"),
    "segment": ("segment", "本段", "环节名称"),
}


def _normalize_start(values: dict[str, Any]) -> dict[str, Any]:
    """把中文别名/平铺字段归一成服务内部字段名；只补齐缺失值。"""
    normalized = dict(values)
    for target, aliases in START_ALIASES.items():
        if normalized.get(target) not in (None, "", []):
            continue
        for alias in aliases:
            if alias in values and values[alias] not in (None, ""):
                normalized[target] = values[alias]
                break
    legacy_completed = _text(
        values.get("completed") or values.get("already_completed")
    )
    if not normalized.get("completed_segments") and legacy_completed:
        normalized["completed_segments"] = legacy_completed
    flag = normalized.get("current_completed")
    if isinstance(flag, str):
        normalized["current_completed"] = flag.strip().casefold() in (
            "1", "true", "yes", "y", "是", "已走完", "完成",
        )
    else:
        normalized["current_completed"] = bool(flag)
    return normalized


def mark_original_done(values: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
    """切换指令之前，室外领场点击“本段走完”。

    这条记录先落在原地进度里；即使避雨预案随后才上报，也不会把这一段
    当成“未走完”重新派给内厅。若接续单已经存在，则直接并入并标记复核。
    """
    values = _normalize_start(values)
    lead = _text(values.get("outdoor_lead")) or _text(values.get("indoor_lead"))
    segment = _text(values.get("current_segment")) or _text(values.get("segment"))
    if not segment or not lead:
        return None, "需要提供室外领场人和刚走完的环节"
    progress_key = _text(values.get("switch_key")) or "|".join(
        [
            _text(values.get("emergency_id")),
            _text(values.get("rehearsal_date")) or date.today().isoformat(),
            _text(values.get("original_venue")),
            lead,
            segment,
        ]
    )
    with store.edit(PROGRESS_MODULE):
        rows = store.rows(PROGRESS_MODULE)
        record = next((row for row in rows if row["progress_key"] == progress_key), None)
        if record is None:
            record = {
                "id": max((int(row["id"]) for row in rows), default=0) + 1,
                "progress_key": progress_key,
                "emergency_id": values.get("emergency_id"),
                "rehearsal_date": _text(values.get("rehearsal_date"))
                or date.today().isoformat(),
                "original_venue": _text(values.get("original_venue")),
                "outdoor_lead": lead,
                "segment": segment,
                "present_people": _people(values.get("present_people")),
                "at": _text(values.get("at")) or _now(),
                "note": _text(values.get("remark")),
                "absorbed_sheet_id": None,
            }
            rows.append(record)
        else:
            record["present_people"] = _people(
                [*record["present_people"], *_people(values.get("present_people"))]
            )

    # 已经生成了接续单的话，直接并进对应环节，避免二次派发。
    target_key = _text(values.get("switch_key"))
    with store.edit(MODULE):
        sheets = store.rows(MODULE)
        sheet = None
        if target_key:
            sheet = next(
                (row for row in sheets if row["switch_key"] == target_key), None
            )
        if sheet is None:
            sheet = next(
                (
                    row
                    for row in reversed(sheets)
                    if row["status"] == SHEET_ACTIVE
                    and row["outdoor_lead"] == lead
                    and row["rehearsal_date"] == record["rehearsal_date"]
                    and (not record["original_venue"]
                         or row["original_venue"] == record["original_venue"])
                ),
                None,
            )
        if sheet is not None:
            seg = next(
                (item for item in sheet["segments"] if item["name"] == segment), None
            )
            if seg is not None and seg["state"] in OPEN_STATES:
                seg.update(
                    {
                        "state": SEG_DONE_ORIGINAL,
                        "completed_venue": sheet["original_venue"],
                        "completed_by": lead,
                        "completed_at": record["at"],
                        "present_people": _people(
                            [*seg.get("present_people", []), *record["present_people"]]
                        ),
                        "original_site_signed": False,
                        "reconciled": True,
                        "reconcile_note": "切换前已点本段走完，接续单直接留档，未重复派发",
                    }
                )
                task = _dispatch(sheet, seg["seq"])
                if task:
                    task["state"] = "已并入原地记录"
                record["absorbed_sheet_id"] = sheet["id"]
                _log(sheet, "并入切换前完成", lead, f"{segment} 刚走完即切换")
                _sync_runway(sheet)
                return _present(sheet), (
                    f"「{segment}」已并入彩排接续单#{sheet['id']}原场地记录，内厅不再重复"
                )

    return record, f"已留在原地进度：「{segment}」由 {lead} 在原场地走完"


def _absorb_progress(sheet: dict[str, Any], values: dict[str, Any]) -> None:
    """新建接续单时，把切换前已点“本段走完”的原地记录吸收为已完成。"""
    lead = sheet["outdoor_lead"]
    with store.edit(PROGRESS_MODULE):
        rows = store.rows(PROGRESS_MODULE)
        for record in rows:
            if record.get("absorbed_sheet_id"):
                continue
            if record["outdoor_lead"] != lead:
                continue
            if record["original_venue"] and record["original_venue"] != sheet["original_venue"]:
                continue
            if record["rehearsal_date"] != sheet["rehearsal_date"]:
                continue
            seg = next(
                (item for item in sheet["segments"] if item["name"] == record["segment"]),
                None,
            )
            if seg is None or seg["state"] != SEG_PENDING:
                continue
            seg.update(
                {
                    "state": SEG_DONE_ORIGINAL,
                    "completed_venue": sheet["original_venue"],
                    "completed_by": lead,
                    "completed_at": record["at"],
                    "present_people": _people(
                        [*seg.get("present_people", []), *record["present_people"]]
                    ),
                    "original_site_signed": False,
                    "reconciled": True,
                    "reconcile_note": "切换前已点本段走完，按原场地留档",
                }
            )
            task = _dispatch(sheet, seg["seq"])
            if task:
                task["state"] = "已并入原地记录"
            record["absorbed_sheet_id"] = sheet["id"]


def _switch_key(values: dict[str, Any]) -> str:
    explicit = _text(values.get("switch_key"))
    if explicit:
        return explicit
    return "|".join(
        [
            _text(values.get("emergency_id")) or _text(values.get("应急预案")),
            _text(values.get("rehearsal_date")) or _text(values.get("彩排日期"))
            or date.today().isoformat(),
            f"{_text(values.get('original_venue')) or _text(values.get('原场地'))}"
            f"->{_text(values.get('indoor_venue')) or _text(values.get('备用内厅'))}",
            _text(values.get("runway_id")) or "-",
        ]
    )


def _dispatch_segments(sheet: dict[str, Any], at: str) -> None:
    """首次切换只派发一次内厅到位任务；每个剩余环节只有一名领场人。"""
    for seg in sheet["segments"]:
        if seg["state"] in OPEN_STATES:
            sheet["dispatches"].append(
                {
                    "seq": seg["seq"],
                    "segment": seg["name"],
                    "owner": seg["indoor_owner"],
                    "task": "接续完成",
                    "state": "待接续",
                    "at": at,
                    "confirmed_at": None,
                }
            )


def _sync_runway(sheet: dict[str, Any]) -> None:
    """把接续单作为实际彩排记录写回流程彩排模块（同一单据只更新一条）。"""
    with store.edit("runway"):
        rows = store.rows("runway")
        done = [
            seg
            for seg in sheet["segments"]
            if seg["state"] in (SEG_DONE_ORIGINAL, SEG_DONE_INDOOR)
        ]
        skipped = [seg for seg in sheet["segments"] if seg["state"] == SEG_SKIPPED]
        next_seg = next(
            (seg for seg in sheet["segments"] if seg["state"] in OPEN_STATES), None
        )
        if next_seg:
            handoff = (
                f"下一段：{next_seg['name']}（{next_seg['indoor_owner']}，"
                f"{next_seg['state']}）"
            )
        elif sheet["status"] == SHEET_CLOSED:
            handoff = "本轮雨天接续已收尾"
        else:
            handoff = "接续环节已处理完毕，等待原场地收尾签字"
        participants = _people(
            [sheet["indoor_lead"], *sheet["present_people"]]
        )
        values = {
            "彩排日期": sheet["rehearsal_date"],
            "参与人员": "、".join(participants) or sheet["indoor_lead"],
            "环节时长": (
                f"实际完成 {len(done)}/{len(sheet['segments'])} 段"
                + (f"，跳过 {len(skipped)} 段" if skipped else "")
            ),
            "衔接问题": handoff,
            "登记编号": f"RUNW-CONT-{sheet['id']}",
            "负责人": sheet["indoor_lead"],
            "生效版本": "雨天接续",
            "备注说明": (
                f"雨天接续单#{sheet['id']}：{sheet['original_venue']}→"
                f"{sheet['indoor_venue']}；原场地收尾人 {sheet['outdoor_closer']}"
            ),
        }
        entry = None
        if sheet.get("continuation_runway_id"):
            entry = next(
                (row for row in rows if int(row["id"]) == int(sheet["continuation_runway_id"])),
                None,
            )
        if entry is None:
            entry = {"id": max((int(row["id"]) for row in rows), default=0) + 1}
            rows.append(entry)
        entry.update(values)
        entry["status"] = "已确认" if sheet["status"] == SHEET_CLOSED else "待确认"
        entry["pending"] = sheet["status"] != SHEET_CLOSED
        entry["abnormal"] = False
        sheet["continuation_runway_id"] = entry["id"]


def _sync_emergency(sheet: dict[str, Any], pending: bool) -> None:
    """应急方案上的本轮切换待办随接续单开关。"""
    emergency_id = sheet.get("emergency_id")
    if emergency_id in (None, ""):
        return
    try:
        key = int(emergency_id)
    except (TypeError, ValueError):
        return
    with store.edit("emergency"):
        row = store.find("emergency", key)
        if row is None:
            return
        row["pending"] = pending
        row["abnormal"] = pending
        row["关联接续单"] = (
            f"#{sheet['id']}（{SHEET_ACTIVE}）" if pending else f"#{sheet['id']}（已关闭）"
        )


def _present(sheet: dict[str, Any]) -> dict[str, Any]:
    """在原始单据上补充现场核对需要的派生信息。"""
    payload = deepcopy(sheet)
    segments = payload["segments"]
    next_seg = next((seg for seg in segments if seg["state"] in OPEN_STATES), None)
    unsigned = [
        seg
        for seg in segments
        if seg["state"] == SEG_DONE_ORIGINAL and not seg.get("original_site_signed")
    ]
    blockers: list[str] = []
    if payload["status"] != SHEET_ACTIVE:
        blockers.append("本轮切换待办已关闭")
    else:
        waiting = [seg["name"] for seg in segments if seg["state"] not in FINAL_STATES]
        if waiting:
            blockers.append("仍有未处理环节：" + "、".join(waiting))
        if unsigned:
            blockers.append(
                "原场地收尾人尚未签完：" + "、".join(seg["name"] for seg in unsigned)
            )
    signoff = {
        "closer": payload["outdoor_closer"],
        "signed": not unsigned,
        "can_sign": bool(unsigned) and payload["status"] == SHEET_ACTIVE,
        "unsigned_count": len(unsigned),
        "unsigned_segments": [seg["name"] for seg in unsigned],
        "unsigned_seq": [seg["seq"] for seg in unsigned],
    }
    summary: dict[str, int] = {}
    for seg in segments:
        summary[seg["state"]] = summary.get(seg["state"], 0) + 1
    payload["next_segment"] = deepcopy(next_seg)
    payload["next_indoor_segment"] = deepcopy(next_seg)
    payload["original_signoff"] = signoff
    payload["segment_summary"] = summary
    payload["can_close"] = payload["status"] == SHEET_ACTIVE and not blockers
    payload["close_blockers"] = blockers
    payload["active"] = payload["status"] == SHEET_ACTIVE
    payload["todo_pending"] = payload["status"] == SHEET_ACTIVE
    payload["report_count"] = len(payload["reports"])
    payload["dispatched_count"] = len(payload["dispatches"])
    return payload


def list_sheets(
    *,
    active: bool | None = None,
    status: str | None = None,
    emergency_id: int | None = None,
    page: int = 1,
    size: int = 100,
) -> tuple[list[dict[str, Any]], int]:
    rows = sorted(
        (deepcopy(row) for row in store.rows(MODULE)),
        key=lambda row: int(row["id"]),
        reverse=True,
    )
    if active is True:
        rows = [row for row in rows if row["status"] == SHEET_ACTIVE]
    elif active is False:
        rows = [row for row in rows if row["status"] != SHEET_ACTIVE]
    if status:
        rows = [row for row in rows if row["status"] == status]
    if emergency_id is not None:
        rows = [row for row in rows if row.get("emergency_id") == emergency_id]
    total = len(rows)
    start = max(page - 1, 0) * size
    return [_present(row) for row in rows[start:start + size]], total


def current_sheet() -> dict[str, Any] | None:
    rows = sorted(store.rows(MODULE), key=lambda row: int(row["id"]), reverse=True)
    active = next((row for row in rows if row["status"] == SHEET_ACTIVE), None)
    return _present(active) if active else None


def get_sheet(sheet_id: int) -> dict[str, Any] | None:
    row = store.find(MODULE, sheet_id)
    return _present(row) if row else None


def checkup(sheet_id: int, operator: str = "") -> dict[str, Any] | None:
    """切换后的现场核对：内厅下一段、原场地收尾能否签完、能否关闭待办。"""
    sheet = get_sheet(sheet_id)
    if sheet is None:
        return None
    operator = _text(operator)
    next_seg = sheet["next_indoor_segment"]
    next_info = None
    if next_seg:
        owner = next_seg["indoor_owner"]
        next_info = {
            "seq": next_seg["seq"],
            "name": next_seg["name"],
            "state": next_seg["state"],
            "owner": owner,
            "can_confirm": bool(owner) and (not operator or operator == owner),
            "confirmed_by": operator if operator and operator == owner else None,
        }
    signoff = sheet["original_signoff"]
    return {
        "sheet_id": sheet["id"],
        "status": sheet["status"],
        "next_indoor_segment": next_info,
        "original_signoff": {
            **signoff,
            "can_sign": signoff["can_sign"]
            and (not operator or operator == sheet["outdoor_closer"]),
        },
        "can_close": sheet["can_close"],
        "close_blockers": sheet["close_blockers"],
        "continuation_runway_id": sheet.get("continuation_runway_id"),
    }


def _build_segments(
    values: dict[str, Any],
    completed_markers: list[str],
) -> list[dict[str, Any]]:
    source = _segment_list(values.get("segments")) or _fallback_segments()
    default_indoor = _text(values.get("indoor_lead"))
    stamp = _now()
    segments: list[dict[str, Any]] = []
    for index, item in enumerate(source):
        seq = index + 1
        name = item["name"]
        done = str(seq) in completed_markers or name in completed_markers
        segments.append(
            {
                "seq": seq,
                "name": name,
                "state": SEG_DONE_ORIGINAL if done else SEG_PENDING,
                "outdoor_owner": _text(values.get("outdoor_lead")),
                "indoor_owner": item.get("owner") or default_indoor,
                "completed_venue": _text(values.get("original_venue")) if done else None,
                "completed_by": _text(values.get("outdoor_lead")) if done else None,
                "completed_at": stamp if done else None,
                "present_people": _people(values.get("present_people")) if done else [],
                "original_site_signed": False,
                "signed_by": None,
                "signed_at": None,
                "indoor_confirmed_at": None,
                "planned_by": None,
                "planned_at": None,
                "plan_note": None,
                "reconciled": False,
                "reconcile_note": None,
            }
        )
    return segments


def start_switch(values: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
    """上报雨天切换。同一次切换重复上报只追加记录，不新建接续单。"""
    values = _normalize_start(values)
    required = ["original_venue", "indoor_venue", "outdoor_lead", "indoor_lead", "director"]
    missing = [field for field in required if not _text(values.get(field))]
    if missing:
        return None, f"缺少切换信息：{'、'.join(missing)}"

    key = _switch_key(values)
    with store.edit(MODULE):
        rows = store.rows(MODULE)
        existing = next((row for row in rows if row["switch_key"] == key), None)
        done_markers = _markers(values.get("completed_segments"))
        current = _text(values.get("current_segment"))
        if current and values.get("current_completed"):
            done_markers.append(current)

        if existing is not None:
            # 重复上报：只记录一次“收到”，绝不重新派发内厅到位任务。
            existing["reports"].append(
                {
                    "at": _now(),
                    "by": _text(values.get("reporter"))
                    or _text(values.get("director")),
                    "note": _text(values.get("remark")) or "预案重复上报",
                    "duplicate": True,
                }
            )
            if existing["status"] == SHEET_ACTIVE:
                _reconcile_reported_completions(existing, values, done_markers)
                _sync_runway(existing)
            _log(
                existing,
                "重复上报预案",
                _text(values.get("director")),
                "并入已有接续单，未重新派发到位任务",
            )
            return _present(existing), (
                f"同一次雨天切换已并入彩排接续单#{existing['id']}，"
                "重复上报未重复派发到位任务"
            )

        now = _now()
        sheet = {
            "id": max((int(row["id"]) for row in rows), default=0) + 1,
            "status": SHEET_ACTIVE,
            "switch_key": key,
            "emergency_id": values.get("emergency_id"),
            "emergency_plan": _text(values.get("plan") or values.get("预案"))
            or f"预案{_text(values.get('emergency_id')) or ''}".strip(),
            "contact": _text(values.get("contact")),
            "rehearsal_date": _text(values.get("rehearsal_date"))
            or date.today().isoformat(),
            "original_venue": _text(values.get("original_venue")),
            "indoor_venue": _text(values.get("indoor_venue")),
            "outdoor_lead": _text(values.get("outdoor_lead")),
            "indoor_lead": _text(values.get("indoor_lead")),
            "director": _text(values.get("director")),
            "outdoor_closer": _text(values.get("outdoor_closer"))
            or _text(values.get("outdoor_lead")),
            "runway_id": values.get("runway_id"),
            "present_people": _people(values.get("present_people")),
            "segments": [],
            "dispatches": [],
            "reports": [
                {
                    "at": now,
                    "by": _text(values.get("reporter"))
                    or _text(values.get("director")),
                    "note": _text(values.get("remark")),
                    "duplicate": False,
                }
            ],
            "created_at": now,
            "closed_at": None,
            "closed_by": None,
            "continuation_runway_id": None,
            "log": [],
        }
        sheet["segments"] = _build_segments(values, done_markers)
        _absorb_progress(sheet, values)
        _dispatch_segments(sheet, now)
        rows.append(sheet)
        _log(
            sheet,
            "启动备用场地",
            _text(values.get("director")),
            f"{sheet['original_venue']}→{sheet['indoor_venue']}，"
            f"派发 {len(sheet['dispatches'])} 个接续任务",
        )
        _sync_emergency(sheet, True)
        _sync_runway(sheet)
        return _present(sheet), (
            f"已启动备用场地并生成彩排接续单#{sheet['id']}，"
            f"派发 {len(sheet['dispatches'])} 个接续任务"
        )


def _reconcile_reported_completions(
    sheet: dict[str, Any], values: dict[str, Any], done_markers: list[str]
) -> None:
    """重复上报里若补带了“已走完”，只补原地记录，不重新派发。"""
    people = _people(values.get("present_people"))
    for marker in done_markers:
        seg = next(
            (
                item
                for item in sheet["segments"]
                if str(item["seq"]) == marker or item["name"] == marker
            ),
            None,
        )
        if seg is None or seg["state"] not in OPEN_STATES:
            continue
        seg.update(
            {
                "state": SEG_DONE_ORIGINAL,
                "completed_venue": sheet["original_venue"],
                "completed_by": sheet["outdoor_lead"],
                "completed_at": _now(),
                "present_people": _people(
                    [*seg.get("present_people", []), *people]
                ),
                "original_site_signed": False,
                "reconciled": True,
                "reconcile_note": "重复上报补记原地完成，未重新派发内厅任务",
            }
        )
        task = _dispatch(sheet, seg["seq"])
        if task:
            task["state"] = "已并入原地记录"
        sheet["present_people"] = _people([*sheet["present_people"], *people])


def _require_active(sheet: dict[str, Any]) -> str | None:
    if sheet["status"] != SHEET_ACTIVE:
        return "本轮切换待办已关闭，不能再变更接续单"
    return None


def complete_original(
    sheet_id: int,
    seq: int,
    *,
    operator: str,
    people: Any = None,
    at: str | None = None,
) -> tuple[dict[str, Any] | None, str]:
    """原领场人记录某环节在原场地实际走完；切换后才回传的也留档复核。"""
    operator = _text(operator)
    with store.edit(MODULE):
        sheet = store.find(MODULE, sheet_id)
        if sheet is None:
            return None, f"彩排接续单 {sheet_id} 不存在"
        closed = _require_active(sheet)
        if closed:
            return None, closed
        seg = _segment(sheet, seq)
        if seg is None:
            return None, f"接续单中没有第 {seq} 段环节"
        if not operator:
            return None, f"需要原领场人 {sheet['outdoor_lead']} 操作"
        if operator != sheet["outdoor_lead"]:
            return None, (
                f"只有原领场人 {sheet['outdoor_lead']} 可以记录原地完成，"
                f"{operator} 无权操作"
            )
        if seg["state"] == SEG_DONE_INDOOR:
            return None, (
                f"该环节已由内厅领场 {seg['completed_by']} 确认完成，"
                "不能再按原场地补记"
            )
        if seg["state"] == SEG_SKIPPED:
            return None, f"「{seg['name']}」已由导演跳过，不能再补记原场地完成"
        if seg["state"] == SEG_DONE_ORIGINAL:
            return _present(sheet), "该环节的原地完成记录已存在，未重复登记"

        stamp = at or _now()
        arrivals = _people(people)
        was_planned = seg["state"] in OPEN_STATES
        seg.update(
            {
                "state": SEG_DONE_ORIGINAL,
                "completed_venue": sheet["original_venue"],
                "completed_by": operator,
                "completed_at": stamp,
                "present_people": _people([*seg.get("present_people", []), *arrivals]),
                "original_site_signed": False,
                "indoor_confirmed_at": None,
            }
        )
        if was_planned:
            # 切换指令之后才回传的原地完成：留档复核，同时取消内厅重复任务。
            seg["reconciled"] = True
            seg["reconcile_note"] = (
                "切换后补记原场地完成，已取消该段内厅接续任务，避免重复彩排"
            )
        task = _dispatch(sheet, seq)
        if task:
            task["state"] = "已并入原地记录"
        sheet["present_people"] = _people([*sheet["present_people"], *arrivals])
        _log(sheet, "本段走完", operator, f"{seg['name']} 在{sheet['original_venue']}完成")
        _sync_runway(sheet)
        return _present(sheet), (
            f"已记录「{seg['name']}」在原场地走完，等待原场地收尾人 "
            f"{sheet['outdoor_closer']} 签字"
        )


def plan_segment(
    sheet_id: int,
    seq: int,
    *,
    action: str,
    operator: str,
    note: str = "",
) -> tuple[dict[str, Any] | None, str]:
    """现场导演安排某剩余环节从头来或跳过。"""
    action = _text(action)
    operator = _text(operator)
    if action in RESTART_ALIASES or action in {"重做", "重新走", "重新接续"}:
        target = SEG_RESTART
        label = "从头来"
    elif action in SKIP_ALIASES or action in {"已走完", "走完跳过", "不用接续"}:
        target = SEG_SKIPPED
        label = "跳过"
    else:
        return None, "只能安排「从头来」或「跳过」"
    with store.edit(MODULE):
        sheet = store.find(MODULE, sheet_id)
        if sheet is None:
            return None, f"彩排接续单 {sheet_id} 不存在"
        closed = _require_active(sheet)
        if closed:
            return None, closed
        seg = _segment(sheet, seq)
        if seg is None:
            return None, f"接续单中没有第 {seq} 段环节"
        if not operator:
            return None, f"需要现场导演 {sheet['director']} 安排接续顺序"
        if operator != sheet["director"]:
            return None, f"只有现场导演 {sheet['director']} 可以安排接续顺序"
        if seg["state"] in (SEG_DONE_ORIGINAL, SEG_DONE_INDOOR):
            return None, f"「{seg['name']}」已有完成记录，不能重新安排"
        if seg["state"] == SEG_SKIPPED and target == SEG_RESTART:
            return None, f"「{seg['name']}」已跳过，不能再改为从头来"
        if seg["state"] == target:
            return _present(sheet), f"「{seg['name']}」已经是{label}，未重复安排"
        seg["state"] = target
        seg["planned_by"] = operator
        seg["planned_at"] = _now()
        seg["plan_note"] = note or (
            "导演安排从头再来" if target == SEG_RESTART else "导演确认已走完，跳过"
        )
        task = _dispatch(sheet, seq)
        if task:
            task["state"] = "待重做" if target == SEG_RESTART else "已跳过"
        _log(sheet, f"安排{label}", operator, seg["name"])
        _sync_runway(sheet)
        return _present(sheet), f"已安排「{seg['name']}」{label}"


def assign_indoor_owner(
    sheet_id: int,
    seq: int,
    *,
    owner: str,
    operator: str,
) -> tuple[dict[str, Any] | None, str]:
    """为某个剩余环节指定唯一的内厅领场人。"""
    owner = _text(owner)
    operator = _text(operator)
    with store.edit(MODULE):
        sheet = store.find(MODULE, sheet_id)
        if sheet is None:
            return None, f"彩排接续单 {sheet_id} 不存在"
        closed = _require_active(sheet)
        if closed:
            return None, closed
        seg = _segment(sheet, seq)
        if seg is None:
            return None, f"接续单中没有第 {seq} 段环节"
        if operator and operator != sheet["director"]:
            return None, f"只有现场导演 {sheet['director']} 可以指派内厅领场"
        if not owner:
            return None, "需要指定一名内厅领场人"
        if seg["state"] in (SEG_DONE_ORIGINAL, SEG_DONE_INDOOR):
            return None, f"「{seg['name']}」已完成，不能再更换领场人"
        seg["indoor_owner"] = owner
        task = _dispatch(sheet, seq)
        if task:
            task["owner"] = owner
        _log(sheet, "指派内厅领场", operator or sheet["director"], f"{seg['name']}→{owner}")
        return _present(sheet), f"「{seg['name']}」由内厅领场 {owner} 唯一负责"


def confirm_indoor(
    sheet_id: int,
    seq: int,
    *,
    operator: str,
    people: Any = None,
    at: str | None = None,
) -> tuple[dict[str, Any] | None, str]:
    """内厅领场确认某剩余环节在备用场地完成；每段只允许指派的领场人确认。"""
    operator = _text(operator)
    with store.edit(MODULE):
        sheet = store.find(MODULE, sheet_id)
        if sheet is None:
            return None, f"彩排接续单 {sheet_id} 不存在"
        closed = _require_active(sheet)
        if closed:
            return None, closed
        seg = _segment(sheet, seq)
        if seg is None:
            return None, f"接续单中没有第 {seq} 段环节"
        if not operator:
            return None, f"需要内厅领场 {seg.get('indoor_owner')} 确认完成"
        owner = seg.get("indoor_owner")
        if not owner:
            return None, f"「{seg['name']}」未指派内厅领场，不能确认"
        if operator != owner:
            return None, (
                f"只有内厅领场 {owner} 可以确认「{seg['name']}」完成，"
                f"{operator} 无权操作"
            )
        if seg["state"] == SEG_DONE_ORIGINAL:
            return None, f"「{seg['name']}」已在原场地完成，内厅无需重复确认"
        if seg["state"] == SEG_SKIPPED:
            return None, f"「{seg['name']}」已由导演跳过，无需确认"
        if seg["state"] == SEG_DONE_INDOOR:
            return _present(sheet), f"「{seg['name']}」已由 {seg['completed_by']} 确认完成"
        if seg["state"] not in OPEN_STATES:
            return None, f"「{seg['name']}」当前状态为{seg['state']}，不能确认"
        stamp = at or _now()
        arrivals = _people(people)
        seg.update(
            {
                "state": SEG_DONE_INDOOR,
                "completed_venue": sheet["indoor_venue"],
                "completed_by": operator,
                "completed_at": stamp,
                "indoor_confirmed_at": stamp,
                "present_people": _people([*seg.get("present_people", []), *arrivals]),
            }
        )
        task = _dispatch(sheet, seq)
        if task:
            task["state"] = "已确认"
            task["confirmed_at"] = stamp
        sheet["present_people"] = _people([*sheet["present_people"], *arrivals])
        _log(sheet, "接续完成", operator, f"{seg['name']} 在{sheet['indoor_venue']}完成")
        _sync_runway(sheet)
        return _present(sheet), (
            f"已记录「{seg['name']}」在{sheet['indoor_venue']}由 {operator} 接续完成"
        )


def sign_original(
    sheet_id: int,
    seq: int | None,
    *,
    operator: str,
) -> tuple[dict[str, Any] | None, str]:
    """原场地收尾人签字；seq 为空时一次签完所有原场地记录。"""
    operator = _text(operator)
    with store.edit(MODULE):
        sheet = store.find(MODULE, sheet_id)
        if sheet is None:
            return None, f"彩排接续单 {sheet_id} 不存在"
        if operator != sheet["outdoor_closer"]:
            return None, f"只有原场地收尾人 {sheet['outdoor_closer']} 可以签字"
        targets = [
            seg
            for seg in sheet["segments"]
            if seg["state"] == SEG_DONE_ORIGINAL
            and (seq is None or int(seg["seq"]) == int(seq))
        ]
        if seq is not None and not targets:
            seg = _segment(sheet, seq)
            if seg is None:
                return None, f"接续单中没有第 {seq} 段环节"
            if seg["state"] == SEG_DONE_INDOOR:
                return None, f"「{seg['name']}」由内厅完成，不属原场地收尾范围"
            return None, f"「{seg['name']}」尚未在原场地完成，不能签字"
        unsigned = [seg for seg in targets if not seg.get("original_site_signed")]
        if not unsigned:
            return _present(sheet), "原场地收尾记录已签完，未重复签字"
        stamp = _now()
        for seg in unsigned:
            seg["original_site_signed"] = True
            seg["signed_by"] = operator
            seg["signed_at"] = stamp
        _log(
            sheet,
            "原场地收尾签字",
            operator,
            "、".join(seg["name"] for seg in unsigned),
        )
        return _present(sheet), f"原场地收尾人已签完 {len(unsigned)} 段记录"


def close_switch(
    sheet_id: int,
    *,
    operator: str = "",
) -> tuple[dict[str, Any] | None, str]:
    """关闭本轮切换在应急页上的待办。"""
    operator = _text(operator)
    with store.edit(MODULE):
        sheet = store.find(MODULE, sheet_id)
        if sheet is None:
            return None, f"彩排接续单 {sheet_id} 不存在"
        if sheet["status"] == SHEET_CLOSED:
            return _present(sheet), "本轮切换待办已关闭，未重复关闭"
        allowed = {sheet["director"], sheet.get("contact") or ""}
        if operator and operator not in allowed:
            return None, (
                f"只有现场导演 {sheet['director']}"
                + (f" 或预案联系人 {sheet['contact']}" if sheet.get("contact") else "")
                + " 可以关闭本轮切换待办"
            )
        present = _present(sheet)
        if not present["can_close"]:
            return None, "暂不能关闭：" + "；".join(present["close_blockers"])
        stamp = _now()
        sheet["status"] = SHEET_CLOSED
        sheet["closed_at"] = stamp
        sheet["closed_by"] = operator or sheet["director"]
        _log(sheet, "关闭切换待办", operator or sheet["director"], "本轮雨天接续完成")
        _sync_emergency(sheet, False)
        _sync_runway(sheet)
        return _present(sheet), "本轮雨天切换待办已关闭"


def report_switch_again(sheet_id: int) -> tuple[dict[str, Any] | None, str]:
    """按已有接续单重复上报一次预案，用于验证不重复派发。"""
    sheet = store.find(MODULE, sheet_id)
    if sheet is None:
        return None, f"彩排接续单 {sheet_id} 不存在"
    values = {
        "switch_key": sheet["switch_key"],
        "emergency_id": sheet.get("emergency_id"),
        "plan": sheet.get("emergency_plan"),
        "contact": sheet.get("contact"),
        "rehearsal_date": sheet["rehearsal_date"],
        "original_venue": sheet["original_venue"],
        "indoor_venue": sheet["indoor_venue"],
        "outdoor_lead": sheet["outdoor_lead"],
        "indoor_lead": sheet["indoor_lead"],
        "director": sheet["director"],
        "outdoor_closer": sheet["outdoor_closer"],
        "runway_id": sheet.get("runway_id"),
        "present_people": sheet["present_people"],
        "segments": [seg["name"] for seg in sheet["segments"]],
        "reporter": sheet["director"],
        "remark": "应急页再次上报避雨预案",
    }
    return start_switch(values)
