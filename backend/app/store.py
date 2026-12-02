"""Durable module records; a write transaction holds its snapshot through validation.

一次业务动作可能同时改动多个模块（例如雨天切换会同时写应急记录、彩排记录和
接续单）。`edit` 支持嵌套：外层事务持有连接，内层模块加入同一快照，一起提交。
"""

from contextlib import closing, contextmanager
from contextvars import ContextVar
import json
import os
from pathlib import Path
import sqlite3
import threading

from app.seed import SEED_ROWS


class Store:
    # 不对外暴露为业务模块的内部工作区。雨天接续单需要跨多次上报保存状态，
    # 但它不是工作台导航里的第 19 个模块。
    INTERNAL_MODULES = ("rain_continuation", "rain_continuation_progress")

    def __init__(self):
        self.path = Path(os.environ.get("WORKBENCH_DB", "runtime/workbench.sqlite3"))
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.active = ContextVar("workbench_transaction", default=None)
        # 同一进程内串行化“读-改-写”，避免两个请求同时开出嵌套事务。
        self.lock = threading.RLock()
        with closing(self.connect()) as db, db:
            db.execute(
                "CREATE TABLE IF NOT EXISTS modules (name TEXT PRIMARY KEY, records TEXT NOT NULL)"
            )
            db.executemany(
                "INSERT OR IGNORE INTO modules VALUES (?,?)",
                [
                    (name, json.dumps(rows, ensure_ascii=False))
                    for name, rows in SEED_ROWS.items()
                ],
            )
            db.executemany(
                "INSERT OR IGNORE INTO modules VALUES (?,?)",
                [(name, "[]") for name in self.INTERNAL_MODULES],
            )

    def connect(self):
        return sqlite3.connect(self.path, timeout=10)

    @contextmanager
    def edit(self, module):
        """在写入事务里编辑模块；嵌套编辑共享同一个连接和提交点。"""
        with self.lock:
            active = self.active.get()
            if active is not None:
                db, records = active
                if module not in records:
                    records[module] = self.read(db, module)
                # 内层不再单独提交，由最外层统一写回。
                yield
                return
            with closing(self.connect()) as db, db:
                db.execute("BEGIN IMMEDIATE")
                records = {module: self.read(db, module)}
                token = self.active.set((db, records))
                try:
                    yield
                    for name, rows in records.items():
                        db.execute(
                            "UPDATE modules SET records=? WHERE name=?",
                            (json.dumps(rows, ensure_ascii=False), name),
                        )
                finally:
                    self.active.reset(token)

    @staticmethod
    def read(db, module):
        row = db.execute(
            "SELECT records FROM modules WHERE name=?", (module,)
        ).fetchone()
        return json.loads(row[0]) if row else []

    def module_names(self):
        return sorted(SEED_ROWS)

    def rows(self, module):
        active = self.active.get()
        if active:
            db, records = active
            if module in records:
                return records[module]
            return self.read(db, module)
        with closing(self.connect()) as db:
            return self.read(db, module)

    def find(self, module, entry_id):
        return next((row for row in self.rows(module) if row["id"] == entry_id), None)

    def overview(self):
        with closing(self.connect()) as db:
            modules = []
            excluded = set(self.INTERNAL_MODULES)
            for key, encoded in db.execute(
                "SELECT name, records FROM modules ORDER BY name"
            ):
                if key in excluded:
                    continue
                rows = json.loads(encoded)
                modules.append(
                    dict(
                        name=key,
                        created=len(rows),
                        pending=sum(bool(r.get("pending")) for r in rows),
                        abnormal=sum(bool(r.get("abnormal")) for r in rows),
                    )
                )
        cards = [{"label": "业务模块", "value": len(modules)}]
        for field, label in [
            ("created", "记录总数"),
            ("pending", "待处理"),
            ("abnormal", "异常量"),
        ]:
            cards.append({"label": label, "value": sum(row[field] for row in modules)})
        return {"cards": cards, "modules": modules}


store = Store()
