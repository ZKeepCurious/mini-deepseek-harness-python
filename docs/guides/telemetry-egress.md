# 遥测 OTLP 出站（opt-in）

本页说明如何把会话遥测与产品分析事件经 **OTLP/HTTP JSON** 发到自有采集端。实现位于 `miniharness/telemetry/`（`otel.py`、`session_telemetry_otel.py`、`product_telemetry_otel.py`），对齐上游 `packages/telemetry/otel`、`session-telemetry-otel`、`host/product-telemetry-otel`（学习归纳）。

## 与本地用量视图的区别

| 能力 | 是否出站 | 说明 |
|---|---|---|
| `sessionStats` / `tokenUsage` 投影 | **否** | 默认装配的折叠与 `session/projections` 读面；CLI `sessions stats` 教学扩展 |
| opt-in `usageStats` 服务 | **否** | Web 组合可选条目，镜像用量统计 |
| **`ctx.otel` 双通道** | **是（须显式装配）** | `create_event_reporter`（按条数）与 `create_session_log_reporter`（按字节，默认单请求上限 4 MiB） |
| **会话遥测 OTel 后端** | **是** | `FEEDBACK_ONLY`：仅在反馈类 canonical 事件授权后 on-demand 采集前缀 |
| **产品遥测** | **是** | 经 event 通道，`x-channel` 头区分策略 |

默认 **`miniharness --profile web`** **不**挂载 `otel` 出站栈；须在你方组合中显式 `install_otel` 并装配对应 `Service`（与 workflow 教程同理，见 [workflow-examples.md](workflow-examples.md)）。

## 装配顺序（headless / 自定义组合）

1. `install_otel(ctx)` — 注册共享 `ctx.otel`（惰性，不建网络连接）。
2. **可选 · 会话反馈上传**：`OpenTelemetrySessionBackend(ctx, config)` — `mode` 为 `FEEDBACK_ONLY`（默认）或 `DISABLED`；`exporter.url` 为完整 OTLP logs URL（例如 `https://collector.example/v1/logs`）。
3. **可选 · 产品分析**：`ProductTelemetry(ctx, config)` — 必填 `serviceName` / `serviceVersion`；`endpoint` 默认可指向上游产品采集端，**生产应改为自有 URL**。

`OpenTelemetrySessionBackend` 依赖已存在的 `ctx.otel`；`ProductTelemetry` 注入 `otel`。

卸载组合时调用各 reporter / `ProductTelemetry` / backend 的 `shutdown()`（或 `ctx.dispose()`），以便在时限内排空队列。传输层 `trust_env=False`，不使用系统代理；429/502/503/504 有限重试。

## 会话遥测模式

- **`FEEDBACK_ONLY`**：`sharing` 为 `feedback-only`；监听 `session/event`，仅在 `feedback/record`、`feedback/message-put`、`feedback/message-delete`（且归属当前会话、在 inherited 边界之后）时，经 `SessionTelemetryCoordinator` on-demand 采集授权前缀。直接 `backend.emit(...)` **不会**上传。
- **`DISABLED`**：遇到上述反馈事件只打 logger 告警，不发传输。

每条记录重建为 OTLP log，`eventName` 为 `session-log`，正文在 `attributes.content`（完整 canonical 事件 JSON）。若脱敏链路移除 `sourceEvent`，记录会被 **withhold** 并告警。

## 产品遥测配置要点

`resolve_product_telemetry_config` 校验：

- `endpoint`：`http` / `https`
- `channel`：合法 HTTP 头值（默认 `dsh_otel_report`）
- 正整数批大小、队列、超时；`maxExportBatchSize` ≤ `maxQueueSize`
- `compression`：`none` 或 `gzip`

记录类型为 `OTelEventRecord`（`eventName`、`body`、`timestamp` 等）；仅发送调用方显式选择的已批准字段，聊天正文等不得写入产品事件（对齐上游 `packages/host/product-telemetry-otel` 允许动作类别约束，学习归纳）。

## 生产与 TLS

- 采集端 URL 建议使用 **HTTPS**；进程侧出站证书校验走 httpx 默认行为。
- Web 宿主面向用户的 TLS / 受信主机 / 公开 URL 见 [web-deployment.md](web-deployment.md)（与 OTLP 出站相互独立）。
- 真环境审计手证、平台侧日志留存策略不在本仓库默认交付范围内；按运维需求立项。

## 上游对照

- `packages/telemetry/otel` — 共享服务与双 reporter
- `packages/session/session-telemetry-otel` — 反馈授权与 session-log 线
- `packages/host/product-telemetry-otel` — `x-channel` 产品事件

## 自动化

```sh
python -m unittest tests.test_telemetry_egress_examples tests.test_otel tests.test_session_telemetry -v
```

聚焦走查命令见 [T8 OTLP 出站](traces/telemetry-otlp-egress.md)。深度单测：`tests/test_otel.py`（传输、字节界、产品配置）、`tests/test_session_telemetry.py`（反馈前缀、DISABLED、脱敏 withhold）。