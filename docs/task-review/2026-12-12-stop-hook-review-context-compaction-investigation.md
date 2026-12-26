# Stop Hook Review 与上下文压缩现象调查

## 结论

截图里看起来像是 Frontmatter 任务执行到一半又触发了 Review。会话记录显示，实际发生了两件相邻但不同的事：

1. Review Hook 在前一轮“为文章添加 SVG 插图”任务结束时运行。分类器把新增 SVG 中的普通说明词当成高风险关键字，因此启动了审查。
2. 后一轮 Frontmatter 任务执行期间没有新的 Review Hook 记录。上下文自动压缩后，助手复述了前一轮的 Review 结果并结束了当前轮次，导致构建后的检查、提交和合并没有继续。

所以，中断的直接表现不是第二次 Review 在构建中途运行，而是上一轮 Review 的“只汇报”续跑提示留在对话上下文中，压缩后被错误复用。Hook 的续跑提示会放大这个问题，因为它明确要求只汇报 Review、不要修改文件。

## 证据与时序

| 时间（本地） | 已确认事件 |
| --- | --- |
| 21:25:08 | 第一轮用户请求为文章生成并插入多张 SVG 插图。 |
| 22:00:28 | 第一轮 Stop Hook 写入 `code-review-2026-12-12-22-00-28.md`，任务分类为 `high_risk`。报告列出 4 个 SVG 文件，并将正文 Markdown 文件列为已排除的普通文档。 |
| 22:00:34 | 第一轮结束。 |
| 22:00:36 | 用户提交“取消草稿、补充 Frontmatter”请求，开始新的轮次。 |
| 22:07:26 | 第二轮发生上下文压缩；压缩记录仍保留第一轮的 Review Hook 续跑提示及旧报告路径。 |
| 22:07:35 | 第二轮助手输出再次引用 22:00:28 的旧报告。该轮记录中没有第二次 Review Hook 运行或新报告。 |

截图中的报告正文也对应第一轮 SVG 插图任务，而非 Frontmatter 修改。报告的 `任务描述` 是“仅生成多张 SVG 插图”，变更清单是 4 个 SVG；Frontmatter 的 Markdown 文件被排除。因此报告路径相同不是第二轮重新审查的证据。

## 触发 Review 的原因

当前安装插件与本仓库 `main` 上的 `hooks.json`、Hook 入口、编排器、输入模型和分类器 SHA-256 一致，用户级 Codex 配置也启用了该插件。截图对应的 Astro 仓库没有 `.codex/task-review.json`，因此使用内置默认规则。

报告记录的高风险证据是 `finance`、`ci`、`迁移`、`依赖`。默认分类器会在任务 Prompt 和新增/删除的补丁行中查找这些关键字；命中后先返回 `high_risk`。本次四个 SVG 中包含这些说明词（例如 `finance`、`CI`、`文件迁移`、`显式依赖`），足以触发规则。正文 Markdown 虽然也包含相关词，但报告明确将该文件排除在本次分类和审查范围之外。

## 中断的实现链路

1. `hooks/hooks.json` 将处理器同步挂到 `Stop` 事件。
2. Stop Hook 对任务起止快照计算 Diff，调用分类器；分类为高风险时同步运行 Reviewer 并写报告。
3. 完成或失败后，编排器把 `decision: block` 和一段 `reason` 返回给 Codex，请求一次续跑。
4. 续跑提示要求“只用于汇报结果”，并禁止修改、暂存或提交文件。
5. 该提示作为 Hook Prompt 留在会话记录中。第二轮自动压缩时，这段旧提示和旧报告仍在压缩上下文里；压缩后助手重复了旧结果，提前结束当前轮次。

Codex 文档将 `Stop` 定义为轮次停止时的 Hook；返回 `decision: block` 会创建新续跑提示，`reason` 会成为该提示内容。这个接口只能识别轮次边界，无法判断用户计划的多步工作是否已经全部完成。

## 证据来源

- `[已确认: hooks/hooks.json:3-25]` 插件在 `UserPromptSubmit` 记录快照，在同步 `Stop` Hook 中运行处理器。
- `[已确认: codex_task_review/orchestrator.py:103-221, 264-285]` `Stop` 读取快照、分类并同步执行 Reviewer；任务状态在报告写入后清理。
- `[已确认: codex_task_review/orchestrator.py:305-322; codex_task_review/hook_io.py:145-166]` 审查结果通过 `decision: block` 请求续跑，提示明确要求只汇报 Review。
- `[已确认: codex_task_review/config.py:11-42, 91-95; codex_task_review/classifier.py:198-229, 474-535]` 默认高风险词包含报告列出的关键词；分类器在 Prompt 和变更补丁文本中匹配，命中优先触发 `high_risk`。
- `[已确认: E:\YilenaCode\astro-koharu\.codex\reviews\code-review-2026-12-12-22-00-28.md]` 该报告记录第一轮 SVG 任务、`high_risk` 分类、四个 SVG 变更及被排除的 Markdown 路径。
- `[已确认: 本机 Codex rollout 记录]` 第一轮和 Frontmatter 轮次有不同的 `turn_id`；旧 Hook Prompt 出现在 22:00:28，Frontmatter 轮次在 22:00:36 开始，22:07 压缩记录保留旧提示；后续没有第二个 Review Hook Prompt。
- `[官方行为说明](https://learn.chatgpt.com/docs/hooks#stop)` Stop Hook 与 `decision: block` 的续跑语义。

## 建议

- 避免用“只汇报、不继续任务”的强制续跑提示回传 Review。可改为在 Hook 的普通 `systemMessage` 中提供结论和报告路径，或在必须续跑时明确要求先完成原用户请求中尚未完成的工作，再汇报 Review。
- 收紧高风险关键字的匹配范围，至少避免让 Markdown 与 SVG 的说明文案单独触发高风险审查；高风险路径、代码逻辑及 `[review:force]` 仍可保留为明确触发条件。
- 在目标仓库配置专属高风险规则，避免通用词（如 `ci`、`dependency`、`迁移`）在内容仓库里造成误报。

## 排查边界

本次只读排查并记录诊断，没有修改插件代码、配置或 Astro 项目，也没有运行测试。原截图和 Review 报告支持上述轮次归属；结论不依赖报告中的 Reviewer 评价，只依据报告元数据、会话事件时序和 Hook 实现。
