"""工作区域（对齐 packages/workspace/workspace）。

- `paths`：全限定路径校验、默认标题、realpath 规范化（唯一性 canon）；
- `Workspace`：稳定 uuid 记录 + 目录路径 + 标题 + 有序会话账户；标题替换、会话 attach/
  insertBefore/detach、`status()` 实时目录检查；
- `WorkspaceService`（`ctx.workspaces`）：create/initializeDefault/resolveByPath/list/get/
  delete/insertBefore + 全局归档会话集（`workspace/session-activity` / `workspace/session-stop`
  归档准入）+ 全局置顶会话集（pinSession/unpinSession，pin 顺序最近在前）+ 持久化注册表 +
  `workspace/changed` 变更通知。

载体差异（登记）：上游经 `ctx.storage.domain`（storage-domain 表 + 双写恢复标记 + 单写链）
持久化，并把会话 header-validated 账户过滤；mini 以 JSON 注册表 + `os.replace` 原子发布承载
（无显式 domain `version`；新增 `pinnedSessionIds`/`defaultWorkspaceId` 字段缺省回填空）。
变更通知：上游 `domain/changed` 来自 storage-domain，mini 以自有 `workspace/changed`
ctx 事件承载（frame 形状仍由 workspace-controller 投影）。
"""
from __future__ import annotations

import json
import os
import pathlib
import uuid
from dataclasses import dataclass
from typing import Any, Callable

from ..core.home_paths import dsh_home_path, expand_home_path
from ..core.scope import Context, Service
from .persistence import LoadedWorkspaceRegistry, load_workspace_registry, save_workspace_registry

__all__ = [
    "SessionActivity",
    "SessionActivityItem",
    "SessionActivityKind",
    "SessionActivityKindMap",
    "Workspace",
    "WorkspaceActiveSessionError",
    "WorkspaceActiveSessionsError",
    "WorkspaceArchivedSessionPinError",
    "WorkspaceEnvironmentInvalidError",
    "WorkspaceEnvironmentUnknownError",
    "WorkspaceSessionOwnedError",
    "WorkspaceOrderInvalidError",
    "WorkspaceService",
    "WorkspaceUnknownSessionError",
    "default_workspace_title",
    "directory_resource_paths_for_session",
    "fully_qualified_workspace_path",
    "install_workspaces",
    "realpath_normalize",
]

#: 活动家族键表（对齐上游可合并接口 `SessionActivityKindMap`）：本包声明上游
#: 随产品默认组合装载的 `turn`（Agent registry 归档准入）、`job`（jobs 注册表
#: 归档准入）与 `subagent`（subagent 运行时归档准入）；其余家族由各自 provider
#: 从其 Host/Client 双面共享模块合并自己的键。mini 以 `dict[str, object]` 承载
#: 可合并映射（typert RPC 类型图未承载，见 verified-diffs §2.63/§3.40），三键
#: 在此显式登记。
SessionActivityKindMap = {"turn": object, "job": object, "subagent": object, "schedule": object}

#: 一个活动家族键（对齐上游 `SessionActivityKind`）。
SessionActivityKind = str


@dataclass(frozen=True)
class SessionActivityItem:
    """一个有 per-item 身份家族的活动项（对齐上游 `SessionActivityItem`）。"""

    id: str
    label: str | None = None


@dataclass(frozen=True)
class SessionActivity:
    """会话归档准入下的一条活跃理由（对齐上游 `SessionActivity`）。"""

    kind: SessionActivityKind
    items: list[SessionActivityItem] | None = None


class WorkspaceOrderInvalidError(Exception):
    """注册表排序引用了缺席的工作区（对齐上游 WorkspaceOrderInvalidError）。"""

    def __init__(self, workspace_id: str):
        super().__init__(f'unknown workspace "{workspace_id}"')
        self.workspace_id = workspace_id


class WorkspaceMoveInvalidError(Exception):
    """会话不在工作区的手动顺序里（对齐上游 WorkspaceMoveInvalidError）。"""


