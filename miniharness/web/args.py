"""web 路由层统一 `{args}` 边界校验（对齐上游 typert gateway 边界语义）。

对齐 `packages/api/gateway/src/index.ts` `assertExactArguments`（:1112-1138）+ `decode`
（:1140-1162）在 JSON 边界上对每个 Remote 方法的参数做两件事：

  * 字段集合精确匹配：缺 required / 多 unexpected → `gateway/arguments-invalid`，
    消息 `args fields do not match the descriptor: missing "x"; unexpected "y"`
    （missing 子句在前，`JSON.stringify` 双引号，`; ` 连接）。
  * 顶层字段 JSON 类型校验：类型错 → `gateway/input-invalid`，
    消息 `wire field "x" failed boundary validation`。

两者都是 `TypertGatewayFaultDetails = {endpoint, field?}`（remote-error-codes.ts）：
`arguments-invalid` 只带 `endpoint`，`input-invalid` 额外带 `field`。完整 wire 消息
在调用方头上加前缀 `typert gateway: <endpoint>: `（对齐 index.ts TypertGatewayError
`typert gateway: ${endpoint}: ${message}`）。

设计口径：本层只做「字段集合 + 顶层 JSON 类型」的边界准入；枚举（mode）、范围
（非负 int / -1 界 / 正整数）、非空字符串、跨字段语义（create workspaceId+cwd 互斥）
留在 handler 以业务码表达（对齐上游把业务语义留在 session-controller 而非 gateway）。
嵌套对象（content / address / action）只校验其是 object/array，不做深层结构校验
——深层语义由 handler 的既有校验承担。

**Typert wire（对齐 gateway `assertExactArguments`）**：`@Remote` 方法的 JSON 形参在
wire 上用 **参数名** 作 `args` 的键——单参且名为 `request` 时必须是
`args: { request: <RequestType> }`，**不得**把 `SessionCreateRequest` 等字段扁平淡
进 `args` 顶层。例外：多形参或形参名非 `request`（如 `directoryPicker/list` 的
`path`）按 controller 签名保留顶层键。内层字段集来自
`packages/api/session-controller/src/types.ts` 等（`?` → optional）。
"""
from __future__ import annotations

import json
from typing import Any

__all__ = [
    "BoundaryReject",
    "canonical_endpoint",
    "normalize_typert_request_args",
    "validate_args",
    "boundary_error_message",
    "wrap_typert_request",
]

STR = "str"
INT = "int"
BOOL = "bool"
OBJ = "object"
ARR = "array"
STR_OR_NULL = "str|null"


class BoundaryReject(Exception):
    """路由层边界拒绝：dispatch / open_stream 捕获后折进 RPC/流错误。

    @param code - `gateway/arguments-invalid` 或 `gateway/input-invalid`。
    @param message - 去掉 `typert gateway: <endpoint>: ` 前缀的内层原因。
    @param details - `TypertGatewayFaultDetails`（{endpoint, field?}）。
    """

    def __init__(self, code: str, message: str, details: dict):
        self.code = code
        self.message = message
        self.details = details


