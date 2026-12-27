# Workflow 教程脚本（前台 run）

本页说明如何在 **显式装配** `workflowEngine` 与 `workflow` 模型工具后，运行仓库随附的最小 guest 脚本。M13 接缝见 [第 6 章](../chapters/06-advanced-seams.md) 与 [architecture.md](../architecture.md) 中 `workflow/`、`workflow_ptc/`、`tool_workflow/`。

## 默认组合说明

**默认 `web` profile**（`cli/web_profile.yml`）**不**挂载 `workflowEngine`，与上游 web-app 不在默认组合暴露模型 `workflow` 工具的策略一致。教程在 **测试/headless 式显式装配** 下完成；若要在自定义组合启用，须在 `cordis.yml` 条目树中安装 `install_workflow_engine` 等价插件（.mini 载体：在 boot 后调用 `workflow_ptc.install_workflow_engine` + `jobs` + `ptc_runtime` + 子代理 continuation，并由 `default_tools` 收编 `workflow` 工具）。

## 示例脚本

| 路径 | 作用 |
|---|---|
| `examples/workflow/scripts/minimal_foreground.wf.py` | 前台一次 `return {...}`，产生 `tool-workflow/run-start` 与 `run-end` |

脚本内容是 **guest 程序正文**（非 import 模块）：通过 `workflow` 工具的 `script` 字符串参数传入。

## 装配顺序（与 `tests/test_workflow_examples.py` 一致）

1. `install_jobs(ctx)`
2. `install_ptc_runtime(ctx)`
3. `SubagentContinuationManager` + `ctx.provide("subagents", manager)`
4. `install_workflow_engine(ctx, {"provider": "spawn"})`
5. `create_workflow_tool(ctx)` 注册到 `ToolRegistry`
6. `ToolExec(agent=lead)` 上 `execute({"script": <文件正文>, "meta": {name, description}}, exec_)`

`meta.name` / `meta.description` 为必填；`run_in_background` 省略即为前台执行。

## 预期

- 工具返回 `kind: "foreground"`，`result` 为 guest `return` 的字典。
- 会话日志含 **`tool-workflow/run-start`** 与 **`tool-workflow/run-end`**（轨迹只读展示见步骤 316 工程面）。

## 自动化

```sh
python -m unittest tests.test_workflow_examples -v
```

逐步走查见 [T7 前台 workflow run](traces/workflow-foreground-run.md)。