class WorkspaceEnvironmentInvalidError(Exception):
    """环境资源非法（目录重复、缺失或不可解析）。"""


class WorkspaceEnvironmentUnknownError(Exception):
    def __init__(self, environment_id: str):
        super().__init__(f'unknown environment "{environment_id}"')
        self.environment_id = environment_id


class WorkspaceSessionOwnedError(Exception):
    def __init__(self, session_id: str, workspace_id: str):
        super().__init__(
            f'session "{session_id}" is already accounted in workspace "{workspace_id}"')
        self.session_id = session_id
        self.workspace_id = workspace_id


class WorkspaceUnknownSessionError(Exception):
    """归档/取消归档引用了注册表未知的会话（对齐上游 WorkspaceUnknownSessionError）。"""

    def __init__(self, session_id: str):
        super().__init__(f'unknown session "{session_id}"')
        self.session_id = session_id


class WorkspaceActiveSessionError(Exception):
    """归档引用的会话被至少一个 `workspace/session-activity` 监听器报告为活跃。

    未写入任何内容；`activity` 指明必须先停止哪些工作（对齐上游
    `WorkspaceActiveSessionError`）。"""

    def __init__(self, session_id: str, activity: list[SessionActivity]):
        kinds = ", ".join(entry.kind for entry in activity)
        super().__init__(
            f'cannot archive session "{session_id}": the session is active ({kinds})')
        self.session_id = session_id
        self.activity = list(activity)


class WorkspaceActiveSessionsError(Exception):
    """`archiveAllSessions` 发现至少一个活跃成员；未写入（对齐上游
    `WorkspaceActiveSessionsError`）。"""

    def __init__(self, workspace_id: str, sessions: list[dict]):
        ids = ", ".join(entry["sessionId"] for entry in sessions)
        super().__init__(
            f"cannot archive the sessions of workspace '{workspace_id}': "
            f"{len(sessions)} session(s) are active ({ids})")
        self.workspace_id = workspace_id
        self.sessions = list(sessions)


class WorkspaceArchivedSessionPinError(Exception):
    """pinSession 引用了归档集中的会话；置顶与归档互斥（对齐上游
    `WorkspaceArchivedSessionPinError`）。"""

    def __init__(self, session_id: str):
        super().__init__(f'cannot pin session "{session_id}": the session is archived')
        self.session_id = session_id


def fully_qualified_workspace_path(path: str) -> bool:
    """路径是否命名一个固定 Host 位置（不依赖进程 cwd/当前盘）。"""
    if os.name != "nt":
        return os.path.isabs(path)
    drive, _ = os.path.splitdrive(path)
    return bool(drive) and os.path.isabs(path)


def default_workspace_title(path: str) -> str:
    """从 canonical 路径派生非空默认标题：末段，否则根拼写。"""
    base = os.path.basename(path)
    if base:
        return base
    drive, tail = os.path.splitdrive(path)
    return (drive + tail) or path


def realpath_normalize(path: str) -> str:
    """realpath 规范化（尾斜杠/`..`/符号链接全解析）；相对路径或不存在 → 抛错。"""
    if not fully_qualified_workspace_path(path):
        raise TypeError(f"Workspace path is not fully qualified: '{path}'")
    return os.path.realpath(path)


def _now_iso() -> str:
    import datetime
    return datetime.datetime.now(datetime.timezone.utc).isoformat().replace("+00:00", "Z")