#: 每方法参数规格：字段 → (类型, required)。类型见模块级 STR/INT/OBJ/ARR。
_SPECS: dict[str, dict[str, tuple[str, bool]]] = {
    # session/*（除 control）与 workspace/* 多数 unary：`args` 仅 `{request: …}`，
    # 见 `_TYPERT_REQUEST_BODY` + `_apply_typert_request_wire_specs`。
    "models/catalog": {},
    "models/initializeDefaultModel": {},
    "desktopFiles/canOpen": {},
    "desktopFiles/open": {
        "action": (STR, False),
        "application": (STR, False),
        "path": (STR, True),
    },
    "desktopFiles/applications": {
        "path": (STR, True),
    },
    "session/control": {},
    "pluginInventory/list": {},
    # plugin-manager（packages/boot/plugin-manager）：列举/启停 + Python
    # path/python 安装预检；npm/git/tarball 预检拒绝。
    "pluginManager/listPlugins": {},
    "pluginManager/setPluginEnabled": {
        "id": (STR, True),
        "enabled": (BOOL, True),
    },
    "pluginManager/inspect": {
        "spec": (STR, True),
        "options": (OBJ, False),
    },
    "pluginManager/installBundle": {
        "spec": (STR, True),
        "enabled": (BOOL, False),
        "saveExact": (BOOL, False),
        "requestId": (STR, False),
        "approvedBuilds": (ARR, False),
        "registry": (STR, False),
        "expected": (OBJ, False),
    },
    "pluginManager/cancelInstall": {
        "requestId": (STR, True),
    },
    "pluginManager/waitForInstall": {
        "requestId": (STR, True),
    },
    "pluginManager/listBundles": {
        "names": (ARR, False),
    },
    "pluginManager/listVersionExemptions": {},
    "pluginManager/setVersionExemption": {
        "packageVersion": (STR, True),
        "runtimeVersion": (STR, True),
        "enabled": (BOOL, True),
        "acceptRisk": (BOOL, False),
    },
    "pluginManager/registries": {},
    "pluginManager/listVersions": {
        "name": (STR, True),
        "registry": (STR, False),
    },
    "pluginManager/readBundleDetail": {
        "name": (STR, True),
        "language": (STR, True),
        "options": (OBJ, False),
    },
    "pluginManager/removeBundle": {
        "name": (STR, True),
    },
    "pluginManager/setBundleEnabled": {
        "name": (STR, True),
        "enabled": (BOOL, True),
    },
    "pluginManager/updateBundle": {
        "name": (STR, True),
        "version": (STR, True),
        "registry": (STR, False),
        "spec": (STR, False),
        "requestId": (STR, False),
        "approvedBuilds": (ARR, False),
    },
    "dynamicCordisRunner/inventory": {},
    "dynamicCordisRunner/runHostHalf": {
        "agentId": (STR, True),
        "pluginId": (STR, True),
        "packageId": (STR, False),
        "mode": (STR, False),
        "requestId": (STR_OR_NULL, False),
        "approveFutureVersions": (BOOL, False),
    },
    "dynamicCordisRunner/getClientCode": {
        "agentId": (STR, True),
        "pluginId": (STR, True),
        "pluginRunId": (STR, True),
    },
    "dynamicCordisRunner/invoke": {
        "pluginId": (STR, True),
        "pluginRunId": (STR, True),
        "method": (STR, True),
        "args": (OBJ, False),
    },
    "dynamicCordisRunner/stopFromPanel": {
        "agentId": (STR, True),
        "pluginId": (STR, True),
    },
    "dynamicCordisRunner/undefineFromPanel": {
        "agentId": (STR, True),
        "pluginId": (STR, True),
    },
    "dynamicCordisRunner/syncInspectManifest": {
        "providers": (ARR, True),
    },
    "dynamicCordisRunner/resolveInspectQuery": {
        "agentId": (STR, True),
        "requestId": (STR, True),
        "resolution": (OBJ, True),
    },
    "dynamicCordisRunner/resolveRequestRun": {
        "requestId": (STR, True),
        "resolution": (OBJ, True),
    },
    "dynamicCordisRunner/settleUserRun": {
        "agentId": (STR, True),
        "pluginId": (STR, True),
        "resolution": (OBJ, True),
    },
    "dynamicCordisRunner/reportRenderFailure": {
        "agentId": (STR, True),
        "pluginId": (STR, True),
        "pluginRunId": (STR, True),
        "failure": (OBJ, True),
    },
    "dynamicCordisRunner/reportClientGuardFailure": {
        "agentId": (STR, True),
        "pluginId": (STR, True),
        "pluginRunId": (STR, True),
        "failure": (OBJ, True),
    },
    "remoteConnection/status": {
        "id": (STR_OR_NULL, True),
    },
    "remoteConnection/create": {},
    "remoteConnection/loginUrl": {},
    "remoteConnection/cancel": {
        "id": (STR, True),
    },
    "remoteConnection/pairingRequests": {},
    "remoteConnection/decidePairing": {
        "id": (STR, True),
        "decision": (STR, True),
    },
    "actionCards/act": {
        "agentId": (STR, True),
        "cardId": (STR, True),
        "verb": (STR, True),
        "payload": (OBJ, False),
    },
    "actionCards/describe": {
        "agentId": (STR, True),
        "cardId": (STR, True),
    },
    "mcpManager/previewImport": {
        "path": (STR, True),
    },
    "mcpManager/probe": {
        "name": (STR, True),
    },
    "mcpManager/restart": {
        "name": (STR, True),
    },
    "subagents/prompt": {
        "requestId": (STR, True),
        "childSessionId": (STR, True),
        "delivery": (STR, True),
        "content": (ARR, True),
        "clientTimeZone": (STR, False),
    },
    "subagents/interruptByUser": {
        "childSessionId": (STR, True),
    },
    "subagents/selectModelByUser": {
        "childSessionId": (STR, True),
        "provider": (STR, True),
        "model": (STR, True),
        "reasoningEffort": (STR, False),
    },
    "pluginMarket/listIndexes": {},
    "pluginMarket/setIndexes": {
        "urls": (ARR, True),
    },
    "pluginMarket/search": {
        "url": (STR, True),
        "query": (OBJ, True),
    },
    "pluginMarket/readEntryDetail": {
        "url": (STR, True),
        "name": (STR, True),
        "version": (STR, True),
        "language": (STR, True),
        "options": (OBJ, False),
    },
    "pluginRegistryProbe/fastest": {},
    # fileUploads（packages/client/file-upload）：base64 回退载体；原始字节走
    # `POST /api/session/uploadFileBinary`（无信封，不经本表）。
    "fileUploads/upload": {
        "agentId": (STR, True),
        "request": (OBJ, True),
    },
    # terminal-controller（packages/api/terminal-controller）：agent 参数的 wire 名
    # 是 `agentId`（dsh-agent 的 typert lookup wire，见 core/agent/src/index.ts:260），
    # list 取 `sessionId`（index.ts:141）。
    "terminal/environment": {
        "agentId": (STR, True),
    },
    "terminal/shells": {
        "agentId": (STR, True),
    },
    "terminal/list": {
        "sessionId": (STR, True),
    },
    "terminal/create": {
        "agentId": (STR, True),
        "id": (STR, True),
        "cols": (INT, True),
        "rows": (INT, True),
        "shellPath": (STR, False),
        "cwd": (STR, False),
    },
    "terminal/attach": {
        "agentId": (STR, True),
        "id": (STR, True),
    },
    "terminal/rename": {
        "agentId": (STR, True),
        "id": (STR, True),
        "title": (STR, True),
    },
    "terminal/close": {
        "agentId": (STR, True),
        "id": (STR, True),
    },
    # retain 取 sessionId（index.ts:198），不激活 Agent。
    "terminal/retain": {
        "sessionId": (STR, True),
        "id": (STR, True),
    },
    "terminal/watch": {
        "sessionId": (STR, True),
    },
    "terminal/handBack": {
        "agentId": (STR, True),
        "id": (STR, True),
        "confirmed": (BOOL, True),
    },
    # dsh-v0.2.0-rc.2：initializeDefault 删除入参（固定目录 default-workspace）。
    "workspace/initializeDefault": {},
    "workspace/follow": {},
    # workspace-files（packages/api/workspace-files）：scope wire = `workspaceFileScopeId`。
    "workspaceFiles/read": {
        "workspaceFileScopeId": (STR, True),
        "path": (STR, True),
        "offset": (INT, False),
        "limit": (INT, False),
    },
    "workspaceFiles/readBytes": {
        "workspaceFileScopeId": (STR, True),
        "path": (STR, True),
        "options": (OBJ, False),
    },
    "workspaceFiles/stat": {
        "workspaceFileScopeId": (STR, True),
        "path": (STR, True),
    },
    "workspaceFiles/list": {
        "workspaceFileScopeId": (STR, True),
        "path": (STR, True),
    },
    "workspaceFiles/search": {
        "workspaceFileScopeId": (STR, True),
        "query": (STR, True),
        "excludedPaths": (ARR, False),
        "includeHidden": (BOOL, False),
        "respectGitignore": (BOOL, False),
    },
    "officeToPdf/render": {
        "workspaceFileScopeId": (STR, True),
        "path": (STR, True),
        "priority": (STR, False),
    },
    "officeToPdf/getGeneration": {},
    "remoteAccess/follow": {},
    "connect/establish": {
        "launchToken": (STR, True),
        "interactions": (STR, False),
    },
    "$events/result": {
        "clientId": (STR, True),
        "eventId": (STR, True),
        "outcome": (OBJ, True),
    },
    "workspaceFiles/changes": {
        "workspaceFileScopeId": (STR, True),
        "path": (STR, True),
    },
    # settings-controller（packages/api/settings-controller）。
    "settings/describe": {},
    "settings/update": {
        "ns": (STR, True),
        "patch": (OBJ, True),
        "expectedRevision": (INT, False),
    },
    "settings/replace": {
        "ns": (STR, True),
        "section": (OBJ, True),
        "expectedRevision": (INT, False),
    },
    "settings/mutate": {
        "ns": (STR, True),
        "ops": (ARR, True),
        "expectedRevision": (INT, False),
    },
    "settings/openSettingsDocument": {},
    "credentials/describe": {
        "refs": (ARR, True),
    },
    "credentials/set": {
        "ref": (STR, True),
        "value": (STR, True),
    },
    "credentials/unset": {
        "ref": (STR, True),
    },
    # file-reference（packages/context/file-reference）经 session-controller 适配的
    # `fileReferences` Remote：list 取 agentId + query（Agent lookup 的 wire 名是
    # `agentId`，见 core/agent/src/index.ts:260）。
    "fileReferences/list": {
        "agentId": (STR, True),
        "query": (STR, False),
    },
    # session-reference（packages/context/session-reference）：Remote namespace candidates。
    "sessionReferenceResolver/candidates": {
        "agentId": (STR, True),
        "query": (STR, False),
    },
    # workspace-controller 的 `directoryPicker` Remote（host 目录选择；browse 载体）：
    # list 取可选 path（缺省宿主 home）；createDirectory 取 path + name；pick 无入参。
    "directoryPicker/list": {
        "path": (STR, False),
    },
    "directoryPicker/createDirectory": {
        "path": (STR, True),
        "name": (STR, True),
    },
    "directoryPicker/pick": {},
    # llm（packages/llm/llm）：`llm` Remote namespace。list* 无入参；
    # discoverModels 取 settingsNs + request（signal 不上 wire）。
    "llm/listProviders": {},
    "llm/listConfigurableProviders": {},
    "llm/discoverModels": {
        "settingsNs": (STR, True),
        "request": (OBJ, True),
    },
    # commands（packages/interaction/commands）：`commands` Remote namespace。
    # list 取 agentId；execute 取 agentId + line + submittedAttachments（signal 不上 wire）。
    "commands/list": {
        "agentId": (STR, True),
    },
    "commands/execute": {
        "agentId": (STR, True),
        "line": (STR, True),
        "submittedAttachments": (ARR, True),
    },
    # session-controller 的 `skills` Remote（packages/api/session-controller/src/skill-catalog.ts）：
    # list 取单个 request 对象 `{sessionId}`。
    "skills/list": {
        "request": (OBJ, True),
    },
    # goal（packages/goal/goal）：`goals` Remote namespace。agent 参数 wire 名
    # `agentId`；get 取 agent，create 取 request，其余取 ref（+edit 的 request）。
    "agentTeams/setEnabled": {
        "agentId": (STR, True),
        "enabled": (BOOL, True),
    },
    "goals/get": {
        "agentId": (STR, True),
    },
    "goals/create": {
        "agentId": (STR, True),
        "request": (OBJ, True),
    },
    "goals/edit": {
        "agentId": (STR, True),
        "ref": (OBJ, True),
        "request": (OBJ, True),
    },
    "goals/pause": {
        "agentId": (STR, True),
        "ref": (OBJ, True),
    },
    "goals/resume": {
        "agentId": (STR, True),
        "ref": (OBJ, True),
    },
    "goals/complete": {
        "agentId": (STR, True),
        "ref": (OBJ, True),
    },
    "goals/clear": {
        "agentId": (STR, True),
        "ref": (OBJ, True),
    },
    # job-controller（packages/api/job-controller）：`job` Remote namespace。
    "job/list": {
        "sessionId": (STR, True),
    },
    "job/follow": {
        "sessionId": (STR, False),
        "jobId": (STR, True),
        "from": (INT, False),
    },
    "job/kill": {
        "sessionId": (STR, True),
        "jobId": (STR, True),
    },
    "job/detach": {
        "sessionId": (STR, True),
        "jobId": (STR, True),
    },
    # agent-preset-registry（packages/preset/agent-preset-registry）：
    # list 无入参；read 取 agentPreset；select 取 agentPreset + sessionId。
    "agentPresets/list": {},
    "agentPresets/read": {
        "agentPreset": (STR, True),
    },
    "agentPresets/select": {
        "sessionId": (STR, True),
        "agentPreset": (STR, True),
    },
    # user-questions（packages/interaction/user-questions）：answer 取 agentId +
    # callId + answer；attachWait 流取 agentId + callId。
    "userQuestions/answer": {
        "agentId": (STR, True),
        "callId": (STR, True),
        "answer": (OBJ, True),
    },
    "userQuestions/attachWait": {
        "agentId": (STR, True),
        "callId": (STR, True),
    },
    # feedback（command-feedback / message-feedback）：
    # sessionFeedback/record 取 sessionId + 可选 text/category；
    # messageFeedback/list 取 sessionId；put 取 sessionId + item{messageId,
    # rating, note?, category?} + 可选 ifVersion；delete 取 sessionId + messageId
    # + 可选 ifVersion。
    "sessionFeedback/record": {
        "sessionId": (STR, True),
        "text": (STR, False),
        "category": (STR, False),
    },
    "messageFeedback/list": {
        "sessionId": (STR, True),
    },
    "messageFeedback/put": {
        "sessionId": (STR, True),
        "item": (OBJ, True),
        "ifVersion": (STR, False),
    },
    "messageFeedback/delete": {
        "sessionId": (STR, True),
        "messageId": (STR, True),
        "ifVersion": (STR, False),
    },
    # permission-presets：catalog 无入参。
    "permissionPresets/catalog": {},
    # account-controller（packages/api/account-controller）：dsh-v0.2.0-rc.2 起
    # getProfile/getBalance/getUnnotifiedBonuses/ackBonusNotified/signOut 均携带
    # `client: AccountClientMetadata`；getState/hasRunningAccountTasks 无入参；
    # watchExpiry 为无入参流。（startSignIn/cancelSignIn 依赖浏览器 PKCE 载体，缺席。）
    "account/getState": {},
    "account/getProfile": {
        "client": (OBJ, True),
    },
    "account/getBalance": {
        "client": (OBJ, True),
    },
    "account/getUnnotifiedBonuses": {
        "client": (OBJ, True),
    },
    "account/ackBonusNotified": {
        "accountId": (STR, True),
        "orderId": (STR, True),
        "client": (OBJ, True),
    },
    "account/hasRunningAccountTasks": {},
    "account/startSignIn": {
        "client": (OBJ, True),
        "callbackOrigin": (STR, True),
        "loginSource": (STR, True),
    },
    "account/cancelSignIn": {
        "attemptId": (STR, True),
    },
    "account/signOut": {
        "client": (OBJ, True),
    },
    "account/watch": {},
    "account/watchExpiry": {},
    # schedule（packages/schedule/schedule Host Remote）
    "schedule/list": {
        "active": (BOOL, False),
        "limit": (INT, False),
        "offset": (INT, False),
    },
    "schedule/catalog": {},
    "schedule/history": {
        "id": (STR, True),
        "limit": (INT, True),
        "before": (STR, False),
    },
    "schedule/create": {
        "title": (STR, True),
        "prompt": (STR, True),
        "timing": (OBJ, True),
        "target": (OBJ, False),
    },
    "schedule/view": {
        "id": (STR, True),
    },
    "schedule/run": {
        "id": (STR, True),
    },
    "schedule/edit": {
        "id": (STR, True),
        "action": (STR, True),
        "patch": (OBJ, False),
        "expectedUpdatedAt": (STR, False),
    },
    "schedule/deleteInactive": {},
    "schedule/deliveryLimits": {},
}

