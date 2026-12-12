# 任务完成后再运行 Review

## 现象与目标

Codex Task Review 在一次助手回复结束时收到 `Stop` Hook。助手可能还会在后续轮次继续同一项工作，因此 `Stop` 不能直接等同于“任务已完成”。本次修复让同一会话中的补充请求沿用原始快照，并把 Review 延后到助手明确结束任务之后。

## 根因

原实现按 `session_id + turn_id` 保存快照，并在每次 `Stop` 到达后立即捕获结束快照、分类和启动 Reviewer。这样一来，模型在中途结束一个 turn 时也会触发 Review；后续补充请求则使用新的 turn 快照，无法覆盖从整个任务开始以来的变化。

Review 完成后，Hook 还会返回 `decision: block`，以要求主 Agent 续跑并汇报报告。这个续跑提示可能在上下文压缩或后续轮次中被重复处理，使旧报告看起来像是当前任务刚刚完成 Review。

本次问题复盘中，报告 `code-review-2026-12-12-22-00-28.md` 对应的是前一项 SVG 工作；新的 Frontmatter 请求在 22:00:36 到达。上下文于 22:07:26 压缩后，助手在 22:07:35 重复了旧 Review 结果；该补充请求没有触发第二次 Review Hook。截图中的报告内容因此不是该 Frontmatter 修改的审查结果。

## 修改内容

- 新增隐藏完成标记 `<!-- codex-task-review:complete -->`。`UserPromptSubmit` 注入任务完成协议；助手只有在请求及其补充均做完后，才应在最终回复末尾追加标记。
- `Stop` 仅在 `last_assistant_message` 以该标记结尾时继续审查。缺少标记时返回 `task_not_complete`、保留快照，不捕获最终 Tree，也不调用 Reviewer。
- 状态文件改为每个 session 一份。同仓库的后续请求保留原始 `base_tree` 并累计 Prompt；状态仍记录最新 `turn_id`，旧 turn 的 `Stop` 和 `Interrupt` 不会误删新状态。
- `SessionStart` 的 `compact` 来源会重新注入完成协议，避免上下文压缩丢失完成条件。
- Review 结果通过 Hook 通知返回，不再发起 `decision: block` 续跑。

```mermaid
flowchart TD
    A[UserPromptSubmit] --> B{同 session 是否有未完成任务}
    B -- 是且仓库相同 --> C[沿用原快照并追加请求]
    B -- 否 --> D[创建新快照]
    C --> E[助手继续执行]
    D --> E
    E --> F[Stop Hook]
    F --> G{最终消息以完成标记结尾}
    G -- 否 --> H[保留状态并延后 Review]
    G -- 是 --> I[捕获最终快照并审查累计 Diff]
    I --> J[返回 Review 通知并清理状态]
```

## 验证

- `py -3 -m unittest discover -s tests`：74 项通过。
- `py -3 -m compileall -q codex_task_review hooks tests`：通过。
- `git diff --check`：通过。
- 新增端到端回归覆盖：中途 Stop 不触发 Review；下一轮沿用原始快照；完成标记出现后，报告同时包含前后两轮的文件和请求。

## 边界

完成判断依赖助手遵守 Hook 注入的协议。如果助手没有输出完成标记，插件会继续保留任务状态并延后 Review；同一会话在同一仓库收到的后续请求也会并入该任务。上下文压缩时会重新注入协议，但不会在压缩本身触发 Review。
