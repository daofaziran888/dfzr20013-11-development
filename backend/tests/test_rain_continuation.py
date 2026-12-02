"""雨天彩排接续单的领域规则测试。

运行：cd backend && .venv/bin/python -m unittest discover -s tests -v
"""
from __future__ import annotations

import os
import sys
import tempfile
import unittest
from pathlib import Path

BACKEND = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND))
os.environ.setdefault("WORKBENCH_DB", tempfile.mktemp(suffix=".sqlite3"))

from app.services import rain_continuation as flow  # noqa: E402
from app.store import store  # noqa: E402


def base_report(**overrides):
    values = {
        "emergency_id": 2,
        "plan": "避雨预案",
        "contact": "赵敏",
        "rehearsal_date": "2026-12-02",
        "original_venue": "室外草坪",
        "indoor_venue": "内厅",
        "outdoor_lead": "老周",
        "indoor_lead": "小林",
        "director": "王导",
        "outdoor_closer": "老陈",
        "present_people": "老周、小林、王导",
        "segments": [
            {"name": "开场", "owner": "小林"},
            {"name": "新人入场", "owner": "小陈"},
            {"name": "仪式环节", "owner": "小吴"},
            {"name": "合影", "owner": "小郑"},
            {"name": "退场", "owner": "小冯"},
        ],
        "completed_segments": ["开场"],
    }
    values.update(overrides)
    return values


