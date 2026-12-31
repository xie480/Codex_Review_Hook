<h1 align="center">Codex Task Review</h1>

<p align="center"><strong>简体中文</strong> · <a href="README.en.md">English</a></p>

**按任务边界生成 Git 快照，并对需要关注的变更运行只读 Codex Review。**

Codex Task Review 是一个独立的 Codex 插件。它在任务开始时保存仓库快照，在任务结束时只比较本轮变更；符合规则的任务会交由 `codex exec --output-schema` 检查，并把结果写入仓库内的 Markdown 报告。

插件不会修改用户文件或真实 Git Index，也不会自动暂存或提交。它会等任务及后续补充全部完成后才运行 Reviewer，并通过 Hook 通知回传结果；审查失败不会阻止主任务继续。

> 插件通过 GitHub Marketplace 或本地仓库安装，包含 Codex 生命周期 Hooks。用户必须在 Codex 中检查并信任 Hooks 后，它们才会运行。含生命周期 Hooks 的插件目前不能提交到 OpenAI 公共插件目录。

## 工作流程

1. `UserPromptSubmit` 为当前 session 保存起始 Git 快照与任务请求。同一 session 在完成前收到的补充请求会沿用这份快照并累积任务描述。
2. 每次 `Stop` 都先检查助手末条消息中的隐藏完成标记。没有标记时保留任务状态并跳过快照和 Review；只有助手确认任务及补充均完成后，才会输出标记。
3. 自动上下文压缩后，`SessionStart` Hook 会重新注入完成协议，避免压缩丢失这一约束。
4. 完成后创建最终快照，计算起始与最终 Tree 之间的任务级 Diff。本地分类器跳过无变化、普通文档、低风险小修复和纯视觉 UI 变更；复杂任务、高风险变更和 UI 业务逻辑会运行 Reviewer。
5. Reviewer 在只读临时工作区执行 `codex exec --ephemeral --sandbox read-only --output-schema <schema> -`，只接收当前任务 Diff。
6. 插件在仓库内写入 `.codex/reviews/code-review-YYYY-MM-DD-HH-mm-ss.md`。

报告在最终快照和 Diff 完成之后才写入，因此不会混入产生该报告的当前任务 Diff。插件不会修改目标仓库的 `.gitignore`；如果你不希望报告显示为未跟踪文件，可在目标仓库手动忽略 `.codex/reviews/`。

