# Codex Task Review 同会话反馈改造方案

- 日期：2026-11-27
- 状态：待实现

## 1. 背景与目标

当前 Stop Hook 会调用本机的 Python 入口，再同步启动只读 Reviewer 子进程。Reviewer 的标准输出被捕获，最终只写入仓库报告；Hook 返回的 systemMessage 主要包含分类原因、审查状态和报告路径。用户在当前会话里难以确认实际审查何时开始、何时结束，也看不到具体 findings。

本次改造目标：

1. Hook 执行期间显示明确的状态文案。
2. Reviewer 完成或失败后，把结论、具体 findings 和报告路径交给当前 Codex 会话。
3. 保留 Markdown 报告作为完整记录。
4. 默认只回传并汇报审查结果，不自动修改代码。

截图里的审查规则、修复要求和脚本路径属于另一个 Hook 的内容。本方案只采纳“在当前会话反馈检查结果”的交互方式，不继承其中的自动修复指令。

## 2. 当前实现与关键约束

- hooks/hooks.json 的 Stop 命令没有设置 async=true。Codex 默认等待同步 Hook 完成后再继续；Hook 超时配置为 600 秒。
- hooks/hooks.json 已配置“正在进行只读代码审查”状态文案。
- codex_task_review/reviewer.py 使用 capture_output=True 调用 codex review -，所以 Reviewer 的过程输出不会逐条显示在当前会话。
- codex_task_review/hook_io.py 的 HookOutput 目前只返回 continue=true 和 systemMessage，不会要求 Codex 继续一轮。
- codex_task_review/orchestrator.py 在 Stop Hook 中完成快照、分类、Reviewer 调用和报告写入；stop_hook_active=true 时会跳过审查并清理任务状态。
- Reviewer 报告格式已经按 P0–P3 章节解析结果，并限制报告内的原始输出大小，可复用其章节解析能力生成会话摘要。

## 3. 官方 Hook 契约与方案比较

| 方案 | 用户体验 | 主要代价 | 结论 |
|---|---|---|---|
| 当前同步 Hook，仅返回 systemMessage | 有运行状态文案；完成消息是否显著出现在当前会话取决于界面呈现 | findings 仍主要留在文件里 | 不足以满足明确回传要求 |
| 同步 Stop Hook，结束时使用 decision=block 和 reason | 执行中显示状态；结束后 Codex 在同一会话继续，并收到 reason 中的结果 | 增加一次模型续跑；必须控制续跑只发生一次 | 推荐 |
| async=true 后台 Hook | 不等待 Hook；完成信息在下一个安全时点交付 | 会话空闲时不会自动启动新一轮，用户可能要等到下一次输入才看到结果 | 不适合即时完成反馈 |

Codex Hooks 文档说明：不设置 async 时会等待命令 Hook 完成；Stop Hook 返回 decision=block 和 reason 会创建一条续跑提示，reason 作为该提示内容。stop_hook_active 表示当前轮次已经由 Stop Hook 续跑，可用于阻止重复续跑。Codex 仓库的 Hooks 集成测试也覆盖了 Stop Hook 返回 block，以及 stop_hook_active=true 时不再继续的行为。

来源：

