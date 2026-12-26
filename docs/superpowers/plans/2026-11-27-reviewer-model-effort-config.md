# Reviewer 模型与推理强度配置方案

**日期：** 2026-11-27

**状态：** 方案，尚未修改运行代码

## 背景与目标

插件在 `ReviewRunner.run()` 中启动独立的 `codex review -` 子进程。当前命令没有传入模型或推理强度覆盖；项目配置 `.codex/task-review.json` 也没有对应字段。因此，审查使用 CLI 自身配置和默认行为，不能针对该插件单独选择模型与推理强度。该子进程也拿不到桌面会话内存中的临时模型选择。

目标是在不改写用户 `CODEX_HOME/config.toml` 的前提下，让每个目标仓库可以独立配置 Reviewer 模型和推理强度，并保持原有只读沙箱与安全快照流程。

## 调研与依据

- 本机 `codex review --help` 接受通用 `-c key=value` 配置覆盖；当前项目的 `ReviewRunner` 没有使用它。
- Codex 官方配置参考定义了 `review_model`，作为 review 使用的模型覆盖；未设置时由 review 会话的模型选择逻辑决定。[Codex 配置参考](https://developers.openai.com/codex/config-reference)
- Codex 上游 review 实现先使用配置的 `review_model`，未设置时回退到 review 会话模型；推理强度会应用于 review turn，并按模型支持的等级处理。[Codex review 实现](https://github.com/openai/codex/blob/main/codex-rs/core/src/session/review.rs)
- `model_reasoning_effort` 的有效等级依模型及 CLI 版本而定。插件不应长期维护一份可能过时的模型专属等级表；应将非空设置传给 CLI，并将 CLI 对不支持设置的错误如实记录。[Codex 推理强度配置参考](https://developers.openai.com/codex/config-reference)

## 方案比较

| 方案 | 优点 | 代价 | 结论 |
|---|---|---|---|
| 项目级配置并通过 `-c` 覆盖单次 CLI 进程 | 不污染全局配置；不同仓库可选不同模型和强度；复用现有项目配置入口 | 需要改配置解析、Reviewer 命令组装、测试和 README | **推荐** |
| 仅使用用户级 Codex CLI 配置 | 不需改插件 | 对所有 CLI 调用生效；不能按项目独立设置 | 保留为未显式配置时的回退来源 |
| 使用专用 Codex profile | 可以集中维护多套设置 | 还需配置 profile 名称、profile 文件及命令选择；对当前简单需求增加一层间接关系 | 暂不采用 |

## 配置设计

新增两个可选项目配置项：

| 字段 | 类型 | 含义 |
|---|---|---|
| `review_model` | 非空字符串，可省略 | Codex CLI 可用的模型 ID；传给 CLI 的 `review_model` 配置项 |
| `review_reasoning_effort` | 非空字符串，可省略 | 所选模型支持的推理强度；传给 CLI 的 `model_reasoning_effort` 配置项 |

示例（模型 ID 需替换为当前 CLI 与账号支持的值）：

```json
{
  "review_model": "<模型 ID>",
  "review_reasoning_effort": "low"
}
```

字段省略时，插件不传相应 CLI 覆盖，交由 Codex CLI 当前配置和默认行为处理。模型和推理强度分别可配，支持只配置其中一项。

## 命令组装

在现有参数数组中、`review` 子命令前按需加入配置覆盖，概念上如下：

```text
codex -c review_model="<模型 ID>" \
      -c model_reasoning_effort="low" \
      --sandbox read-only review -
```

实现要求：

1. 继续用 `subprocess.run()` 的参数数组，不经过 shell。
2. 仅对用户显式配置的字段加入对应 `-c` 参数；无配置时不改变现有调用行为。
3. 通过 TOML 安全编码生成 `key=value` 参数，避免模型 ID 中的字符破坏 CLI 配置解析。
4. 不更改 `--sandbox read-only`、临时最终快照、递归防护、Diff 输入和超时行为。
5. 不修改 `CODEX_HOME/config.toml`，不把项目覆盖写入其他 Codex 会话。

## 配置校验与失败处理

- `review_model` 和 `review_reasoning_effort` 只接受非空字符串；布尔值、数字、数组、对象和空白字符串视为配置错误。
- 模型可用性及推理强度是否受该模型和 CLI 版本支持，由 Codex CLI/model catalog 决定；不在插件中硬编码动态模型目录。
- 推理强度必须与所选模型兼容。当前上游 review 实现会在部分不兼容情况下映射到所选模型支持的等级或默认等级；因此报告只能记录“请求的强度”，不能把它当成运行时实效值。
- 显式配置类型错误时应给出清楚的配置错误，不静默忽略。CLI 对模型或强度的运行时错误沿用现有失败报告路径；如果 CLI 按兼容逻辑调整了推理强度，应在文档和报告中如实说明，不能误报请求值已生效。
- CLI 因模型 ID、推理强度或认证问题退出时，沿用现有 Reviewer 失败报告路径，保留 stderr 摘要。
- 报告可以记录“请求的模型/推理强度”；字段未配置时标记为“由 Codex CLI 配置决定”。除非 CLI 能可靠提供实际解析值，不应把请求值误报为实际生效值。

## 修改范围

1. `codex_task_review/config.py`：增加两个可选字段及类型校验。
2. `codex_task_review/reviewer.py`：根据配置构建 CLI `-c` 参数；保持参数列表调用方式。
3. `codex_task_review/report.py` 与报告格式（可选但建议）：记录请求的模型和推理强度，便于排查配置是否传入。
4. `tests/test_config_and_hook_io.py`：覆盖默认值、有效配置、错误类型。
5. `tests/test_reviewer.py`：覆盖只配模型、只配强度、两者都配、都不配，以及命令参数安全性。
6. `README.md` 和 `examples/task-review.json`：记录字段、默认继承行为和示例。

不新增第三方依赖，不调整任务分类规则，不改用户全局 Codex 配置。

## 验收标准

- 未配置字段时，Reviewer 命令行为与现状一致。
- 显式模型通过 `review_model` 单次传入，显式强度通过 `model_reasoning_effort` 单次传入。
- 两字段可独立配置；命令仍使用只读沙箱和精确任务 Diff。
- 配置类型错误会显示为配置错误；CLI 报告的模型/强度运行错误显示为审查失败。
- 报告区分“请求设置”和“实际生效设置”；在无法读取 CLI 实际解析值时，不声称强度已精确生效。
- 配置解析、Reviewer 参数组装及报告格式的相关测试通过。
- 在同一代表性 Diff 上对比旧设置与新设置的耗时和发现质量；不预设具体提速比例。

## 风险与权衡

- 降低推理强度或改用更快模型可能缩短运行时间，也可能漏掉需要更深推理的问题。安全敏感仓库应考虑较高强度，日常低风险任务可选择较低强度。
- CLI 与模型目录持续变化，模型 ID 与推理等级可用性应以已安装 CLI 和当前账号为准。
- 项目配置可以被纳入仓库共享；团队需确认所配模型对所有使用者可用。未配置时仍遵循各用户自己的 CLI 配置。

## 后续实施建议

实施时按配置解析、CLI 参数组装、报告与文档分阶段提交；在同一语义分支的独立 Worktree 完成，并按仓库规范将实现合并回起始目标分支。当前任务只提交此方案，不包含代码实现或运行测试。
