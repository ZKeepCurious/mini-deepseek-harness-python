# 走查 T9 · 官方 Web chrome（boot + /plugins）

**动机**：P0 只验收首屏 boot 注入；本走查确认官方面在 mini 宿主上能加载 client bundle、侧栏/主会话/设置壳可交互。与 legacy `webui/` 无关——产品默认指向上游 `apps/web/dist` + `boot-manifest.json`。

## 前置

- `pip install -e ".[web]"`
- 上游已构建：`deepseek-harness` 内 `pnpm run build:artifacts`，`apps/web` 产出 `dist/`
- mini 内生成 manifest：

```bash
node scripts/compose_dsh_boot.mjs
```

（或设置 `MINIHARNESS_DSH_ROOT` / `MINIHARNESS_OFFICIAL_DSH_BOOT_MANIFEST`。dist 与 manifest 齐备时 `--profile web` 由 `official_web_defaults` 自动设置 env。）

## 命令（自动化冒烟）

```bash
set MINIHARNESS_WEBUI_DIST=..\deepseek-harness\apps\web\dist
set MINIHARNESS_OFFICIAL_DSH_BOOT=1
python -m unittest tests.test_official_web_smoke tests.test_dsh_boot_bridge -v
```

无 dist/manifest 时对应用例 **skip**，不判失败。

## 手走（浏览器，推荐一次）

1. 启动 `python -m miniharness.cli --profile web`（记下 URL 与 token）。
2. 打开 `/`：控制台**无** `HTML did not preload` / boot 缺失错误；Elements 里可见 `__DSH_BOOT__`、`__ModuleLoader__`。
3. **侧栏**：会话列表区域渲染；无整页白屏。
4. **主会话**：可点「New session」或等价入口（需工作区已选；见步骤 381 官方面工作区修复）。
5. **设置 chrome**：打开设置对话框，至少进入一个分区（如 General 或 Plugins）；关闭不崩溃。
6. Network：`/plugins/??@deepseek-ai/dsh-client-modules/...` bootstrap combo **200**；若有 UI 包图资源，`/plugins/@deepseek-ai/.../assets/...` **200**。

## 预期现象

- combo 路由键含 `??`（Starlette 将 query 拆分时由 `plugin_resource_key` 重组）。
- manifest 含 `routes.__package_assets__` 时，包静态资源可 GET（与上游 `dsh-client-modules` 包资源路由对齐，学习归纳）。

## 经过的 mini 模块

`web/official_web_defaults.py` → `web/dsh_boot.py` → `web/index_inject.py` → `web/dsh_plugins.py` → `web/frontend.py`

## 深读

- 工作区 `status/mini-harness/design-official-webui-replication.md`
- `verified-diffs.md` §2.211 / §2.213