#: typert 单 JSON 形参且 wire 名为 `request` 的端点 → 内层 Request 字段校验表。
_TYPERT_REQUEST_WIRE: dict[str, tuple[str, bool]] = {"request": (OBJ, True)}
_TYPERT_REQUEST_BODY: dict[str, dict[str, tuple[str, bool]]] = {
    "session/list": {
        "cursor": (STR, False),
    },
    "session/search": {
        "query": (STR, True),
    },
    "session/create": {
        "workspaceId": (STR, False),
        "cwd": (STR, False),
        "sessionId": (STR, False),
        "agentPreset": (STR, False),
    },
    "session/selectModel": {
        "sessionId": (STR, True),
        "provider": (STR, True),
        "model": (STR, True),
        "reasoningEffort": (STR, False),
    },
    "session/rename": {
        "sessionId": (STR, True),
        "title": (STR, True),
    },
    "session/fork": {
        "sessionId": (STR, True),
        "atSeq": (INT, False),
        "forkCut": (OBJ, False),
        "allowMigration": (BOOL, False),
    },
    "session/prompt": {
        "requestId": (STR, True),
        "sessionId": (STR, True),
        "mode": (STR, True),
        "content": (ARR, True),
        "clientTimeZone": (STR, False),
    },
    "session/attachment": {
        "sessionId": (STR, True),
        "attachment": (OBJ, True),
    },
    "session/updateQueue": {
        "sessionId": (STR, True),
        "itemId": (STR, True),
        "action": (OBJ, True),
    },
    "session/resumeQueue": {
        "sessionId": (STR, True),
    },
    "session/cancel": {
        "sessionId": (STR, True),
    },
    "session/projections": {
        "sessionId": (STR, True),
    },
    "session/events": {
        "address": (OBJ, True),
        "throughSeq": (INT, False),
        "beforeSeq": (INT, False),
        "maxMessages": (INT, False),
        "turnWindow": (OBJ, False),
    },
    "session/state": {
        "sessionId": (STR, True),
    },
    "session/wait": {
        "sessionId": (STR, True),
        "timeoutMs": (INT, False),
        "afterSeq": (INT, False),
        "maxMessages": (INT, False),
    },
    "session/observeEvent": {
        "address": (OBJ, True),
    },
    "session/observeProjections": {
        "sessionId": (STR, True),
    },
    "session/observeState": {
        "sessionId": (STR, True),
    },
    "session/follow": {
        "address": (OBJ, True),
        "maxMessages": (INT, False),
        "turnWindow": (OBJ, False),
        "activate": (BOOL, False),
        "assistantStream": (BOOL, False),
    },
    "workspace/create": {
        "path": (STR, True),
    },
    "workspace/rename": {
        "workspaceId": (STR, True),
        "title": (STR, True),
    },
    "workspace/delete": {
        "workspaceId": (STR, True),
    },
    "workspace/insertBefore": {
        "workspaceId": (STR, True),
        "beforeWorkspaceId": (STR, False),
    },
    "workspace/insertSessionBefore": {
        "workspaceId": (STR, True),
        "sessionId": (STR, True),
        "beforeSessionId": (STR, False),
    },
    "workspace/archiveSession": {
        "sessionId": (STR, True),
        "stopActivity": (BOOL, False),
    },
    "workspace/archiveAllSessions": {
        "workspaceId": (STR, True),
    },
    "workspace/unarchiveSession": {
        "sessionId": (STR, True),
    },
    "workspace/pinSession": {
        "sessionId": (STR, True),
    },
    "workspace/unpinSession": {
        "sessionId": (STR, True),
    },
    "workspace/checkResources": {
        "resources": (ARR, True),
    },
    "workspace/updateEnvironment": {
        "environmentId": (STR, True),
        "resources": (ARR, True),
    },
    "pluginRuntime/inventory": {
        "sessionId": (STR, False),
    },
    "pluginRuntime/define": {
        "sessionId": (STR, True),
        "name": (STR, True),
        "purpose": (STR, True),
        "module": (STR, True),
        "provides": (ARR, False),
    },
    "pluginRuntime/undefine": {
        "pluginId": (STR, True),
    },
    "pluginRuntime/activate": {
        "sessionId": (STR, True),
        "pluginId": (STR, True),
        "packageId": (STR, False),
        "mode": (STR, False),
    },
    "pluginRuntime/deactivate": {
        "runId": (STR, True),
    },
    "pluginRuntime/invoke": {
        "runId": (STR, False),
        "generation": (INT, False),
        "pluginId": (STR, False),
        "sessionId": (STR, False),
        "operationId": (STR, True),
        "input": (OBJ, False),
    },
    "pluginRuntime/status": {
        "runId": (STR, False),
        "pluginId": (STR, False),
    },
}

