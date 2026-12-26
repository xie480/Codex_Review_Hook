# Windows 长路径导致 Reviewer 快照导出失败

## 背景与现象

Codex Task Review 在合并任务后成功分类并生成任务 Diff，但报告状态为 `failed`，提示无法安全运行 Reviewer，导出 FINAL Tree 时找不到深层文件 `aiep/aiep_k12/server/agents/new/skills/releases/2ca20bb34dcf7a68bfcf4b261f3b9f5d7c9bbd34473065ed96f863b2591b7f53/package/examples/arcade-cabinet/arcade-cabinet.css`。Reviewer 没有返回审查文本，因此不能把这次运行视为通过。

## 排查证据

- 两次失败使用了不同的临时目录和 Tree ID，但均在同一归档文件路径失败。第二次截图中的目标 Tree `cdbe2164a2c391f45f57757ec5ec0d11aa6930c4` 可在目标仓库中解析，且包含该 CSS 文件。
- 第一次失败的 FINAL Tree `dc9c68cc5d6f817766777337912fbdda108ec6dd` 同样包含该文件；对 BASE 与 FINAL Tree 的该路径执行 Diff 检查结果为空，说明它不是本次八个变更文件之一。
- 两次错误中从 `C:\Users\Xie\AppData\Local\Temp` 开始的完整目标路径均为 261 个字符。
- 排查时读取到 Windows `LongPathsEnabled=0`。
- `ReviewRunner.run()` 在启动 Codex CLI 前先调用 `GitSnapshotter.export_tree()` 导出整个 FINAL Tree。导出器为归档成员创建父目录后，使用 `Path.write_bytes()` 写文件；这里收到 Windows `FileNotFoundError` 并被包装成 Reviewer 失败。

## 根因判断

已确认 Git Tree 和归档中的目标文件存在。最符合现有证据的根因是 Windows 传统 `MAX_PATH` 限制：绝对路径达到 261 个字符，而当前系统没有启用长路径支持，导致导出器在写入该文件时失败。不同 Tree 和不同临时目录都在同一文件处失败，进一步降低了瞬时清理或 Git 对象缺失的可能性。

本问题发生在隔离 Reviewer 工作区构建阶段，尚未执行 `codex review`。合并任务自身的代码审查结果仍然未知。

## 修改位置

本次只做诊断，没有修改代码。相关实现位于 `codex_task_review/git_snapshot.py` 的 `export_tree()`（创建归档成员路径并写入文件）和 `codex_task_review/reviewer.py` 的 `ReviewRunner.run()`（先导出 FINAL Tree，再启动 Reviewer）。

## 建议方案

先用更短的临时路径解决本次失败，不要求用户修改系统策略：

1. 将 Reviewer 工作区名从 `codex-task-review-{uuid4.hex}` 改为 `ctr-{64位随机十六进制串}`，例如使用标准库 `secrets.token_hex(8)`。
2. 将内部快照目录名从 `final-snapshot` 改为 `snapshot`。这只是临时目录名，不改变 Reviewer 接口或报告格式。
3. 保留当前“尝试创建目录，遇到已存在则重试”的逻辑。目录 `mkdir` 是原子占用检查，能安全处理极低概率的随机名碰撞；不要改用时间戳或 PID 单独命名。
4. 在导出器捕获 Windows `OSError` 时，如果失败路径接近或超过传统 `MAX_PATH`，错误信息指出实际路径长度，并说明可缩短临时目录或启用 Windows 长路径支持。这样更深的路径失败时也不会再只报 `No such file or directory`。

按本次路径测算，工作区分量由 50 个字符降为 20 个，快照目录由 14 个字符降为 8 个；完整路径预计从 261 降到约 225 个字符，在不启用系统长路径的情况下留出约 34 个字符余量。

若将来遇到仓库相对路径本身非常深、缩短临时前缀后仍超过限制，再评估完整的 Windows 扩展路径支持。该路径需要处理绝对路径前缀及其对路径规范化的影响，并覆盖 `pathlib`、符号链接校验、目录创建、子进程工作目录和临时清理；不建议只在某一次 `write_bytes()` 调用前拼接 `\\?\`。

## 验证计划

- 回归用例使用包含上述深层相对路径的 Git Tree，并在 Windows 默认未启用长路径的环境中确认 Tree 导出成功。
- Reviewer 集成用例确认导出后能初始化临时仓库并启动模拟 Reviewer。
- 注入路径过长的 `OSError`，确认报告中的错误包含路径长度和可操作的 Windows 处理建议。
- 验证并发创建临时工作区时，目录名碰撞会重试，临时目录仍在结束后清理。

当前仅完成方案细化；Hook 代码未修改，以上验证尚未执行。