class Workspace:
    """一个工作区记录（对齐上游 Workspace 消费者接口）。"""

    def __init__(self, service: "WorkspaceService", record: dict):
        self._service = service
        self.id = record["id"]
        self.path = record["path"]
        self._record = record

    @property
    def title(self) -> str:
        return self._record["title"]

    @property
    def createdAt(self) -> str:
        return self._record["createdAt"]

    @property
    def updatedAt(self) -> str:
        return self._record["updatedAt"]

    @property
    def sessionIds(self) -> list:
        return list(self._record["sessionIds"])

    @property
    def defaultEnvironmentId(self) -> str | None:
        env_id = self._record.get("defaultEnvironmentId")
        return env_id if isinstance(env_id, str) else None

    async def set_title(self, title: str) -> None:
        self.set_title_now(title)

    def set_title_now(self, title: str) -> None:
        self._record["title"] = title
        self._service._mutate(self._record)
        self._service._notify("upsert", workspace=self)

    async def attach_session(self, session_id: str) -> None:
        if session_id in self._record["sessionIds"]:
            return
        if not self._service._known_session(session_id):
            raise ValueError(f"unknown session: {session_id}")
        owner = self._service.resolve_by_session(session_id)
        if owner is not None and owner.id != self.id:
            raise WorkspaceSessionOwnedError(session_id, owner.id)
        self._record["sessionIds"].insert(0, session_id)
        self._service._mutate(self._record)
        self._service._notify("upsert", workspace=self)

    async def insert_session_before(self, session_id: str,
                                    before_session_id: str | None = None) -> None:
        self.insert_session_before_now(session_id, before_session_id)

    def insert_session_before_now(self, session_id: str,
                                  before_session_id: str | None = None) -> None:
        ids = self._record["sessionIds"]
        if session_id not in ids:
            raise WorkspaceMoveInvalidError(
                f"session {session_id} is not accounted in this workspace")
        if before_session_id is not None and before_session_id not in ids:
            raise WorkspaceMoveInvalidError(
                f"anchor {before_session_id} is not accounted in this workspace")
        ids.remove(session_id)
        if before_session_id is None:
            ids.append(session_id)
        else:
            ids.insert(ids.index(before_session_id), session_id)
        self._service._mutate(self._record)
        self._service._notify("upsert", workspace=self)

    async def detach_session(self, session_id: str) -> None:
        ids = self._record["sessionIds"]
        if session_id not in ids:
            return
        ids.remove(session_id)
        self._service._mutate(self._record)
        self._service._notify("upsert", workspace=self)

    def status(self) -> str:
        return "ok" if os.path.isdir(self.path) else "missing-dir"


