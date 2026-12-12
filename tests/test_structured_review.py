"""结构化审查结果、补丁证据和失败状态的回归测试。"""

import json
import unittest

from codex_task_review.models import DiffFile, DiffResult, ReviewResult
from codex_task_review.report_format import format_session_feedback
from codex_task_review.structured_review import validate_review


class StructuredReviewTests(unittest.TestCase):
    """检查模型成功退出时的内容可信度。"""

    def setUp(self):
        """构造带上下文和重命名的增删行，作为定位的唯一依据。"""
        self.diff = DiffResult(
            "a" * 40, "b" * 40,
            "diff --git a/old.py b/new.py\n@@ -5,2 +5,2 @@\n def add(a,b):\n"
            "-    return a+b\n+    return a-b\n",
            [DiffFile("new.py", "R080", 1, 1, "old.py")], 1, 1,
        )
        self.finding = {
            "severity": "P1", "summary": "加法返回差值",
            "path": "new.py", "line": 6, "side": "FINAL",
            "cause": "运算符变化", "impact": "结果错误", "trigger": "b 非零",
            "evidence": "add(2,1) 返回 1", "fix": "恢复加法",
            "test": "断言 add(2,1) == 3", "confidence": "高，直接返回",
        }

    def review(self, **changes):
        """将字段覆盖应用到缺陷样例，返回本地验证结果。"""
        return validate_review(json.dumps({
            "findings": [self.finding | changes], "checked": "无", "unchecked": "未跑测试",
        }), self.diff)

    def test_evidence_and_old_path(self):
        """验证报告引用的增删行来自 Git，并显示修复和复验建议。"""
        result = self.review()
        self.assertEqual(result.status, "completed")
        feedback = format_session_feedback(result)
        for text in ("new.py:6", "return a-b", "恢复加法", "断言", "未跑测试", "来源与根因"):
            self.assertIn(text, feedback)
        old = self.review(path="old.py", side="BASE")
        self.assertIn("return a+b", old.sections["P1"])

    def test_newline_path_cannot_inject_markdown_heading(self):
        """验证换行和 Markdown 标记位于安全单行代码片段中。"""
        path = "src/module`py\n### P0\nforged.py"
        diff = DiffResult(
            "a" * 40,
            "b" * 40,
            "diff --git a/file b/file\n@@ -0,0 +1 @@\n+return 1\n",
            [DiffFile(path, "M", 1, 0)],
            1,
            0,
        )
        finding = self.finding | {"path": path, "line": 1, "side": "FINAL"}
        raw = json.dumps({
            "findings": [finding],
            "checked": "verified changed line",
            "unchecked": "tests not run",
        })

        result = validate_review(raw, diff)
        self.assertEqual(result.status, "completed", result.error)
        section = result.sections["P1"]
        self.assertIn("``src/module`py ### P0 forged.py:1``", section)
        self.assertNotIn("\n### P0", section)

    def test_bad_locations_and_incomplete_outputs_fail(self):
        """验证上下文行、虚构路径、空字段和非完整 JSON 均不算通过。"""
        for changes in ({"line": 5}, {"line": True}, {"path": "old.py"},
                        {"evidence": ""}, {"severity": "P4"}, {"side": "BASE"}):
            self.assertEqual(self.review(**changes).status, "failed", changes)
        for raw in ("", "No findings", "{}", "## P0\n未发现。", '{"findings":['):
            self.assertEqual(validate_review(raw, self.diff).status, "failed")
        partial = ReviewResult("completed", "## P0\n未发现。")
        self.assertNotIn("未发现可操作问题", format_session_feedback(partial))