for _typert_endpoint in _TYPERT_REQUEST_BODY:
    _SPECS[_typert_endpoint] = dict(_TYPERT_REQUEST_WIRE)


def wrap_typert_request(body: dict | None = None) -> dict:
    """构造 typert 单参 `request` 的 wire args（官方面 / E2E 用）。"""
    return {"request": dict(body or {})}


def _coerce_typert_wire_args(endpoint: str, args: dict) -> dict:
    """官方面只发 `{request: …}`；单测 dispatch 可直传内层 dict，入口折成 wire 形。"""
    if endpoint not in _TYPERT_REQUEST_BODY:
        return args
    if set(args) == {"request"}:
        return args
    inner_keys = set(_TYPERT_REQUEST_BODY[endpoint])
    if set(args).issubset(inner_keys):
        return {"request": args}
    return args


def normalize_typert_request_args(endpoint: str, args: dict) -> dict:
    """把 typert `{request: …}` 折成 handler 内层 dict；已折过则幂等。"""
    endpoint = canonical_endpoint(endpoint)
    if endpoint not in _TYPERT_REQUEST_BODY:
        return args
    args = _coerce_typert_wire_args(endpoint, args)
    if set(args) != {"request"}:
        raise BoundaryReject(
            "gateway/arguments-invalid",
            'args fields do not match the descriptor: expected exactly "request"',
            {"endpoint": endpoint})
    request = args["request"]
    if not isinstance(request, dict):
        raise BoundaryReject(
            "gateway/input-invalid",
            'wire field "request" failed boundary validation',
            {"endpoint": endpoint, "field": "request"})
    return dict(request)


