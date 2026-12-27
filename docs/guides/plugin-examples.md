# Path 插件示例（教程）

本页说明如何在 **mini Web profile** 上安装仓库随附的 **path:** 插件包。组合层背景见 [第 8 章](../chapters/08-composition-layer.md)；`PluginManager` 映射见 [architecture.md](../architecture.md) 中 `boot/plugin_manager.py`。

## 示例包在哪

| 目录 | 作用 |
|---|---|
| `examples/plugins/hello-bundle/` | 最小 `apply`：`ctx.provide('hello-bundle', …)` |
| `examples/plugins/echo-tool-bundle/` | 在宿主已挂 `ctx.tools` 时注册模型工具 `bundle_echo` |

每个目录含 `plugin.yaml`（`id` / `module` / `version`）与实现模块。默认 **web** 组合不会自动装入它们，需要显式安装。

## 前置

- 已安装 mini 与 Web extra：`pip install -e ".[web]"`
- 能启动 Web profile（本地开发可用 `127.0.0.1`）：

```sh
miniharness --profile web
```

- 记下 profile 目录（默认 `$DSH_HOME/profiles/web/` 或 `$MINIHARNESS_HOME/profiles/web/`），安装成功后会在其下出现 `installed-plugins/<id>/` 与 `cordis.patch.yml` 的 `insert` 行。

## 用 CLI / wire 安装 hello-bundle

1. 将示例目录换成**绝对路径**（Windows 用盘符路径；WSL/ Linux 同理）：

```text
path:D:/work/mini-deepseek-harness-python/examples/plugins/hello-bundle
```

2. 预检：

```text
pluginManager/inspect  args: { "spec": "path:..." }
```

应答 `status: accepted`，`name: hello-bundle`，`version: 1.0.0`。

3. 安装（建议带 `expected` 防止装错包）：

```text
pluginManager/installBundle  args: {
  "spec": "path:...",
  "expected": { "name": "hello-bundle", "version": "1.0.0" }
}
```

`application: applied` 表示补丁已写入且 Loader 已对账。

4. 验证：在已 boot 的上下文中调用服务（教学/测试里常见写法）——`ctx.get("hello-bundle")("world")` 应返回 `Hello from the tutorial bundle, world!`。

Web UI：**设置 → 插件** 面板同样调用上述 Remote；可用「从路径安装」类流程粘贴 `path:` 规格（与 `webui` `installBundle` 一致）。

## 安装 echo-tool-bundle（工具示例）

仅在宿主 **已经** 注册 `ToolRegistry`（`--profile web` 在 `default_tools` 之后）时有意义：

1. 使用与上一节相同的 `inspect` / `installBundle` 流程，`expected.name` 为 `echo-tool-bundle`。
2. 成功后模型工具表应出现 **`bundle_echo`**，参数 `{ "message": "..." }`，返回 `{ "text": "tutorial: ..." }`。

若在未挂 `ctx.tools` 的裸 `boot([])` 上安装，插件会静默跳过注册（示例代码中的刻意行为）。

## 启停与卸载

| 操作 | Remote |
|---|---|
| 列举条目 | `pluginManager/listPlugins` |
| 禁用某插件 id | `pluginManager/setPluginEnabled` `id: include:<patchId>` `enabled: false` |
| 列举 bundle | `pluginManager/listBundles` |
| 卸载 bundle | `pluginManager/removeBundle` `name: hello-bundle` |

补丁写入 `cordis.patch.yml`；勿手改 `installed-plugins/` 与补丁不同步。

## 不支持的安装形态

mini **拒绝** npm / git / tarball 规格（返回 `not-a-bundle`）。Python 模块也可用 `python:miniharness.example_plugins` 启用已安装发行版内的模块，但教程示例以 **path 复制包** 为主。

自动化回归：`tests/test_plugin_examples.py`。逐步走查见 [T6 path 插件安装](traces/web-plugin-path-install.md)。