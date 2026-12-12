"""PLUGIN_DATA 中按 session 保存未完成任务状态的原子存储。"""

from __future__ import annotations

import hashlib
import json
import os
import tempfile
from pathlib import Path

from .models import TaskIdentity
from .models import TaskState


class TaskStateStore:
    """为每个 Codex session 保存一份可跨 turn 延续的任务快照。"""

    def __init__(
        self,
        data_root: Path,
    ) -> None:
        """设置插件持久化数据根目录。

        Args:
            data_root: Codex 提供的 `PLUGIN_DATA` 目录。
        """

        self.data_root = data_root.expanduser().resolve()
        self.tasks_root = self.data_root / "tasks"

    def path_for(
        self,
        identity: TaskIdentity,
    ) -> Path:
        """根据会话标识生成不可控路径片段的活动任务状态路径。

        Args:
            identity: 由 session_id 和当前 turn_id 组成的任务身份。

        Returns:
            位于 tasks 目录、以 session_id 摘要命名的 JSON 文件路径。
        """

        digest = self._session_digest(identity.session_id)
        return self.tasks_root / f"{digest}.json"

    def save(
        self,
        state: TaskState,
    ) -> None:
        """原子保存任务状态，避免并发读到半写入 JSON。

        Args:
            state: 包含仓库、Tree 和 Prompt 的任务状态。

        Returns:
            无；状态经同目录临时文件和原子替换持久化。

        Raises:
            OSError: 数据目录不可写或磁盘写入失败时抛出。
            ValueError: 状态内容无法序列化为 JSON 时抛出。
        """

        self.tasks_root.mkdir(
            parents=True,
            exist_ok=True,
        )
        state_path = self.path_for(
            state.identity,
        )
        payload = {
            "session_id": state.identity.session_id,
            "turn_id": state.identity.turn_id,
            "repo_root": str(state.repo_root),
            "base_tree": state.base_tree,
            "prompt": state.prompt,
            "created_at": state.created_at,
            "config_version": state.config_version,
        }
        file_descriptor, temporary_name = tempfile.mkstemp(
            prefix=f"{state_path.stem}-",
            suffix=".tmp",
            dir=self.tasks_root,
        )
        temporary_path = Path(temporary_name)

        try:
            with os.fdopen(
                file_descriptor,
                "w",
                encoding="utf-8",
                newline="\n",
            ) as temporary_file:
                json.dump(
                    payload,
                    temporary_file,
                    ensure_ascii=False,
                    separators=(
                        ",",
                        ":",
                    ),
                )
                temporary_file.flush()
                os.fsync(
                    temporary_file.fileno()
                )

            os.replace(
                temporary_path,
                state_path,
            )
        finally:
            temporary_path.unlink(
                missing_ok=True,
            )

    def load(
        self,
        identity: TaskIdentity,
    ) -> TaskState | None:
        """读取并校验当前轮次对应的活动任务状态。

        Args:
            identity: 当前 Stop 或 Interrupt 的会话和轮次身份。

        Returns:
            当前轮次匹配的活动任务状态；缺失、损坏或轮次不匹配时返回 None。
        """

        return self._load(
            identity.session_id,
            expected_turn_id=identity.turn_id,
        )

    def load_for_session(
        self,
        session_id: str,
    ) -> TaskState | None:
        """读取同一会话尚未显式完成的任务，不要求轮次相同。

        Args:
            session_id: Codex 会话标识。

        Returns:
            校验成功的活动任务状态；文件缺失或损坏时返回 None。
        """

        return self._load(session_id)

    def _load(
        self,
        session_id: str,
        expected_turn_id: str | None = None,
    ) -> TaskState | None:
        """读取并校验会话状态，可选检查当前轮次身份。

        Args:
            session_id: Codex 会话标识。
            expected_turn_id: 提供时要求状态属于该轮次。

        Returns:
            校验成功的任务状态；文件缺失、损坏或身份不匹配时返回 None。
        """

        digest = self._session_digest(session_id)
        state_path = self.tasks_root / f"{digest}.json"

        try:
            payload = json.loads(
                state_path.read_text(
                    encoding="utf-8",
                )
            )
        except (
            OSError,
            json.JSONDecodeError,
            UnicodeDecodeError,
        ):
            return None

        if not isinstance(payload, dict):
            return None

        if payload.get("session_id") != session_id:
            return None

        required_fields = (
            "turn_id",
            "repo_root",
            "base_tree",
            "prompt",
            "created_at",
            "config_version",
        )

        if not all(
            isinstance(payload.get(field_name), str)
            for field_name in required_fields
        ):
            return None

        if (
            expected_turn_id is not None
            and payload["turn_id"] != expected_turn_id
        ):
            return None

        return TaskState(
            identity=TaskIdentity(
                session_id,
                payload["turn_id"],
            ),
            repo_root=Path(
                payload["repo_root"],
            ),
            base_tree=payload["base_tree"],
            prompt=payload["prompt"],
            created_at=payload["created_at"],
            config_version=payload["config_version"],
        )

    def remove(
        self,
        identity: TaskIdentity,
    ) -> None:
        """删除指定任务状态，不影响其他 session/turn 文件。

        Args:
            identity: 要删除的任务身份。

        Returns:
            无；只删除仍属于指定 turn 的活动状态。
        """

        if self.load(identity) is not None:
            self.path_for(identity).unlink(missing_ok=True)

    @staticmethod
    def _session_digest(
        session_id: str,
    ) -> str:
        """把会话标识转换为不含用户可控路径片段的文件名。

        Args:
            session_id: Codex 会话标识。

        Returns:
            用作活动任务状态文件名的 SHA-256 摘要。
        """

        return hashlib.sha256(
            session_id.encode(
                "utf-8",
                errors="surrogatepass",
            )
        ).hexdigest()
