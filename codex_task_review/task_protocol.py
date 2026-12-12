"""定义 Codex Task Review 的显式任务完成协议。"""

TASK_COMPLETION_MARKER = "<!-- codex-task-review:complete -->"
FOLLOW_UP_PROMPT_SEPARATOR = "\n\n后续请求：\n"
TASK_COMPLETION_INSTRUCTION = (
    "Codex Task Review 会将尚未显式完成的连续请求视为同一任务。"
    "完成用户请求及其后续补充中的全部操作和必要验证后，"
    f"仅在最终助手回复末尾追加 `{TASK_COMPLETION_MARKER}`。"
    "进度说明、工具仍在运行或任务尚有步骤未完成时，不要输出该标记。"
    "轮次结束、用户补充要求或上下文压缩本身都不代表任务完成。"
)
