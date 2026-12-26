# 全景定位：Runtime、宿主与外围平台

> 说明本仓库在更大产品里的**边界**：实现什么、不实现什么、与外部系统如何对接。
> 仓库内目录与上游包映射见 [architecture.md](architecture.md)；wire 字段见 [interface-wire.md](interface-wire.md)。

## 读者要带走的三句话

1. **本仓库 = Agent Runtime 内核 + 第一个 Web 宿主**（`miniharness/` 领域逻辑 + `web/`/`protocol/` 传输 + `webui/` 产品壳），对齐 [DeepSeek Harness](https://github.com/deepseek-ai/deepseek-harness) 的会话约定与生产就绪 wire，**不是**完整「智能体平台」，也**不是**企业本体（Operational Ontology）引擎。
2. **完整 Agent 平台**（任务状态机、工具网关 PEP、云沙箱池、LLM 归一网关、能力平台三投影、生产连接器等）与 **本体层**（data/logic/action/security 四要素、action 引擎、OMCP/KNN 服务面）应在**独立工程**中演进，通过 **HTTP/MCP/OAuth** 与本仓对接，而不是 import 进 `miniharness/core`。
3. **替换性**：换掉 Foundry/自建本体或换掉编排层时，会话循环应仍可跑——前提是 stick to **本仓发布的 wire 与会话日志契约**，外围只消费/供给契约四件（schema、actions、ACL、projections），不把业务语义写死在 loop 里。

工作区级的架构调研（三平面十二组件、本体集成教程）在协作方文档目录 `智能体平台以及本体构建/`；本页只定义 **mini 仓的职责** 与 **对接缝**。

---

## 生态总图

```mermaid
flowchart TB
  subgraph sources [企业数据面]
    ERP[记录系统 ERP/MES 等]
    LAKE[湖仓 / 明细数据]
  end

  subgraph ontology [本体层 — 独立仓库或外购]
    INJ[注入管线]
    ENG[四要素引擎<br/>data · logic · action · security]
    SF[服务面<br/>OMCP · KNN/context · OSDK/API]
    INJ --> ENG --> SF
    ENG --> WB[writeback 回记录系统]
    ERP --> INJ
  end

  subgraph platform [Agent 平台 — 独立仓库]
    ORCH[编排 / 任务状态机]
    TG[工具接入层 PEP]
    POOL[执行域 / 沙箱池]
    CAP[能力平台 job + 投影]
    GW[LLM 网关 / 预算]
    ORCH --> TG
    TG --> POOL
    CAP --> TG
  end

  subgraph mini [本仓库：Runtime + Web 宿主]
    CORE[core / llm / boot / tools<br/>Session · Agent loop]
    WEB[miniharness/web · protocol]
    UI[webui/]
    CORE --> WEB
    UI --> WEB
  end

  SF -->|MCP 工具 · 对象上下文| TG
  TG -->|经收口调用工具| CORE
  ORCH -->|启停会话 · jobId| WEB
  GW -->|模型请求| CORE
  LAKE -.->|不替代| INJ

  USER[用户 / 外部 Agent] --> UI
  USER --> WEB
```

**读图纪律**

- 箭头表示**产品职责**，不是「当前仓库已全部实现」。
- 本体不替代湖仓；沙箱里的工作副本**不能**当权威写路径（权威写只经 action 引擎，与平台工具收口同构）。
- mini 的 `web/` 既可被「平台编排」前置，也可在 `--profile web` 下**单独**对外服务（自托管 Web Agent）。

---

## 本仓库的三层（代码边界）

与 [architecture.md](architecture.md) 第 3 节一致，依赖方向固定为 **core → web → webui（仅 wire）**：

| 层 | 路径 | 职责 |
|---|---|---|
| **Runtime（L0–L2）** | `miniharness/core/`、`llm/`、`boot/`、`loader/`、`compaction/`、`jobs/`、`mcp/`（客户端）等 | 事件溯源会话、turn/step、工具管线、插件组合；**不**感知 HTTP、**不**承载企业 action 引擎 |
| **宿主（L3）** | `miniharness/web/`、`protocol/`、`cli/` | 发布 unary + Remote mux wire；消费 core 能力；对上承载 `webui/` 与 ACP/SDK 子集 |
| **前端工程** | `webui/` | 只依赖 wire；禁止 import Python 内核 |

一次回合主链（便于对照「runtime 拼在哪」）：

```mermaid
flowchart LR
  BOOT[boot / loader] --> LOG[Session 事件日志]
  LOG --> PROJ[投影 derive_messages 等]
  PROJ --> LOOP[Agent loop]
  LOOP --> TOOLS[ToolRegistry / MCP 客户端]
  TOOLS --> LOG
  WEB[web Remote] --> LOG
  UI[webui] --> WEB
```

---

## 对照：三大块各自交付什么

| 能力域 | 本仓库（mini） | Agent 平台（外仓） | 本体层（外仓） |
|---|---|---|---|
| 会话日志与 turn/step | ✅ 核心 | 编排层持有 job/task 态时可叠加 | 不参与替换 loop |
| Web 入口与对话壳 | ✅ `web` + `webui`（非上游全量 Lexical 壳） | 多渠道入口适配器 | — |
| 工具调用 | ✅ 进程内 + MCP **客户端** | **统一 PEP**、计量、凭证代持 | action → **OMCP 工具** |
| 读企业上下文 | 附件/RAG 子集、文件引用 | 装配子系统策略 | **对象卡 / KNN / 权威定义** |
| 写运营系统 | 工具直达（受权限/审批） | 收口到网关 | **仅命名 action + writeback** |
| 任务 VERIFYING | 未作平台态 | 检查器组 | 对象状态 diff / simulation |
| 云沙箱一会话一实例 | 本地 bash/沙箱策略 | 沙箱池外购 | 沙箱持副本，权威写走 action |
| 插件市场 npm 真安装 | 登记载体差异；path/python | 分发与构建链 | — |
| schema 生命周期 | Cordis 插件配置 | — | proposal 评审、归属声明 |

表内 ✅ 表示本仓有**可运行实现**（或与上游对齐的子集），不等于覆盖右侧列的全部产品承诺。

---

## 与外围的集成缝（本仓应预留的消费面）

未来接 **本体 OMCP** 或 **平台 PEP** 时，会话循环本身可不变；应通过下列缝对接（实现可分期）：

| 缝 | 本仓落点 | 外围供给 |
|---|---|---|
| **工具目录** | MCP manager、Remote `mcp/*`、插件工具注册 | OMCP：action types 投影为 tools；平台：路由与审计 |
| **上下文装配** | compaction、session 投影、`context/*` | KNN/对象集、属性白名单、引用 ID |
| **身份** | `remote-access`、token、`credentials`、Platform 账户线 | OAuth code、on-behalf-of、对象 ACL 交集 |
| **审计** | Session 事件、telemetry 子集 | 平台审计事件格式、action log 关联 |
| **验证** | userQuestions、审批 | VERIFYING 读对象状态或 simulation diff |

**本仓明确不做的事**（避免与外围重复建设）：

- 企业 **action 引擎**（提交条件、单 writeback、归属三态、原子提交）。
- **编排层产品状态机**（SUBMITTED / RUNNING / VERIFYING / DONE）作为唯一任务真相源。
- **Forge / LiveShare / CUA 桌面专页** Remote 全集（域外差集门控登记「Web 不做」的簇）。
- 将 **本体 schema** 与 harness 版本绑在同一发布火车。

---

## 自托管「Runtime + 宿主」交付物

在不部署外仓平台/本体的前提下，本仓可承诺的**最小可交付**是：

1. **可恢复的 Agent 会话**（持久化 JSONL、fork/resume、压缩与审批子集）。
2. **`--profile web` + `webui/`** 走 gateway 形态 wire（与上游 client 消费方式一致）。
3. **CLI / headless / ACP·SDK wire 子集** 供自动化接入。
4. **MCP、插件 path/python、权限预设、子 agent、schedule/jobs** 等已在映射表登记的域。

生产部署还需：**Web token、公开 URL、受信主机、TLS 或反代、备份与 `MINIHARNESS_HOME`** 等运维项，见 [guides/web-deployment.md](guides/web-deployment.md) 与 `status/mini-harness/` 中的 pilot 手证清单；它们属于宿主交付，不属于 core 算法。

---

## 深读路径

| 若需要… | 见 |
|---|---|
| 目录树与上游包行级映射 | [architecture.md](architecture.md) |
| 模块总图与教程验收 | [system-map.md](system-map.md) |
| Remote 端点与错误码 | [interface-wire.md](interface-wire.md) |
| 登记简化与方向 | [ROADMAP.md](https://github.com/ZKeepCurious/mini-deepseek-harness-python/blob/main/ROADMAP.md) |
| runtime+宿主闭合评估与待办优先级 | 工作区 `status/mini-harness/design-runtime-host-closure.md` |