import copy
import csv
import io
import unittest

from ranklens.engine import analyze_request
from ranklens.exporter import (
    CSV_COLUMNS,
    build_exports,
    export_plan_csv,
    export_plan_markdown,
    export_report_markdown,
    export_summary_text,
)


class ExportTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = analyze_request({"mode": "demo"})

    def test_plan_csv_has_bom_stable_header_and_one_row_per_task(self):
        text = self.report["exports"]["plan_csv"]
        self.assertTrue(text.startswith("\ufeff"))
        self.assertIn("\r\n", text)
        rows = list(csv.reader(io.StringIO(text.lstrip("\ufeff"), newline="")))
        self.assertEqual(rows[0], CSV_COLUMNS)
        self.assertEqual(len(rows), self.report["plan"]["task_count"] + 1)
        self.assertTrue(all(len(row) == len(CSV_COLUMNS) for row in rows))
        tasks = self.report["plan"]["tasks"]
        for row, task in zip(rows[1:], tasks):
            record = dict(zip(CSV_COLUMNS, row))
            self.assertEqual(record["任务ID"], task["id"])
            self.assertEqual(record["周次"], task["week_label"])
            self.assertEqual(record["天数"], task["day_label"])
            self.assertEqual(record["主题"], task["week_theme"])
            self.assertEqual(record["优先级"], task["priority"])
            self.assertEqual(record["任务"], task["title"])
            self.assertEqual(record["具体做法"], task["detail"])
            self.assertEqual(record["验收标准"], task["acceptance"])
            self.assertEqual(record["建议负责人"], task["owner"])
            self.assertEqual(record["预计分钟"], str(task["estimated_minutes"]))
            self.assertEqual(record["关联审计项"], task["related_check"] or "")
            self.assertEqual(record["证据/备注"], task["evidence_note"] or "")
            self.assertTrue(record["建议负责人"].startswith("【待指定】"))
        self.assertEqual({dict(zip(CSV_COLUMNS, row))["周次"] for row in rows[1:]}, {"第 1 周", "第 2 周", "第 3 周", "第 4 周"})

    def test_csv_escapes_formula_like_first_characters(self):
        changed = copy.deepcopy(self.report)
        changed["plan"]["tasks"][0]["title"] = '=HYPERLINK("https://example.invalid","x")'
        changed["plan"]["tasks"][0]["detail"] = "+1+1"
        rows = list(csv.reader(io.StringIO(export_plan_csv(changed).lstrip("\ufeff"), newline="")))
        record = dict(zip(CSV_COLUMNS, rows[1]))
        self.assertTrue(record["任务"].startswith("'=HYPERLINK"))
        self.assertTrue(record["具体做法"].startswith("'+1+1"))

    def test_markdown_report_contains_all_sections_brief_plan_and_limits(self):
        md = self.report["exports"]["report_markdown"]
        for marker in (
            "# RankLens 内容审计报告",
            "## 一、总览",
            "## 二、优先修复（P0 → P1 → P2）",
            "## 三、内容简报",
            "## 四、审计检查明细",
            "## 五、30 天行动计划",
            "## 六、口径与限制",
            "95 / 100（A · 优秀）",
            "B2B 内容营销完整指南",
            "### 分类得分",
            "### 关键词覆盖",
            "不执行 JavaScript",
            "不是 Google/Bing 官方诊断",
            "【待指定】",
            "```json",
            "W4-05",
        ):
            self.assertIn(marker, md, marker)
        plan_md = self.report["exports"]["plan_markdown"]
        self.assertTrue(plan_md.startswith("# RankLens 30 天行动计划"))
        self.assertNotIn("## 五、30 天行动计划", plan_md)
        self.assertIn("### 第 1 周", plan_md)
        self.assertIn("### 第 4 周", plan_md)
        self.assertIn("W4-05", plan_md)
        self.assertIn("【待指定】", plan_md)
        self.assertIn("不是排名", plan_md)
        summary = self.report["exports"]["summary_text"]
        self.assertIn("综合得分：95 / 100（A · 优秀）", summary)
        self.assertIn("P0 × 0｜P1 × 0｜P2 × 3", summary)
        self.assertIn("分类得分：", summary)
        self.assertIn("不是排名承诺", summary)
        self.assertIn("最优先的修复：", summary)

    def test_exports_are_deterministic_and_rebuild_matches_report(self):
        report = copy.deepcopy(self.report)
        # Rebuild from scratch after removing the cache to prove no hidden state.
        del report["exports"]
        rebuilt = build_exports(report)
        self.assertEqual(rebuilt, self.report["exports"])
        for name, value in rebuilt.items():
            self.assertIsInstance(value, str, name)
            self.assertGreater(len(value), 100, name)
        self.assertEqual(export_report_markdown(self.report), rebuilt["report_markdown"])
        self.assertEqual(export_plan_markdown(self.report), rebuilt["plan_markdown"])
        self.assertEqual(export_plan_csv(self.report), rebuilt["plan_csv"])
        self.assertEqual(export_summary_text(self.report), rebuilt["summary_text"])
        self.assertTrue(rebuilt["report_markdown"].endswith("\n"))
        self.assertTrue(rebuilt["plan_markdown"].endswith("\n"))
        self.assertTrue(rebuilt["plan_csv"].endswith("\r\n"))


if __name__ == "__main__":
    unittest.main()