class WorkspaceService(Service):
    """工作区注册表（`ctx.workspaces`）。"""

    provide = "workspaces"

    def __init__(
        self,
        ctx: Context,
        *,
        root: str | None = None,
        storage_root: str | None = None,
    ):
        super().__init__(ctx, "workspaces")
        base = root or os.path.join(os.path.expanduser("~"), ".miniharness")
        self._file = os.path.join(base, "workspaces.json")
        self._storage_root = expand_home_path(
            storage_root if storage_root is not None else dsh_home_path("storages"))
        self._registry: LoadedWorkspaceRegistry | None = None
        self._environments: dict[str, dict] = {}
        self._records: dict = {}
        self._order: list[str] = []
        self._archived: list[str] = []
        self._pinned: list[str] = []
        self._default_workspace_id: str | None = None
        self._load()

    # ---------- 持久化 ----------

    def _load(self) -> None:
        loaded = load_workspace_registry(
            legacy_file=self._file,
            storage_root=self._storage_root,
        )
        self._registry = loaded
        self._environments = dict(loaded.environments)
        self._records = dict(loaded.records)
        self._order = list(loaded.order)
        self._archived = list(loaded.archived_session_ids)
        self._pinned = list(loaded.pinned_session_ids)
        self._default_workspace_id = loaded.default_workspace_id
        self._ensure_environment_accounts()

    def _ensure_environment_accounts(self) -> None:
        for workspace_id, row in self._records.items():
            env_id = row.get("defaultEnvironmentId")
            if not isinstance(env_id, str) or env_id == "":
                env_id = f"{workspace_id}-env"
                row["defaultEnvironmentId"] = env_id
            path = row.get("path")
            if not isinstance(path, str):
                continue
            created = row.get("createdAt") or _now_iso()
            updated = row.get("updatedAt") or created
            if env_id not in self._environments:
                self._environments[env_id] = {
                    "resources": [{"kind": "dir", "path": path}],
                    "createdAt": created,
                    "updatedAt": updated,
                }

    def _flush(self) -> None:
        loaded = LoadedWorkspaceRegistry(
            mode=self._registry.mode if self._registry is not None else "legacy",
            records=self._records,
            order=self._order,
            archived_session_ids=self._archived,
            pinned_session_ids=self._pinned,
            default_workspace_id=self._default_workspace_id,
            environments=self._environments,
            legacy_file=self._file,
            domain_file=(
                self._registry.domain_file
                if self._registry is not None
                else os.path.join(self._storage_root, "workspace.json")
            ),
        )
        save_workspace_registry(loaded)
        if self._registry is not None:
            self._registry = loaded

    def _mutate(self, record: dict) -> None:
        record["updatedAt"] = _now_iso()
        env_id = record.get("defaultEnvironmentId")
        if isinstance(env_id, str) and env_id in self._environments:
            self._environments[env_id] = {
                **self._environments[env_id],
                "resources": [{"kind": "dir", "path": record["path"]}],
                "updatedAt": record["updatedAt"],
            }
        self._flush()

    def _session_cwd(self, session_id: str) -> str | None:
        store = self.ctx.get("sessions")
        session = store.get(session_id) if store is not None else None
        if session is None:
            return None
        return (getattr(session, "meta", {}) or {}).get("cwd")

    def _known_session(self, session_id: str) -> bool:
        store = self.ctx.get("sessions")
        return store is not None and store.get(session_id) is not None

    def _stored_headers(self) -> list:
        """持久化层已落盘的会话 header（无 persistence 服务 → 空）。"""
        persistence = self.ctx.get("sessionPersistence")
        if persistence is None:
            return []
        return list(persistence.list_headers() or [])

    def _notify(self, kind: str, **payload: Any) -> None:
        self.ctx.emit("workspace/changed", {"kind": kind, **payload})

    # ---------- 公共面 ----------

    async def create(self, path: str, title: str | None = None) -> Workspace:
        return self.create_now(path, title)

    def create_now(self, path: str, title: str | None = None) -> Workspace:
        canonical = realpath_normalize(path)
        if not os.path.isdir(canonical):
            raise FileNotFoundError(canonical)
        workspace_id = uuid.uuid4().hex
        created_at = _now_iso()
        env_id = f"{workspace_id}-env"
        record = {
            "id": workspace_id,
            "path": canonical,
            "title": title if title is not None else default_workspace_title(canonical),
            "sessionIds": [],
            "createdAt": created_at,
            "updatedAt": created_at,
            "defaultEnvironmentId": env_id,
        }
        self._environments[env_id] = {
            "resources": [{"kind": "dir", "path": canonical}],
            "createdAt": created_at,
            "updatedAt": created_at,
        }
        self._records[record["id"]] = record
        self._order.append(record["id"])
        self._flush()
        workspace = Workspace(self, record)
        self._notify("upsert", workspace=workspace)
        return workspace

    async def initialize_default(self, resolve_directory: Callable[[], Any]) -> Workspace | None:
        """仅当注册表与会话历史皆空时创建/登记默认工作区（对齐上游 initializeDefault）。

        重复请求复用其持久身份；该登记被删除后永久禁用自动创建。`resolve_directory`
        返回 `{path, title}`，仅在符合创建条件时调用；目录以递归创建，随后 realpath
        规范化。等待 I/O 期间可能有会话起步——解析后复核，有则放弃。
        """
        if self._default_workspace_id is not None:
            record = self._records.get(self._default_workspace_id)
            return Workspace(self, record) if record is not None else None
        store = self.ctx.get("sessions")
        if store is None:
            raise RuntimeError(
                "default Workspace initialization requires the Session store")
        if self._order or self._archived or store.list() or self._stored_headers():
            return None
        resolved = await resolve_directory()
        path = resolved["path"]
        title = resolved["title"]
        if not fully_qualified_workspace_path(path):
            raise TypeError(f"Workspace path is not fully qualified: '{path}'")
        os.makedirs(path, exist_ok=True)
        canonical = realpath_normalize(path)
        # 目录准备等待 I/O 期间可能有会话起步（对齐上游复核）。
        if store.list() or self._stored_headers():
            return None
        workspace = self.create_now(canonical, title)
        self._default_workspace_id = workspace.id
        self._flush()
        return workspace

    def resolve_by_path(self, path: str) -> Workspace | None:
        """按主目录解析注册顺序中首个工作区（对齐上游 resolveByPath）。"""
        matches = self.find_by_main_directory(path)
        return matches[0] if matches else None

    def find_by_main_directory(self, directory: str) -> list[Workspace]:
        """主目录物理路径匹配的全部工作区（注册顺序）。"""
        try:
            canonical = realpath_normalize(directory)
        except (TypeError, OSError):
            return []
        matches: list[Workspace] = []
        for workspace in self.list():
            try:
                ws_path = realpath_normalize(workspace.path)
            except (TypeError, OSError):
                ws_path = workspace.path
            if ws_path == canonical:
                matches.append(workspace)
        return matches

    def get_environment(self, environment_id: str) -> dict | None:
        env = self._environments.get(environment_id)
        return dict(env) if isinstance(env, dict) else None

    def environment_ids(self) -> list[str]:
        return list(self._environments.keys())

    def check_resources_now(self, resources: list[dict]) -> list[str]:
        unavailable: list[str] = []
        for resource in resources:
            if not isinstance(resource, dict) or resource.get("kind") != "dir":
                unavailable.append("")
                continue
            path = resource.get("path")
            if not isinstance(path, str):
                unavailable.append("")
                continue
            try:
                canonical = realpath_normalize(path)
            except (TypeError, OSError):
                unavailable.append(path)
                continue
            if not os.path.isdir(canonical):
                unavailable.append(path)
        return unavailable

    def set_environment_resources_now(self, environment_id: str,
                                      resources: list[dict]) -> dict:
        if environment_id not in self._environments:
            raise WorkspaceEnvironmentUnknownError(environment_id)
        if not isinstance(resources, list) or not resources:
            raise WorkspaceEnvironmentInvalidError(
                "an environment needs at least one directory")
        stored_paths = {
            row.get("path")
            for row in self._environments[environment_id].get("resources") or []
            if isinstance(row, dict)
        }
        normalized: list[dict] = []
        seen: set[str] = set()
        for resource in resources:
            if not isinstance(resource, dict) or resource.get("kind") != "dir":
                raise WorkspaceEnvironmentInvalidError(
                    "environment resources must be directory entries")
            path = resource.get("path")
            if not isinstance(path, str) or path == "":
                raise WorkspaceEnvironmentInvalidError(
                    "environment directory path must be a non-empty string")
            if path in stored_paths:
                canonical = path
            else:
                canonical = realpath_normalize(path)
            if canonical in seen:
                raise WorkspaceEnvironmentInvalidError(
                    f"environment directory {canonical!r} is listed twice")
            seen.add(canonical)
            normalized.append({"kind": "dir", "path": canonical})
        main_path = normalized[0]["path"]
        updated_at = _now_iso()
        self._environments[environment_id] = {
            "resources": normalized,
            "createdAt": self._environments[environment_id].get("createdAt", updated_at),
            "updatedAt": updated_at,
        }
        owner: Workspace | None = None
        for workspace in self.list():
            if workspace.defaultEnvironmentId == environment_id:
                owner = workspace
                break
        if owner is not None:
            owner._record["path"] = main_path
            owner._record["updatedAt"] = updated_at
            self._records[owner.id] = owner._record
            self._flush()
            self._notify("environment", environmentId=environment_id,
                         environment=self._environments[environment_id])
            self._notify("upsert", workspace=owner)
        else:
            self._flush()
            self._notify("environment", environmentId=environment_id,
                         environment=self._environments[environment_id])
        return dict(self._environments[environment_id])

    def list(self) -> list:
        ordered = [self._records[wid] for wid in self._order if wid in self._records]
        return [Workspace(self, record) for record in ordered]

    def ids(self) -> list[str]:
        return [wid for wid in self._order if wid in self._records]

    def get(self, workspace_id: str) -> Workspace | None:
        record = self._records.get(workspace_id)
        return Workspace(self, record) if record is not None else None

    def resolve_by_session(self, session_id: str) -> Workspace | None:
        for workspace in self.list():
            if session_id in workspace.sessionIds:
                return workspace
        return None

    async def remove(self, workspace_id: str) -> None:
        if self._records.pop(workspace_id, None) is None:
            raise KeyError(workspace_id)
        self._order = [wid for wid in self._order if wid != workspace_id]
        self._flush()
        self._notify("remove", workspaceId=workspace_id)

    def delete(self, workspace_id: str) -> bool:
        """删除注册（保留目录与会话）；缺席返回 False（对齐上游 delete）。"""
        if self._records.pop(workspace_id, None) is None:
            return False
        self._order = [wid for wid in self._order if wid != workspace_id]
        self._flush()
        self._notify("remove", workspaceId=workspace_id)
        return True

    def insert_before(self, workspace_id: str, before_workspace_id: str | None = None) -> list[str]:
        """把工作区移到锚点之前（DOM insertBefore 语义）；返回完整顺序。"""
        if workspace_id not in self._records:
            raise WorkspaceOrderInvalidError(workspace_id)
        if before_workspace_id is not None and before_workspace_id not in self._records:
            raise WorkspaceOrderInvalidError(before_workspace_id)
        order = self.ids()
        order.remove(workspace_id)
        if before_workspace_id is None:
            order.append(workspace_id)
        else:
            order.insert(order.index(before_workspace_id), workspace_id)
        self._order = order
        self._flush()
        self._notify("order", workspaceIds=list(order))
        return order

    # ---------- 归档会话集 ----------

    @property
    def archivedSessionIds(self) -> list[str]:
        return list(self._archived)

    async def archive_session(self, session_id: str,
                              options: dict | None = None) -> None:
        """持久归档一个会话（对齐上游 archiveSession）。

        会话必须存在；其工作区归属（或缺失）无关。无 `stopActivity` 时还须不活跃：
        `workspace/session-activity` waterfall 询问一次，任何报告的活动在写入前以
        `WorkspaceActiveSessionError` 拒绝。带 `stopActivity` 则跳过活动检查、写入后
        再请 `workspace/session-stop` provider 停止该会话的工作（归档集是持久事实，
        provider 的 pre-step 闸读它，故唤醒已被阻断）。归档在同一持久写入中丢弃该
        会话的 pin。已归档 id 无写入、无询问、无停止地直接返回。
        """
        options = options or {}
        if session_id in self._archived:
            return
        if not self._known_session(session_id):
            raise WorkspaceUnknownSessionError(session_id)
        if options.get("stopActivity") is not True:
            activity = await self.ctx.awaterfall(
                "workspace/session-activity", {"sessionId": session_id},
                base=lambda _payload: [])
            if activity:
                raise WorkspaceActiveSessionError(session_id, list(activity))
        self._archived.append(session_id)
        had_pin = session_id in self._pinned
        if had_pin:
            self._pinned.remove(session_id)
        self._flush()
        self._notify("archived", archivedSessionIds=list(self._archived))
        if had_pin:
            self._notify("pinned", pinnedSessionIds=list(self._pinned))
        if options.get("stopActivity") is True:
            await self._stop_session_activity(session_id)

    async def _stop_session_activity(self, session_id: str) -> None:
        """请每个 provider 停止；provider 失败记日志，绝不成为保留可见的理由。"""
        try:
            await self.ctx.aparallel("workspace/session-stop", {"sessionId": session_id})
        except Exception as error:  # noqa: BLE001 - 停止失败不撤销归档
            logger = self.ctx.logger
            if logger is not None:
                logger.warn(
                    f"workspace: stopping session '{session_id}' for archive failed: {error}")

    def unarchive_session(self, session_id: str) -> None:
        if session_id in self._archived:
            self._archived.remove(session_id)
            self._flush()
            self._notify("archived", archivedSessionIds=list(self._archived))

    async def archive_all_sessions(self, workspace_id: str) -> list[str] | None:
        """归档工作区名下全部未归档会话（对齐上游 archiveAllSessions）。"""
        entity = self.get(workspace_id)
        if entity is None:
            return None
        archived_set = set(self._archived)
        candidates = [sid for sid in entity.sessionIds if sid not in archived_set]
        if not candidates:
            return []
        active: list[dict] = []
        for session_id in candidates:
            activity = await self.ctx.awaterfall(
                "workspace/session-activity", {"sessionId": session_id},
                base=lambda _payload: [])
            if activity:
                active.append({"sessionId": session_id, "activity": list(activity)})
        if active:
            raise WorkspaceActiveSessionsError(workspace_id, active)
        added = set(candidates)
        self._archived.extend(candidates)
        had_pins = [sid for sid in self._pinned if sid in added]
        if had_pins:
            self._pinned = [sid for sid in self._pinned if sid not in added]
        self._flush()
        self._notify("archived", archivedSessionIds=list(self._archived))
        if had_pins:
            self._notify("pinned", pinnedSessionIds=list(self._pinned))
        return candidates

    # ---------- 置顶会话集 ----------

    @property
    def pinnedSessionIds(self) -> list[str]:
        """全局 pin 集，按 pin 顺序（最近置顶在前）（对齐上游 pinnedSessionIds）。"""
        return list(self._pinned)

    async def pin_session(self, session_id: str) -> None:
        """持久置顶一个会话，前插进全局 pin 集（对齐上游 pinSession）。

        会话必须存在且未被归档；已置顶 id 无写入、无重排地返回。
        """
        if session_id in self._pinned:
            return
        if session_id in self._archived:
            raise WorkspaceArchivedSessionPinError(session_id)
        if not self._known_session(session_id):
            raise WorkspaceUnknownSessionError(session_id)
        self._pinned.insert(0, session_id)
        self._flush()
        self._notify("pinned", pinnedSessionIds=list(self._pinned))

    async def unpin_session(self, session_id: str) -> None:
        """从全局 pin 集丢弃一个会话（对齐上游 unpinSession）。

        取消置顶不做存在性检查（删除 id 无法引入未知 id），故会话已不在的条目
        仍能解析；未置顶 id 无写入地返回。
        """
        if session_id not in self._pinned:
            return
        self._pinned.remove(session_id)
        self._flush()
        self._notify("pinned", pinnedSessionIds=list(self._pinned))


def directory_resource_paths_for_session(
    registry: WorkspaceService | None, session_id: str,
) -> list[str]:
    """会话所属工作区环境的 `dir` 资源路径；无多资源时回退工作区根路径。"""
    if registry is None:
        return []
    workspace = registry.resolve_by_session(session_id)
    if workspace is None:
        return []
    env_id = workspace.defaultEnvironmentId
    if env_id:
        env = registry.get_environment(env_id)
        if env is not None:
            paths: list[str] = []
            for resource in env.get("resources") or []:
                if (isinstance(resource, dict) and resource.get("kind") == "dir"
                        and isinstance(resource.get("path"), str) and resource["path"] != ""):
                    paths.append(resource["path"])
            if paths:
                return paths
    return [workspace.path] if workspace.path else []


def install_workspaces(
    ctx: Context,
    *,
    root: str | None = None,
    storage_root: str | None = None,
) -> WorkspaceService:
    """幂等装配工作区注册表（`ctx.workspaces`）。"""
    existing = ctx.get("workspaces")
    if existing is not None:
        return existing
    return WorkspaceService(ctx, root=root, storage_root=storage_root)
