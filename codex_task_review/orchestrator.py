"""把 Hook 输入连接到快照、状态保存与 Diff 获取流程。"""

from __future__ import annotations

from datetime import datetime
from datetime import timezone
from pathlib import Path

from .classifier import classify_task, review_scope
from .config import InvalidReviewConfigError
from .config import ReviewConfig
from .git_snapshot import GitRepository
from .git_snapshot import GitRepositoryError
from .git_snapshot import GitSnapshotter
from .hook_io import HookInput
from .hook_io import HookOutput
from .models import TaskState
from .report import ReportWriteError
from .report import ReviewReportWriter
from .report_format import format_session_feedback
from .reviewer import ReviewRunner
from .state import TaskStateStore
from .task_protocol import FOLLOW_UP_PROMPT_SEPARATOR
from .task_protocol import TASK_COMPLETION_INSTRUCTION
from .task_protocol import TASK_COMPLETION_MARKER


class TaskOrchestrator:
    """执行任务开始/结束 Hook 的安全最小生命周期。"""

    def __init__(
        self,
        data_root: Path,
        review_runner: ReviewRunner | None = None,
        report_writer: ReviewReportWriter | None = None,
    ) -> None:
        """初始化插件状态目录。

        Args:
            data_root: Codex 提供的 `PLUGIN_DATA` 持久化目录。
            review_runner: 可选的 Reviewer 执行器，便于离线测试和复用。
            report_writer: 可选的报告写入器，便于离线测试和复用。
        """

        self.state_store = TaskStateStore(data_root)
        self.review_runner = (
            review_runner
            if review_runner is not None
            else ReviewRunner()
        )
        self.report_writer = (
            report_writer
            if report_writer is not None
            else ReviewReportWriter()
        )

    def handle_user_prompt_submit(
        self,
        hook_input: HookInput,
    ) -> HookOutput:
        """捕获任务开始 Tree 并保存到隔离状态文件。

        Args:
            hook_input: 已校验的 UserPromptSubmit Hook 输入。

        Returns:
            记录成功、非 Git 目录或失败时的安全 Hook 输出。
        """

        try:
            repository = GitRepository.find(hook_input.cwd)
            existing_task = self.state_store.load_for_session(
                hook_input.identity.session_id,
            )

            if (
                existing_task is not None
                and existing_task.repo_root.resolve() == repository.root
            ):
                prompt = existing_task.prompt
                if existing_task.identity.turn_id != hook_input.identity.turn_id:
                    prompt += FOLLOW_UP_PROMPT_SEPARATOR + hook_input.prompt

                task_state = TaskState(
                    identity=hook_input.identity,
                    repo_root=existing_task.repo_root,
                    base_tree=existing_task.base_tree,
                    prompt=prompt,
                    created_at=existing_task.created_at,
                    config_version=existing_task.config_version,
                )
                self.state_store.save(task_state)
                return HookOutput(
                    "recorded",
                    "task_continued",
                    "已沿用未完成任务的起始快照，并记录本轮请求",
                    hook_event_name="UserPromptSubmit",
                    additional_context=TASK_COMPLETION_INSTRUCTION,
                )

            if existing_task is not None:
                self.state_store.remove(existing_task.identity)

            snapshot = GitSnapshotter(repository).capture()
            task_state = TaskState(
                identity=hook_input.identity,
                repo_root=repository.root,
                base_tree=snapshot.tree_id,
                prompt=hook_input.prompt,
                created_at=datetime.now(timezone.utc).isoformat(),
            )
            self.state_store.save(task_state)
        except GitRepositoryError as error:
            return HookOutput(
                "skipped",
                "snapshot_failed",
                str(error),
            )
        except OSError as error:
            return HookOutput(
                "skipped",
                "state_write_failed",
                f"无法保存任务快照状态: {error}",
            )

        return HookOutput(
            "recorded",
            "snapshot_recorded",
            f"已记录任务开始快照（{snapshot.tree_id}）",
            hook_event_name="UserPromptSubmit",
            additional_context=TASK_COMPLETION_INSTRUCTION,
        )

    def handle_stop(
        self,
        hook_input: HookInput,
    ) -> HookOutput:
        """读取任务状态并获取同一仓库中的最终 Tree 与精确 Diff。

        Args:
            hook_input: 已校验的 Stop Hook 输入。

        Returns:
            跳过、完成 Review 或失败降级时的安全 Hook 输出。
        """

        task_state = self.state_store.load(
            hook_input.identity,
        )

        if task_state is None:
            return HookOutput(
                "skipped",
                "missing_task_state",
                "未找到本轮任务开始快照；为避免混入其他修改，未执行 Git Diff",
            )

        if not hook_input.last_assistant_message.rstrip().endswith(
            TASK_COMPLETION_MARKER,
        ):
            return HookOutput(
                "deferred",
                "task_not_complete",
                "未检测到任务完成标记；已保留起始快照，暂不运行 Review",
            )

        try:
            repository = GitRepository.find(
                hook_input.cwd,
            )

            if repository.root != task_state.repo_root.resolve():
                self.state_store.remove(
                    hook_input.identity,
                )
                return HookOutput(
                    "skipped",
                    "repository_changed",
                    "任务开始和结束时的 Git 仓库不同，未生成 Diff",
                )

            snapshotter = GitSnapshotter(repository)
            final_snapshot = snapshotter.capture()
            if final_snapshot.tree_id == task_state.base_tree:
                self.state_store.remove(hook_input.identity)
                return HookOutput("skipped", "no_changes", "本轮没有代码变化，无需启动 Review")
            diff_result = snapshotter.diff(
                task_state.base_tree,
                final_snapshot.tree_id,
            )
        except (
            GitRepositoryError,
            OSError,
        ) as error:
            self.state_store.remove(
                hook_input.identity,
            )
            return HookOutput(
                "skipped",
                "snapshot_failed",
                f"无法安全获取任务结束 Diff: {error}",
            )

        if diff_result.is_empty:
            self.state_store.remove(
                hook_input.identity,
            )
            return HookOutput(
                "skipped",
                "no_changes",
                "本轮没有代码变化，无需启动 Review",
            )

        try:
            config = ReviewConfig.from_repo(
                repository.root,
            )
        except InvalidReviewConfigError as error:
            self.state_store.remove(
                hook_input.identity,
            )
            return HookOutput(
                "review_failed",
                "invalid_review_config",
                f"Reviewer 配置无效，未启动审查，主任务继续：{error}",
            )

        diff_result = review_scope(task_state.prompt, diff_result, config)
        classification = classify_task(
            task_state.prompt,
            diff_result,
            config,
        )

        if not classification.should_review:
            self.state_store.remove(
                hook_input.identity,
            )
            return HookOutput(
                "skipped",
                classification.kind,
                classification.reason,
            )

        review_result = self.review_runner.run(
            repository.root,
            final_snapshot.tree_id,
            diff_result,
            task_state.prompt,
            config,
        )

        if review_result.status not in {
            "completed",
            "failed",
        }:
            self.state_store.remove(
                hook_input.identity,
            )
            return HookOutput(
                "skipped",
                "review_skipped",
                review_result.error or "Reviewer 本次未运行",
            )

        try:
            report_path = self.report_writer.write(
                repository.root,
                config,
                task_state,
                diff_result,
                classification,
                review_result,
            )
        except ReportWriteError as error:
            self.state_store.remove(
                hook_input.identity,
            )
            return HookOutput(
                "review_failed",
                "report_write_failed",
                (
                    f"Review 已结束；报告写入失败：{error}；"
                    "审查结论如下：\n"
                    + format_session_feedback(
                        review_result,
                        report_error=str(error),
                    )
                ),
            )

        self.state_store.remove(
            hook_input.identity,
        )

        if review_result.status == "completed":
            return HookOutput(
                "reviewed",
                "review_completed",
                (
                    "已完成只读 Review；"
                    f"{classification.reason}；"
                    f"覆盖 {classification.changed_files} 个文件、"
                    f"{classification.changed_lines} 行变化；"
                    "审查摘要：\n"
                    + format_session_feedback(
                        review_result,
                        report_path,
                    )
                ),
            )

        if review_result.status == "failed":
            return HookOutput(
                "review_failed",
                "review_failed",
                (
                    "只读 Review 未完成；"
                    f"{review_result.error or '未知 Reviewer 错误'}；"
                    "审查摘要：\n"
                    + format_session_feedback(
                        review_result,
                        report_path,
                    )
                ),
            )

    @staticmethod
    def load_config(
        repo_root: Path,
    ) -> ReviewConfig:
        """读取项目配置，供后续分类与审查阶段复用。

        Args:
            repo_root: 当前仓库根目录。

        Returns:
            项目级 Review 配置或默认配置。
        """

        return ReviewConfig.from_repo(repo_root)
