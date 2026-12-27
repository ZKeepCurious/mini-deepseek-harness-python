# 走查 T6 · Web path 插件安装

**动机**：确认 `PluginManager` 如何把仓库随附的 path bundle 装进 profile，并通过 Loader 对账激活；与静态 `cordis.yml` 组合、进程内 `dynamic.py` 区分见手册 05 §5.10 / 08 §8.6.1。

## 前置

```bash
pip install -e ".[web]"
```

## 命令（自动化，推荐）

```bash
python -m unittest tests.test_plugin_examples -v
```

覆盖：`examples/plugins/hello-bundle/` 与 `echo-tool-bundle/` 的 `inspect` + `installBundle` + 服务/工具断言。

## 手走（可选）

1. 启动 `python -m miniharness.cli --profile web`。
2. 将 `examples/plugins/hello-bundle` 换成本机**绝对路径**，调用 wire：
   - `pluginManager/inspect` `{"spec":"path:..."}`
   - `pluginManager/installBundle` `{"spec":"path:...","expected":{"name":"hello-bundle","version":"1.0.0"}}`
3. `pluginManager/listPlugins` 应出现 `patchId: hello-bundle`；`pluginManager/listBundles` 中 `installed: true`。
4. Web **设置 → 插件** 与上述 Remote 同契约（`webui` → `installBundle`）。

卸载：`pluginManager/removeBundle` `{"name":"hello-bundle"}`。

## 预期现象

- 预检 `status: accepted`；`npm:` 类规格为 `refused` / `not-a-bundle`。
- 安装后 `application: applied`；`profiles/web/installed-plugins/hello-bundle/` 存在；`cordis.patch.yml` 含 `insert` 行。
- hello-bundle：`ctx.get("hello-bundle")("you")` 类问候字符串（测试内断言）。

## 经过的 mini 模块

`boot/plugin_install.py` → `boot/plugin_manager.py` → `loader/`（reconcile）→ 可选 `web/api.py`（Remote）

## 深读

[Path 插件示例](../plugin-examples.md) · [interface-wire §4.15](../../interface-wire.md) · `tests/test_plugin_manager.py`