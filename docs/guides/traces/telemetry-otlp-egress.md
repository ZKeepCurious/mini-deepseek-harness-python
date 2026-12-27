# 走查 T8 · OTLP 出站（本地采集器）

**动机**：在 **无远端 DeepSeek 数据面** 的前提下验证 K3 出站契约：`ctx.otel` → OTLP/HTTP JSON `/v1/logs`；与 T6/T7 一样强调 **默认 web 组合不预装**。

## 前置

```bash
pip install -e .
```

## 命令（自动化，推荐）

```bash
python -m unittest tests.test_telemetry_egress_examples -v
```

覆盖：

1. **产品事件**：`ProductTelemetry` + 本地 `OtlpCollector`，断言 `x-channel` 与 `ui.click` 事件名。
2. **会话反馈前缀**：`OpenTelemetrySessionBackend`（`FEEDBACK_ONLY`）+ 模拟 `feedback/message-put`，断言 `session-log` 与 `event.type` 序列。

采集器实现见 `tests/otel_support.py`（stdlib `http.server` 线程，**无 mock**）。

## 手走（可选）

```python
import asyncio
from miniharness.core.scope import Context
from miniharness.telemetry.otel import OTelEventRecord, install_otel
from miniharness.telemetry.product_telemetry_otel import ProductTelemetry
from tests.otel_support import OtlpCollector

async def main():
    collector = OtlpCollector()
    ctx = Context(name="root")
    install_otel(ctx)
    product = ProductTelemetry(ctx, {
        "endpoint": collector.url,
        "channel": "hand-walk",
        "serviceName": "walk",
        "serviceVersion": "0",
        "scheduledDelayMillis": 1,
    })
    product.emit(OTelEventRecord(event_name="ping", body="pong", timestamp=1))
    if ctx.dispose():
        await ctx.dispose()
    print(collector.snapshot()[0]["headers"].get("x-channel"))
    collector.close()

asyncio.run(main())
```

## 预期现象

- POST 体为 OTLP JSON `resourceLogs`；`Content-Type` 为 JSON。
- 产品通道：请求头含 `x-channel`。
- 会话通道：`eventName` == `session-log`，`attributes.sessionId` 与 `attributes.content` 携带重建事件。

## 经过的 mini 模块

`telemetry/otel.py` → `telemetry/otel_transport.py` · 可选 `session_telemetry_otel.py` / `product_telemetry_otel.py`

## 深读

[telemetry-egress.md](../telemetry-egress.md) · `tests/test_otel.py` · 上游 `packages/telemetry/otel`