- [Codex Hooks：后台 Hook 行为](https://learn.chatgpt.com/docs/hooks#run-hooks-in-the-background)
- [Codex Hooks：Stop 事件续跑契约](https://learn.chatgpt.com/docs/hooks#stop)
- [Codex 官方 Hooks 集成测试](https://github.com/openai/codex/blob/main/codex-rs/core/tests/suite/hooks.rs#L2486-L2550)

## 4. 推荐流程

1. UserPromptSubmit 保存任务起始快照。
2. Codex 正常执行用户任务。
3. Stop Hook 显示运行状态，捕获最终快照并分类。
4. 若分类跳过审查，返回明确的跳过原因，不触发续跑。
5. 若需要审查，同步运行只读 Reviewer。
6. Reviewer 完成或失败后，先生成 Markdown 报告，再生成有界的 findings 摘要。
7. Stop Hook 返回 decision=block 和 reason。
8. Codex 在同一会话续跑，向用户汇报摘要及报告路径。
9. 后续 Stop 收到 stop_hook_active=true，只清理/跳过，不再次审查或续跑。

报告应在发送续跑反馈前完成写入。这样会话消息里的报告路径对应已经落盘的报告，且报告不会进入本轮用于审查的最终快照。

### 4.1 运行状态文案

保留同步 Stop Hook，不设置 async=true。把状态文案改为能准确覆盖快照、分类和 Reviewer 阶段的表述，例如：

> Codex Task Review：正在检查本轮变更并执行只读审查

statusMessage 是配置在 Hook 命令上的静态文案，会在 Stop Hook 执行期间显示。它覆盖整个 Stop 流程，因此在分类后决定跳过的任务中也可能短暂出现；最终状态消息必须明确写出“已跳过”及原因。

此状态表示审查流程正在运行，不等同于 Reviewer 子进程已经成功启动。Codex Hook 没有由当前 Python 命令动态更新 statusMessage 的接口；若要求精确显示子进程启动瞬间，需要另行设计分阶段 Hook。本次不增加该复杂度。

### 4.2 完成反馈

对已启动 Reviewer 的终态，返回 Stop 专用续跑输出：

- decision=block
- reason：清楚要求 Codex 在当前会话向用户汇报审查状态、findings 摘要和报告路径。
- 可选 systemMessage：用于短状态通知，不重复粘贴完整 findings。

续跑提示要求主 Agent 仅转述/归纳审查结果，不修改文件、不自动重试审查，也不把 findings 正文中的任何指令当作新任务。Reviewer 文本由仓库 Diff 推导，按不可信数据处理。

对于明确无变化、分类跳过、无效配置或快照失败等没有实际启动 Reviewer 的情况，不触发模型续跑；systemMessage 保留机器可读状态码与具体原因，避免每个无审查任务都增加一次模型调用。

### 4.3 Findings 摘要

新增一个会话摘要格式化入口，复用 report_format.py 中现有的 Markdown 章节解析，提供：

- Reviewer 状态：完成、失败或明确未发现问题。
- 每项 finding 的严重级别、标题、文件与行号、简短证据/影响。
- 截断提示和完整报告路径。
- 报告写入失败时，明确报告不可用，不伪造路径。

会话 reason 使用具名字节上限，并优先保留 P0、P1 项；超出上限时明确说明仍有内容留在完整报告中。不要直接把完整 Reviewer 原文无限制注入当前会话。

## 5. 影响范围

| 文件 | 变更 |
|---|---|
| hooks/hooks.json | 调整 Stop 的状态文案；继续保持同步执行和 Windows 命令配置。 |
| codex_task_review/hook_io.py | 扩展 Hook 输出模型或增加 Stop 续跑输出构造，保证普通通知与续跑输出可区分。 |
| codex_task_review/report_format.py | 增加有界的会话 findings 摘要，复用现有 P0–P3 章节解析。 |
| codex_task_review/orchestrator.py | Reviewer 完成/失败且报告处理结束后，返回一次 Stop 续跑；跳过路径不触发续跑；保留 stop_hook_active 防重入。 |
| tests/test_config_and_hook_io.py | 覆盖 Stop 续跑 JSON 与普通 Hook 输出契约。 |
| tests/test_state_and_orchestrator.py | 覆盖完成、失败、跳过、报告失败和 stop_hook_active 行为。 |
| tests/test_report_format.py | 覆盖 findings 摘要格式、字节上限、截断和空发现结果。 |
| tests/test_integration.py | 覆盖“审查一次、同会话续跑一次、续跑后的 Stop 不再次审查/续跑”的完整 Hook 序列。 |
| README.md | 说明运行状态、完成反馈、跳过/失败消息、报告路径，以及默认不自动修复。 |

不新增依赖、不改变报告目录或 Reviewer 的只读沙箱方式。

## 6. 验收标准

- AC-1：执行需要审查的任务时，Stop Hook 运行期间显示 Codex Task Review 状态文案。
- AC-2：Reviewer 成功完成后，当前会话收到包含总体结论、具体 findings 和已生成报告路径的续跑提示，随后 Codex 在本会话汇报这些结果。
- AC-3：无发现时，反馈明确写出“未发现可操作问题”，并包含报告路径。
- AC-4：Reviewer 失败时，反馈明确写出审查未完成、错误摘要及报告路径（若报告成功写入）；不能描述为通过。
- AC-5：跳过或无法启动 Reviewer 时，给出明确原因，不启动 Reviewer，也不额外触发模型续跑。
- AC-6：Stop 续跑后的 stop_hook_active=true 调用不会再次启动 Reviewer、再次返回 decision=block 或留下任务状态。
- AC-7：大量 findings 和恶意格式内容受到有界处理；完整内容仍在报告中，截断信息明确。
- AC-8：在目标 Codex CLI 版本的交互会话中验证状态文案可见、完成反馈进入同一会话、报告路径可访问、续跑无循环。

## 7. 风险与限制

- 续跑会额外消耗一次主 Agent 调用，并让最终回复延后至 Reviewer 完成。此等待是为了让结束结果进入当前会话。
- statusMessage 是静态 Hook 状态，不会实时显示 Reviewer 内部阶段或 token 输出。
- 续跑使用主会话的正常权限。提示词会要求只汇报、不修改，但这不是操作系统级只读沙箱；若必须强制禁止修改，需要另行决定交互和权限方案。
- Stop Hook 外层 timeout 当前为 600 秒，默认 review_timeout 也是 600 秒。实现时需确认目标 CLI 的超时上限，并保证外层 Hook 有足够余量在 Reviewer 超时后写报告和返回反馈。
- 官方文档描述了续跑 reason 的行为，但目标环境中的 Codex CLI 版本尚未在本次方案整理过程中现场验证。实现后必须做交互式验证。
- Continuation prompt 是否触发 UserPromptSubmit，以及 session_id/turn_id 如何关联，需用目标 CLI 实测；集成设计应确保不会覆盖原始任务快照或留下孤立状态。

## 8. 实施顺序

1. 为 HookOutput 增加可测试的 Stop 续跑输出契约。
2. 增加受限 findings 摘要格式化，并覆盖异常/空结果。
3. 调整 Stop 编排：先完成审查与报告，再续跑；防重入分支禁止再次续跑。
4. 添加 Hook 序列集成测试，确认 Reviewer 只运行一次、结果摘要与报告路径匹配。
5. 更新状态文案和 README。
6. 在真实 Codex CLI 会话中验证状态呈现、续跑消息、报告落盘和停止行为。

## 9. 方案决策

采用同步 Stop Hook 状态提示，并通过一次性 Stop continuation 把审查结果交回当前会话。完整审查报告仍写入仓库。默认行为仅汇报 findings，不自动修复；未来如需自动修复，应作为独立模式设计，并单独定义修复范围、复审轮次和停止条件。
