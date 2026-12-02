"""通用接口契约；模块字段由领域服务持有，不再为每个模块复制一份模型类。"""
from __future__ import annotations

from typing import Any, Generic, TypeVar

from pydantic import BaseModel, Field

T = TypeVar("T")


class PageResult(BaseModel, Generic[T]):
    items: list[T]
    total: int
    page: int = 1
    size: int = 20


class ActionResult(BaseModel):
    ok: bool
    message: str
    entry: dict[str, Any] | None = None


class EntryPayload(BaseModel):
    values: dict[str, Any] = Field(default_factory=dict)
    remark: str | None = None


class ActionPayload(BaseModel):
    action: str
    remark: str | None = None


class ContinuationStartPayload(BaseModel):
    """切换上报同时兼容 ``{"values": {...}}`` 与平铺字段两种写法。"""

    values: dict[str, Any] = Field(default_factory=dict)
    model_config = {"extra": "allow"}


class ContinuationActionPayload(BaseModel):
    """彩排接续单上的现场动作；操作人必填，其余按动作取用。"""

    action: str
    operator: str = ""
    seq: int | None = None
    segment: str | None = None
    people: str | list[str] | None = None
    note: str | None = None
    owner: str | None = None
    at: str | None = None
    model_config = {"extra": "allow"}
