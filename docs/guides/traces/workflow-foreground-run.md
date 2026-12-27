# 走查 T7 · Workflow 前台一次 run

**动机**：在 **非默认 web 组合** 下验证 M13：`workflowEngine`（Python PTC）+ `workflow` 模型工具 + durable `tool-workflow/*` 记录；与 path 插件 T6、Web unary T3 互补。

## 前置

```bash
pip install -e .
```

## 命令（自动化，推荐）

```bash
python -m unittest tests.test_workflow_examples -v
```

覆盖：读取 `examples/workflow/scripts/minimal_foreground.wf.py`，前台 `execute`，断言 `result.label` 与 `tool-workflow/run-start` → `run-end`。

## 手走（可选）

在 Python 交互或短脚本中复现 `tests/test_workflow_examples.py` 的 `setUp` 装配链，然后：

```python
script = open("examples/workflow/scripts/minimal_foreground.wf.py", encoding="utf-8").read()
# asyncio.run(tool.execute({"script": script, "meta": {"name": "t7", "description": "hand"}}, exec_))
```

不在默认 `miniharness --profile web` 会话中假定已有 `workflow` 工具；需先按 [workflow-examples.md](../workflow-examples.md) 装配。

## 预期现象

- `workflow` 工具 schema 要求 `script` + `meta`（含非空 `name`）。
- 前台成功：`kind` 为 `foreground`；`result` 含 guest 返回字段（示例 `label: tutorial-minimal`）。
- 会话事件序列（节选）：`tool-workflow/run-start` … `tool-workflow/run-end`。

## 经过的 mini 模块

`jobs/` → `ptc_runtime/` → `seams/subagent`（continuation）→ `workflow_ptc/`（`install_workflow_engine`）→ `tool_workflow/`

## 深读

[Workflow 教程脚本](../workflow-examples.md) · `tests/test_tool_workflow.py` · 上游 `packages/workflow/tool-workflow`