def _check(kind: str, value: Any) -> bool:
    if kind == STR:
        return isinstance(value, str)
    if kind == STR_OR_NULL:
        return value is None or isinstance(value, str)
    if kind == INT:
        return isinstance(value, int) and not isinstance(value, bool)
    if kind == BOOL:
        return isinstance(value, bool)
    if kind == OBJ:
        return isinstance(value, dict)
    if kind == ARR:
        return isinstance(value, list)
    return False


def canonical_endpoint(method: str) -> str:
    """wire 端点规范化：上游 typert 端点为 `<namespace>/<method>`（gateway
    `endpointOf` = `${namespace}/${method}`，client/connection `rpc.ts` 按 `/`
    切分两段）；兼容历史点式 `namespace.method`（mini 早期载体）→ 折成斜杠式。
    `$events/result` 等已含 `/` 的原样保留。"""
    if "/" in method:
        return method
    return method.replace(".", "/", 1)


def _validate_plugin_runtime_invoke_request(endpoint: str, request: dict) -> None:
    """`invoke`：classic runId 路径或 lazy 的 pluginId+sessionId 路径。"""
    run_id = request.get("runId")
    has_run = isinstance(run_id, str) and run_id != ""
    plugin_id = request.get("pluginId")
    session_id = request.get("sessionId")
    has_lazy = (
        isinstance(plugin_id, str) and plugin_id != ""
        and isinstance(session_id, str) and session_id != ""
    )
    if has_run:
        generation = request.get("generation")
        if not isinstance(generation, int) or isinstance(generation, bool):
            raise BoundaryReject(
                "gateway/arguments-invalid",
                'args fields do not match the descriptor: missing "generation"',
                {"endpoint": endpoint})
        return
    if has_lazy:
        return
    raise BoundaryReject(
        "gateway/arguments-invalid",
        'args fields do not match the descriptor: missing "runId" or ("pluginId" and "sessionId")',
        {"endpoint": endpoint})


