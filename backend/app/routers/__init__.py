"""业务路由汇总：通用资源路由按模块分派，彩排接续单另有一套现场动作路由。

接续单路由必须先注册：``/api/{module}`` 会匹配 ``/api/continuation``，
若资源路由在前，接续单接口会被当作未知业务模块返回 404。
"""
from __future__ import annotations

from app.routers import continuation, resource

ROUTERS = [continuation, resource]