class RainContinuationTest(unittest.TestCase):
    def setUp(self):
        store.path = Path(tempfile.mktemp(suffix=".sqlite3"))
        store.path.parent.mkdir(parents=True, exist_ok=True)
        import sqlite3

        with sqlite3.connect(store.path) as db:
            db.execute(
                "CREATE TABLE modules (name TEXT PRIMARY KEY, records TEXT NOT NULL)"
            )
            db.executemany(
                "INSERT INTO modules VALUES (?,?)",
                [(name, "[]") for name in store.module_names()],
            )
            db.executemany(
                "INSERT INTO modules VALUES (?,?)",
                [(name, "[]") for name in store.INTERNAL_MODULES],
            )
        # 放一条应急预案，验证待办开关。
        self._seed_emergency()

    def _seed_emergency(self):
        from app.store import store as instance
        import json

        with instance.connect() as db:
            rows = store.rows("emergency")
            rows.append(
                {
                    "id": 2,
                    "status": "待确认",
                    "pending": True,
                    "abnormal": True,
                    "风险场景": "户外仪式遇雨",
                    "备选方案": "切换到内厅",
                    "联系人": "赵敏",
                }
            )
            db.execute(
                "UPDATE modules SET records=? WHERE name='emergency'",
                (json.dumps(rows, ensure_ascii=False),),
            )

    def test_repeat_report_creates_one_sheet_and_one_dispatch_set(self):
        sheet, _ = flow.start_switch(base_report())
        self.assertIsNotNone(sheet)
        first_dispatches = sheet["dispatched_count"]

        again, message = flow.start_switch(base_report())
        self.assertEqual(again["id"], sheet["id"])
        self.assertEqual(again["report_count"], 2)
        self.assertEqual(again["dispatched_count"], first_dispatches)
        self.assertIn("未重复派发", message)

        sheets, total = flow.list_sheets(active=True)
        self.assertEqual(total, 1)

    def test_completed_segments_keep_original_venue_and_present_people(self):
        sheet, _ = flow.start_switch(base_report())
        first = sheet["segments"][0]
        self.assertEqual(first["state"], "已完成")
        self.assertEqual(first["completed_venue"], "室外草坪")
        self.assertEqual(first["completed_by"], "老周")
        self.assertIn("小林", first["present_people"])
        self.assertFalse(first["original_site_signed"])

        later = [seg for seg in sheet["segments"] if seg["state"] == "待接续"]
        self.assertEqual([seg["name"] for seg in later], ["新人入场", "仪式环节", "合影", "退场"])

    def test_late_original_completion_after_switch_is_reconciled_not_repeated(self):
        sheet, _ = flow.start_switch(base_report())
        sheet, message = flow.complete_original(sheet["id"], 2, operator="老周")
        seg = sheet["segments"][1]
        self.assertEqual(seg["state"], "已完成")
        self.assertTrue(seg["reconciled"])
        self.assertEqual(seg["completed_venue"], "室外草坪")
        task = next(item for item in sheet["dispatches"] if item["seq"] == 2)
        self.assertEqual(task["state"], "已并入原地记录")
        self.assertIn("签字", message)
        # 内厅不能再把这一段做一遍。
        rejected, _ = flow.confirm_indoor(sheet["id"], 2, operator="小陈")
        self.assertIsNone(rejected)

    def test_single_indoor_owner_per_segment(self):
        sheet, _ = flow.start_switch(base_report())
        rejected, message = flow.confirm_indoor(sheet["id"], 3, operator="小陈")
        self.assertIsNone(rejected)
        self.assertIn("小吴", message)
        done, _ = flow.confirm_indoor(sheet["id"], 3, operator="小吴")
        self.assertEqual(done["segments"][2]["state"], "接续完成")

    def test_director_orders_restart_or_skip_only(self):
        sheet, _ = flow.start_switch(base_report())
        ignored, message = flow.plan_segment(
            sheet["id"], 3, action="从头来", operator="老周"
        )
        self.assertIsNone(ignored)
        self.assertIn("现场导演", message)
        skipped, _ = flow.plan_segment(sheet["id"], 4, action="跳过", operator="王导")
        self.assertEqual(skipped["segments"][3]["state"], "已跳过")
        restarted, _ = flow.plan_segment(sheet["id"], 5, action="从头来", operator="王导")
        self.assertEqual(restarted["segments"][4]["state"], "从头来")

    def test_close_requires_all_segments_and_original_signoff(self):
        sheet, _ = flow.start_switch(base_report())
        rejected, message = flow.close_switch(sheet["id"], operator="王导")
        self.assertIsNone(rejected)
        self.assertIn("未处理环节", message)

        flow.confirm_indoor(sheet["id"], 2, operator="小陈")
        flow.confirm_indoor(sheet["id"], 3, operator="小吴")
        flow.plan_segment(sheet["id"], 4, action="跳过", operator="王导")
        flow.confirm_indoor(sheet["id"], 5, operator="小冯")
        rejected, message = flow.close_switch(sheet["id"], operator="王导")
        self.assertIsNone(rejected)
        self.assertIn("原场地收尾", message)

        signed, _ = flow.sign_original(sheet["id"], None, operator="老陈")
        self.assertTrue(signed["original_signoff"]["signed"])
        closed, _ = flow.close_switch(sheet["id"], operator="王导")
        self.assertEqual(closed["status"], "已关闭")
        self.assertIsNone(closed["next_segment"])
        self.assertFalse(store.find("emergency", 2)["pending"])

    def test_original_click_before_switch_is_not_dispatched_indoors(self):
        # 室外领场刚点“本段走完”，切换指令才到；此时接续单还没生成。
        record, message = flow.mark_original_done(
            {
                "emergency_id": 2,
                "rehearsal_date": "2026-12-02",
                "original_venue": "室外草坪",
                "outdoor_lead": "老周",
                "present_people": "老周、小林",
                "segment": "新人入场",
            }
        )
        self.assertIsNotNone(record)
        self.assertIn("原地进度", message)

        sheet, _ = flow.start_switch(base_report())
        seg = next(item for item in sheet["segments"] if item["name"] == "新人入场")
        self.assertEqual(seg["state"], "已完成")
        self.assertEqual(seg["completed_venue"], "室外草坪")
        self.assertTrue(seg["reconciled"])
        self.assertNotIn(2, [item["seq"] for item in sheet["dispatches"]])
        self.assertEqual(sheet["segment_summary"].get("待接续"), 3)

    def test_progress_record_after_sheet_exists_merges_into_it(self):
        sheet, _ = flow.start_switch(base_report())
        merged, message = flow.mark_original_done(
            {
                "switch_key": sheet["switch_key"],
                "original_venue": "室外草坪",
                "outdoor_lead": "老周",
                "segment": "新人入场",
            }
        )
        self.assertEqual(merged["id"], sheet["id"])
        self.assertIn("不再重复", message)
        self.assertEqual(merged["segments"][1]["state"], "已完成")

    def test_checkup_reports_next_indoor_segment_and_signoff(self):
        sheet, _ = flow.start_switch(base_report())
        result = flow.checkup(sheet["id"])
        self.assertEqual(result["next_indoor_segment"]["name"], "新人入场")
        self.assertEqual(result["next_indoor_segment"]["owner"], "小陈")
        self.assertFalse(result["can_close"])
        self.assertEqual(
            result["original_signoff"]["unsigned_segments"], ["开场"]
        )
        self.assertTrue(result["original_signoff"]["can_sign"])

        by_owner = flow.checkup(sheet["id"], operator="小陈")
        self.assertTrue(by_owner["next_indoor_segment"]["can_confirm"])
        self.assertFalse(by_owner["original_signoff"]["can_sign"])

        by_closer = flow.checkup(sheet["id"], operator="老陈")
        self.assertTrue(by_closer["original_signoff"]["can_sign"])
        self.assertFalse(by_closer["next_indoor_segment"]["can_confirm"])

    def test_runway_module_gets_exactly_one_continuation_record(self):
        sheet, _ = flow.start_switch(base_report())
        flow.start_switch(base_report())
        flow.confirm_indoor(sheet["id"], 2, operator="小陈")
        rows = [
            row for row in store.rows("runway")
            if str(row.get("登记编号", "")).startswith("RUNW-CONT-")
        ]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["彩排日期"], "2026-12-02")
        self.assertIn("实际完成", rows[0]["环节时长"])

    def test_internal_module_not_exposed_in_overview(self):
        flow.start_switch(base_report())
        names = [row["name"] for row in store.overview()["modules"]]
        self.assertNotIn("rain_continuation", names)

    def test_chinese_field_aliases(self):
        values = {
            "应急预案": 2,
            "彩排日期": "2026-12-02",
            "原场地": "草坪",
            "备用内厅": "内厅",
            "原领场人": "老周",
            "内厅领场": "小林",
            "现场导演": "王导",
            "原场地收尾人": "老陈",
            "正在进行的环节": "开场",
            "当前环节已走完": "是",
            "环节": "开场\n新人入场",
        }
        sheet, _ = flow.start_switch(values)
        self.assertIsNotNone(sheet)
        self.assertEqual(sheet["segments"][0]["state"], "已完成")
        self.assertEqual(sheet["segments"][1]["state"], "待接续")


if __name__ == "__main__":
    unittest.main()