def _validate_field_spec(endpoint: str, args: dict, spec: dict[str, tuple[str, bool]]) -> None:
    extra = [key for key in args if key not in spec]
    missing = [key for key, (_, required) in spec.items()
               if required and key not in args]
    if extra or missing:
        clauses = []
        if missing:
            clauses.append("missing " + ", ".join(json.dumps(key) for key in missing))
        if extra:
            clauses.append("unexpected " + ", ".join(json.dumps(str(key)) for key in extra))
        raise BoundaryReject(
            "gateway/arguments-invalid",
            f"args fields do not match the descriptor: {'; '.join(clauses)}",
            {"endpoint": endpoint})
    for key, (kind, required) in spec.items():
        if key not in args:
            continue
        if args[key] is None and not required:
            continue
        if not _check(kind, args[key]):
            raise BoundaryReject(
                "gateway/input-invalid",
                f'wire field "{key}" failed boundary validation',
                {"endpoint": endpoint, "field": key})


def validate_args(endpoint: str, args: Any) -> None:
    """校验方法级 args（已由调用方保证是 dict）。不通过抛 BoundaryReject。

    @param endpoint - `<namespace>/<method>`（如 `session.prompt`），用于详情与消息。
    """
    endpoint = canonical_endpoint(endpoint)
    spec = _SPECS.get(endpoint)
    if spec is None:
        return
    if not isinstance(args, dict):
        raise BoundaryReject(
            "gateway/arguments-invalid", "args must be a plain object",
            {"endpoint": endpoint})
    if endpoint in _TYPERT_REQUEST_BODY:
        args = _coerce_typert_wire_args(endpoint, args)
    inner_body = _TYPERT_REQUEST_BODY.get(endpoint)
    if inner_body is not None:
        if set(args) != {"request"}:
            extra = [key for key in args if key != "request"]
            missing = [] if "request" in args else ["request"]
            clauses = []
            if missing:
                clauses.append("missing " + ", ".join(json.dumps(key) for key in missing))
            if extra:
                clauses.append("unexpected " + ", ".join(json.dumps(str(key)) for key in extra))
            if not clauses and "request" not in args:
                clauses.append('missing "request"')
            raise BoundaryReject(
                "gateway/arguments-invalid",
                f"args fields do not match the descriptor: {'; '.join(clauses)}",
                {"endpoint": endpoint})
        request = args["request"]
        if not isinstance(request, dict):
            raise BoundaryReject(
                "gateway/input-invalid",
                'wire field "request" failed boundary validation',
                {"endpoint": endpoint, "field": "request"})
        _validate_field_spec(endpoint, request, inner_body)
        if endpoint == "pluginRuntime/invoke":
            _validate_plugin_runtime_invoke_request(endpoint, request)
        return
    _validate_field_spec(endpoint, args, spec)
    if endpoint == "pluginRuntime/invoke":
        _validate_plugin_runtime_invoke_request(endpoint, args)


def boundary_error_message(endpoint: str, message: str) -> str:
    """完整 wire 消息：`typert gateway: <endpoint>: <message>`（对齐 index.ts）。"""
    return f"typert gateway: {endpoint}: {message}"