主线程中断时，Interrupt 只删除当前会话的活动快照状态。事件字段和上下文注入语义见 [Codex Hooks](https://learn.chatgpt.com/docs/hooks)。

## 当前会话反馈

Stop Hook 执行期间，Codex 会显示 Hook 状态文案。任务未完成时 Hook 只保留快照，不启动 Reviewer；任务完成后，需要审查的变更才会同步运行只读 Reviewer。Reviewer 的 CLI 输出不会逐条流式显示。

Reviewer 成功或失败后，插件先写入 Markdown 报告，再通过 Hook 通知返回总体结论、按 P0–P3 分组的 findings 摘要和完整报告路径。无发现、审查失败和报告写入失败都会明确标记，不会把失败描述为通过。超长摘要会优先保留高严重级别内容并提示查看完整报告。

本功能默认只向当前会话回传审查结果，不自动修复代码。跳过审查的任务会返回跳过原因，也不会额外调用主 Agent。因为状态文案覆盖整个 Stop 流程，未完成时也可能短暂显示。

Reviewer 在只读临时工作区运行；原始任务快照、Git Index 和报告写入顺序保持不变。

## 环境要求

- Codex CLI，支持 `codex plugin`、生命周期 Hooks 和 `codex exec --output-schema`。
- Git 2.x；Windows 推荐 Git for Windows。
- Python 3.10 或更高版本。Windows 使用 `py -3`；macOS/Linux 使用 `python3`。
- 插件 Hooks 只在本机 Codex 环境执行。安装插件不会部署云端 Hook 脚本。

本项目只使用 Python 标准库；测试使用 `unittest`，不需要安装第三方 Python 包。

## 插件清单和兼容选择

本仓库用 `.codex-plugin/plugin.json` 作为 Codex 主清单，并省略根目录 `plugin.json`。当前核验的 Codex 插件加载源码对 Agent Plugins 格式返回空的插件 Hook 列表；Codex 兼容清单格式可以声明 `hooks` 并加载 `hooks/hooks.json`。因此本项目优先保证 Codex 生命周期 Hook 可用，暂不提供 Agent Plugins portable manifest。

这一选择基于当前 Codex CLI 插件加载路径。若 Codex 后续为 portable 格式加载插件 Hooks，可再恢复根目录清单并重新验证安装行为。可查阅 [Codex 插件打包文档](https://developers.openai.com/plugins/build/plugins)、[Hooks 文档](https://developers.openai.com/codex/hooks) 和 [Codex 插件加载器](https://github.com/openai/codex/blob/main/codex-rs/core-plugins/src/loader.rs#L3853-L3873)。

插件 Hooks 是非托管 Hook。安装或启用插件不会自动信任它们；第一次使用前，在 Codex CLI 输入 `/hooks` 检查并信任当前定义。更新 Hook 脚本后，Codex 可能要求重新审查。

## 仓库结构

```text
.
├── .agents/plugins/marketplace.json
├── .codex-plugin/plugin.json
├── assets/codex-task-review.svg
├── codex_task_review/
├── examples/
├── hooks/
├── tests/
├── LICENSE
└── README.md
```

## 安装

从 GitHub 添加 Marketplace 并安装插件：

```powershell
codex plugin marketplace add https://github.com/xie480/Codex_Review_Hook --ref main
codex plugin add codex-task-review@codex-task-review-marketplace
codex plugin list
```

仓库内 Marketplace 清单已指向本项目根目录插件源：`https://github.com/xie480/Codex_Review_Hook.git`。

CLI 安装只注册并安装插件，不会绕过 Hook 信任流程。回到 Codex 后打开 `/hooks`，检查 `UserPromptSubmit`、`Stop` 和 `Interrupt` 的命令与插件路径，再信任这组 Hook。

如果你在本地修改了插件，可以创建本地 Marketplace 指向该插件目录；Marketplace 的 `source.path` 必须以 `./` 开始并位于 Marketplace 根目录内。远程安装时则使用仓库里的 `.agents/plugins/marketplace.json`。

## 更新

刷新 GitHub Marketplace 的快照：

```powershell
codex plugin marketplace upgrade codex-task-review-marketplace
```

Marketplace 更新后重启 Codex 会话并运行 `codex plugin list` 检查安装状态。若插件仍显示旧版本，先移除再重新安装：

```powershell
codex plugin remove codex-task-review@codex-task-review-marketplace
codex plugin add codex-task-review@codex-task-review-marketplace
```

更新的 Hook 定义需要重新审查和信任。

## 卸载

移除插件；如果不再使用该来源，再移除 Marketplace：

```powershell
codex plugin remove codex-task-review@codex-task-review-marketplace
codex plugin marketplace remove codex-task-review-marketplace
```

## 配置

项目级配置路径是 `.codex/task-review.json`。复制 `examples/task-review.json` 到目标仓库的该路径后按需调整：

```powershell
New-Item -ItemType Directory -Force .codex | Out-Null
Copy-Item examples/task-review.json .codex/task-review.json
```

默认值如下：

| 配置项 | 默认值 | 作用 |
|---|---:|---|
| `skip_simple_bugfix` | `true` | 允许跳过阈值内的简单 Bug 修复 |
| `skip_pure_ui` | `true` | 允许跳过纯视觉 UI 变更 |
| `max_bugfix_files` | `3` | 简单 Bug 修复的最大文件数 |
| `max_bugfix_changed_lines` | `80` | 简单 Bug 修复的最大变化行数 |
| `force_review_marker` | `[review:force]` | 在任务 Prompt 中强制运行 Reviewer |
| `report_directory` | `.codex/reviews` | 仓库内报告目录；绝对路径或越界路径会被拒绝 |
| `review_timeout` | `600` 秒 | 单次模型调用超时。Stop 外层预算为 660 秒，需为快照和报告预留时间 |
| `review_model` | `null` | 可选；指定 Reviewer 模型，省略或设为 `null` 时沿用 Codex CLI 默认选择 |
| `review_reasoning_effort` | `null` | 可选；设置 Reviewer 推理强度，省略或设为 `null` 时沿用 Codex CLI 默认值 |
| `max_diff_bytes` | `1048576` 字节 | 启动 Reviewer 前允许的最大 Diff |

可将 `review_model` 设为 Codex CLI 支持的模型名，通过 --model 指定。未设置时使用 exec 的默认模型，原生 review_model 全局设置不会自动应用。`review_reasoning_effort` 会传给 Codex 的 `model_reasoning_effort` 配置项，具体可选值取决于当前 CLI 与模型。配置的覆盖仅作用于本次 Reviewer 调用，不会改写全局 Codex 设置。显式配置为空字符串或非字符串时，Hook 会提示配置错误、跳过本次 Reviewer 并清理任务状态。

未配置的高风险关键词和路径使用内置默认值。

## 跳过规则

例如，README 增加 5 万行，另有 2 行代码修改，默认只按这 2 行代码判断。若修改涉及权限检查，即使只改 1 行也要审查。

1. 起止 Tree 相同直接结束。有变化且 Prompt 包含 [review:force] 时保留完整补丁，包括文档。
2. 普通 Markdown、RST 和 AsciiDoc 单独变更跳过。混合变更先排除这些文档，再计算文件数、变化行数和补丁字节数。报告列出排除项。风险路径、AGENTS.md 和 SKILL.md 等控制文件保留。
3. 风险路径和关键字、代码删除或重命名、复杂任务、控制流和 UI 业务逻辑都触发审查。纯展示修改、能识别的普通整行注释默认跳过。
4. 明确的低风险 Bug 修复默认限 3 个文件、80 行。无法判定的代码继续审查。项目可关闭 skip_simple_bugfix 或 skip_pure_ui。

文档参与构建或具有执行语义时，将对应路径加入项目 high_risk_paths，或在当轮使用强制标记。项目自定义路径列表会替换默认列表。

## 报告示例

完整示例见 [examples/code-review-example.md](examples/code-review-example.md)。报告包含任务元信息、BASE/FINAL Tree、文件统计、P0–P3、已检查与未能检查章节、修复建议和有界的 Reviewer 原始输出。报告使用 UTF-8；同一秒的并发报告会使用 `-02` 等后缀，不覆盖已有文件。

[结构化输出](https://learn.chatgpt.com/docs/non-interactive-mode) 约束每条缺陷的摘要、来源与根因、文件、版本、行号、触发条件、影响、证据、修复方案、回归测试和置信度。插件按 Git 补丁核对 FINAL 新增行或 BASE 删除行，并引用实际变更。定位校验只能确认代码存在，业务判断仍需复核。

空输出、无效 JSON、证据字段缺失、定位不符或输出超过 64 KiB 时，整份审查标记为未完成。报告保留有长度限制的原始输出。只读审查不运行项目测试。

空等级会明确显示“未发现”。Reviewer 失败时，报告会标明审查未完成，不会将失败误报为通过。报告写入失败也不会阻止主任务继续。

## 常见问题

### 插件已安装，但没有记录快照

先确认项目 Hook 功能开启，再在 `/hooks` 中检查并信任插件的 Hook 定义。Codex 不会自动信任新安装的插件 Hook。

### Reviewer 没有运行

本轮可能命中无变化、简单 Bug 修复或纯视觉 UI 跳过规则。Stop Hook 会把分类原因写入 Codex 消息。高风险路径、复杂任务和检测到逻辑行为的 UI Diff 会进入 Review。

### 报告文件出现在 `git status`

报告写入目标仓库的 `.codex/reviews/`，插件不会改写该仓库的 `.gitignore`。如果希望忽略报告，可在目标仓库 `.gitignore` 中添加：

```gitignore
.codex/reviews/
```

### 目标仓库没有 HEAD

任务快照需要 Git 仓库和一个已提交的基线。如果仓库尚无首个提交，插件会安全跳过并返回原因。

### 高风险规则误报或漏报

规则基于 Prompt、路径、Diff 关键词和文件规模，不是完整静态分析。可以调整 `.codex/task-review.json`，也可在任务 Prompt 中加入 `[review:force]`。

## Windows 故障排查

- **找不到 Python：**在 PowerShell 运行 `py -3 --version`。如果失败，安装 Python 3 并启用 Python Launcher；Hook 命令使用 `py -3`。
- **找不到 Git：**运行 `git --version` 并确认 Git for Windows 已加入 `PATH`。
- **Codex 报告 Hook 未信任：**打开 `/hooks`，检查脚本路径与命令后再信任。
- **Review 超时：**检查项目配置的 `review_timeout`，并检查 `codex exec --help` 是否可用。
- **路径包含空格或中文：**Hook 命令会给 `${PLUGIN_ROOT}` 路径加引号，报告使用 UTF-8；仍需确认 Git for Windows 和 Python 使用 UTF-8 环境。

## 本地开发与测试

```powershell
py -3 -m unittest discover -s tests -v
py -3 -m compileall -q codex_task_review hooks tests
```

测试使用临时仓库和假的 Reviewer 结果，不会调用真实 Codex 模型。

## GitHub 发布

本项目已发布在公开 GitHub 仓库中，可供 Codex CLI Marketplace 安装。由于插件包含生命周期 Hooks，它不符合 OpenAI 公共插件目录的提交资格。

本项目仓库地址为 [xie480/Codex_Review_Hook](https://github.com/xie480/Codex_Review_Hook)。如果本地已有克隆仓库，可用以下命令设置远程地址并推送后续提交：

```powershell
git remote set-url origin https://github.com/xie480/Codex_Review_Hook.git
git push -u origin main
```

然后按“安装”章节添加 Marketplace 并安装插件。公开 GitHub 仓库不等于 OpenAI 公共插件目录发布；后者有单独的提交和审核流程，且当前生命周期 Hook 插件不符合该目录的提交条件。

## 许可证

[MIT License](LICENSE)
