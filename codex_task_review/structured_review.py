"""约束只读审查结果，并从真实补丁提取每条缺陷的定位证据。"""

from __future__ import annotations

import html
import json
import re

from .models import DiffResult, ReviewResult
from .report_format import MAX_REVIEW_OUTPUT_BYTES, SEVERITY_HEADINGS


DETAILS = {
    "cause": "来源与根因",
    "trigger": "触发条件",
    "impact": "实际影响",
    "evidence": "调用链与证据",
    "fix": "修复建议",
    "test": "回归测试",
    "confidence": "置信度与依据",
}
TEXT = {"type": "string"}
FIELDS = {
    "summary": TEXT,
    "severity": {"type": "string", "enum": SEVERITY_HEADINGS},
    "path": TEXT,
    "side": {"type": "string", "enum": ["BASE", "FINAL"]},
    "line": {"type": "integer"},
    **dict.fromkeys(DETAILS, TEXT),
}
FINDING_SCHEMA = {
    "type": "object",
    "properties": FIELDS,
    "required": list(FIELDS),
    "additionalProperties": False,
}
SCHEMA = {
    "type": "object",
    "properties": {
        "findings": {"type": "array", "items": FINDING_SCHEMA},
        "checked": TEXT,
        "unchecked": TEXT,
    },
    "required": ["findings", "checked", "unchecked"],
    "additionalProperties": False,
}
HUNK = re.compile(r"^@@ -(\d+)(?:,\d+)? \+(\d+)(?:,\d+)? @@")


def _changed_lines(diff: DiffResult) -> dict[tuple[str, str, int], str]:
    """从 Git 补丁提取以路径、版本和行号索引的增删行，保留重命名前路径。"""
    result = {}
    files = iter(diff.files)
    item = None
    in_hunk = False
    for line in diff.patch.split("\n"):
        if line.startswith("diff --git "):
            item = next(files, None)
            in_hunk = False
        elif match := HUNK.match(line):
            old, new = map(int, match.groups())
            in_hunk = True
        elif in_hunk and item:
            if line.startswith("+"):
                result[item.path, "FINAL", new] = line
                new += 1
            elif line.startswith("-"):
                result[item.old_path or item.path, "BASE", old] = line
                old += 1
            elif line.startswith(" "):
                old += 1
                new += 1
    return result


def _text(value: object, field: str) -> str:
    """返回单行非空文本，缺失必要证据时抛出 ValueError。"""
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} 必须为非空文本")
    return html.escape(" ".join(value.split()), quote=False)


def _markdown_code_span(value: str) -> str:
    """将不可信路径格式化为单行且不会打断 Markdown 的代码片段。

    Args:
        value: 需要展示的原始仓库路径和行号。

    Returns:
        折叠换行并使用安全反引号定界符包裹的单行代码片段。
    """

    normalized = " ".join(value.split())
    longest_backtick_run = max(
        (len(run) for run in re.findall(r"`+", normalized)),
        default=0,
    )
    delimiter = "`" * (longest_backtick_run + 1)
    padding = (
        " "
        if normalized.startswith("`") or normalized.endswith("`")
        else ""
    )
    return f"{delimiter}{padding}{normalized}{padding}{delimiter}"


def validate_review(raw: str, diff: DiffResult) -> ReviewResult:
    """校验模型 JSON 与实际补丁，返回分级报告或保留原始证据的失败结果。"""
    try:
        if len(raw.encode("utf-8")) > MAX_REVIEW_OUTPUT_BYTES:
            raise ValueError("输出超过报告上限，无法保证结果完整")
        data = json.loads(raw)
        if not isinstance(data, dict) or data.keys() != SCHEMA["properties"].keys():
            raise ValueError("审查结果字段不完整或包含未知字段")
        if not isinstance(data["findings"], list):
            raise ValueError("findings 必须为数组")
        sections = {level: [] for level in SEVERITY_HEADINGS}
        fixes = []
        lines = _changed_lines(diff) if data["findings"] else {}
        for index, finding in enumerate(data["findings"], 1):
            if not isinstance(finding, dict) or finding.keys() != FIELDS.keys():
                raise ValueError(f"第 {index} 条缺陷字段不符合约定")
            for key in FIELDS:
                if key != "line":
                    _text(finding[key], key)
            severity = finding["severity"]
            if severity not in sections or type(finding["line"]) is not int:
                raise ValueError(f"第 {index} 条缺陷等级或行号无效")
            path, side, line = finding["path"], finding["side"], finding["line"]
            source = lines.get((path, side, line))
            if source is None:
                raise ValueError(f"第 {index} 条定位不在本轮增删行内，需人工复核")
            location = _markdown_code_span(f"{path}:{line}")
            summary = _text(finding["summary"], "summary")
            body = [
                f"### {summary}",
                f"- 涉及文件：{location}（{side}）",
                f"- 实际变更：{html.escape(source.strip(), quote=False)}",
            ]
            for key, label in DETAILS.items():
                body.append(f"- {label}：{_text(finding[key], key)}")
            sections[severity].append("\n".join(body))
            fixes.append(f"- {severity} {location} · {_text(finding['fix'], 'fix')}")
        formatted = {
            level: "\n\n".join(entries) or "未发现。"
            for level, entries in sections.items()
        }
        formatted["已检查且未发现问题"] = _text(data["checked"], "checked")
        if not fixes and formatted["已检查且未发现问题"] in {"无", "无。", "未检查"}:
            raise ValueError("没有缺陷也没有提供任何已检查项")
        formatted["未能检查"] = _text(data["unchecked"], "unchecked")
        formatted["修复建议汇总"] = "\n".join(sorted(fixes)) or "无需修复。"
        return ReviewResult(status="completed", raw_output=raw, sections=formatted)
    except ValueError as error:
        return ReviewResult(
            status="failed", raw_output=raw,
            error=f"Reviewer 输出校验失败，不能作为通过结论。{error}",
        )
