# AUS FinOps AI Copilot：多 Agent 对话式 Agentic RAG 升级设计规范

- 初始日期：2026-07-26
- 最后修订：2026-07-28
- 文档状态：用户已确认基础设计、租户内脱敏案例经验扩展与 Milvus 检索架构；下一步为逐文件实施计划
- 目标仓库：`18024899110/Au_finance_complaint`
- 当前基线：面向澳大利亚金融机构内部员工的投诉处理系统，现有核心能力偏单次 LLM 工作流
- 目标形态：Case 级、可持续对话、可审计、可中断恢复的 Multi-Agent Agentic RAG 系统
- 本文性质：实施的唯一设计基线（Design Source of Truth），不是当前代码已实现能力清单
- 实施位置：先在当前开发环境分阶段升级；未来在新的部署环境完整上线，不对现有生产环境做原地升级

> 重要说明：本文把讨论中已经确认的设计写成可实施规范。具体模型名称、并发数、检索 Top-K、RRF `k`、chunk token 数等需要通过评测或容量测试确定的参数，不在设计阶段伪造固定值。

---

## 1. 产品定位

### 1.1 目标用户

系统是金融机构内部的投诉处理 Copilot，不是面向投诉发起者的公共聊天机器人。

主要角色：

| 角色 | 主要职责 |
|---|---|
| Case Handler（投诉处理人员） | 查看和处理自己有权访问的 Case，与 Agent 对话，修改草稿，提交审核 |
| Compliance Reviewer（合规审核人员） | 处理需要人工判断的证据、政策冲突和阻断性合规项，批准最终草稿 |
| Knowledge Manager（知识库管理员） | 上传和维护租户内部政策资料，但不能单独批准自己上传的版本 |
| System Administrator | 管理租户配置、模型与资源策略、系统级 Kill Switch；无默认业务数据读取权 |
| Audit / Risk Reader | 按授权只读查看执行记录、证据链、审批和导出历史 |

#### Reviewer 任务分配

Review Task 保存当前 `assigned_to`，它与完成动作的 `reviewer_id` 分离。进入人工审核时，系统只从同租户、active membership、具有 Compliance Reviewer 角色且标记为可接单的人员中，按当前待办数最少、稳定确定性平局规则自动分配。没有候选人员时，任务保持未分配；可接单 Reviewer 可以通过原子条件领取未分配任务，避免并发重复领取。

Reviewer 变为不可接单后不再接收新任务；已分配、未处理任务保留原责任人，由拥有身份管理权限的管理员手动处理。任务分配、领取、重分配和可接单状态变化必须写入审计记录。System Administrator 管理这些身份和分配元数据不授予 Case 正文读取权。

角色不是线性等级。一个用户可以拥有多个角色或独立权限，但资源 scope 和职责分离规则仍必须逐次校验。同一用户即使同时拥有两个角色，也不能完成同一对象的两步四眼审批。

#### 身份、登录与账户治理

未认证访问者首先看到登录页，而不是 Case 工作台。用户可选择登录或注册；登录成功后，服务端根据当前有效身份、Tenant membership、角色、独立权限和资源授权建立受控会话，前端不持有可读的业务访问 token。

第一版开发环境提供受控本地账户认证，未来生产环境必须由企业 OIDC/SAML 身份提供方替换或联邦，不能把开发认证开关或本地 JWT 签发器带入 staging/production。开发环境的正常登录不再要求用户通过脚本取得固定最长 15 分钟的 token；原 `LOCAL_TOKEN_*` bridge 仅作为待退役的开发迁移能力，不能作为正常登录路径、万能身份或生产认证。受控会话在明确退出、账户/成员资格停用、凭据变更或环境会话策略失效时立即终止；具体 idle/absolute session lifetime 是版本化开发安全配置，不以 15 分钟硬编码，也不得在生产环境放宽。

用户注册必须使用由同 Tenant 的 System Administrator 生成的受控 Tenant 邀请码，不能使用永久共享的明文 tenant code。邀请码只显示一次；数据库只保存带独立 salt/pepper 的验证值和不可逆 fingerprint，并记录 Tenant、可用次数、到期时间、撤销状态、创建/使用审计和最小显示标签。注册接口不得通过返回信息泄露 Tenant 是否存在。成功注册仅创建 `case_handler` membership；邀请码不能携带或隐式授予其他角色、独立权限或 Case 资源授权。

System Administrator 是账户与 Tenant 身份治理角色，不是可绕过全部边界的“超级用户”。它可在授权 Tenant 内查询用户和成员资格、创建受控邀请、创建待激活账户、编辑非安全 profile 元数据、发起停用/恢复和权限变更请求；所有动作记录不可变审计。用户与 membership 不做物理删除，以停用/撤销保留审计和历史引用。System Administrator 不因这些能力获得 Case 正文、附件、Evidence、Draft 或政策正文读取权。

普通 `case_handler` 可申请一个或多个额外角色。申请对象固定为目标 membership、当前版本、目标角色集合和理由；提出申请前后的有效角色保持不变。角色、独立权限和资源授权的授予、撤销、恢复仍由两名不同自然人 System Administrator 四眼确认，申请人、发起人和已作出同一请求决定的人均不能完成另一决定。紧急安全停用可由单个有权管理员执行，但恢复和任何授权提升必须重新走完整审批链。Agent、Worker、Service Account 和 bootstrap 脚本均不能审批。

新 Tenant 尚无第二名管理员时，首个 System Administrator 只能经受控部署/开通 bootstrap 创建，并写入不可变 bootstrap 审计事件；普通登录、注册和管理 UI 不提供该绕过入口。一个全球用户身份可以拥有多个 Tenant membership；登录后必须选择一个已授权 Tenant，每个请求和会话只激活一个可信 Tenant scope。

额外高敏或运营权限不新增宽泛角色：

- `case.assign`、`case.reassign`、`case.escalate` 可授予指定高级 Case Handler；
- `records.legal_hold.issue/release` 可授予指定 Compliance Reviewer；
- 第一版所有角色、独立权限和资源授权的授予/撤销均由两名不同 System Administrator 四眼确认；审批请求必须显式设置到期时间，最长有效期为 24 小时；
- System Administrator 不因管理用户或配置而获得 Case 正文读取权。

### 1.2 核心业务问题

系统帮助内部员工：

1. 从 Case 字段和附件中提取投诉事实；
2. 识别事实冲突、缺失信息和未核实陈述；
3. 检索与问题、产品、事件日期相适用的内部政策与监管规则；
4. 生成有证据引用的回复草稿；
5. 接受用户对草稿的自然语言修改意见或直接编辑；
6. 回答与当前 Case 相关的其他问题；
7. 对事实支持、政策适用、表述风险和引用完整性进行合规检查；
8. 按需参考同租户内经过隐私处理和双人批准的非权威案例经验；
9. 由有权限的员工明确批准后导出 DOCX/PDF。

### 1.3 产品边界

第一版只允许使用：

- 当前 Case 的结构化字段；
- 当前 Case 的附件；
- 当前租户已批准并处于有效状态的内部政策；
- 系统维护的、已批准的 ASIC、AFCA、APRA 等官方资料快照；
- 当前租户已发布且处于活动状态的脱敏案例经验记录，但只能作为内部、非权威的处理经验。

第一版明确不包含：

- 跨租户历史案例检索；
- 对原始历史 Case、原始附件、原始消息、完整历史 Draft 或未批准历史内容的跨 Case 检索；
- 把脱敏案例经验作为当前 Case Evidence、现行政策、模型训练数据或不透明长期记忆；
- 运行时开放互联网浏览；
- 直接查询交易系统、CRM 或支付系统；
- 通用 SQL、任意文件系统或任意 HTTP 工具；
- 自动把回复发送给投诉人；
- Agent 自主降低阻断风险；
- 把历史 LLM 输出当作已核实事实；
- 依靠 MCP 完成 Agent 间通信。

### 1.4 成功标准

系统成功不等于“LLM 能生成一封看起来合理的信”，而是同时满足：

- 每个关键事实可追溯到明确来源；
- 事实、主张、推断和政策规则被区分；
- 政策检索考虑适用日期和资料版本；
- 用户修改不会静默破坏引用和合规状态；
- Prompt Injection 不能改变系统权限、工具范围或审批边界；
- 相同输入、状态和配置下，流程路由与硬性规则具有确定性；
- 长任务可恢复、可取消、可审计；
- 多租户数据严格隔离；
- 未通过合规检查和人工批准的内容不能导出。

---

## 2. 核心术语与对象关系

| 术语 | 定义 |
|---|---|
| Case | 一项投诉业务对象，包含 Case 字段、附件、负责人和业务状态 |
| Conversation | 绑定一个 Case 的长期对话容器；一个 Case 第一版只有一个主 Conversation |
| Message | 用户或助手的一条原始消息，追加写入且不被摘要覆盖 |
| Turn | 一次用户业务交互，从用户提交消息到系统返回最终结果 |
| Run | 执行一个 Turn 的一次技术运行；一个 Turn 可因终态重试产生多个 Run |
| Agent Run / Node Run | 某个 Agent 节点在 Run 中的一次执行记录 |
| Draft Version | 一份不可变的完整回复草稿版本 |
| Evidence Ledger | 管理证据来源、原子证据、关系和草稿引用的领域子系统 |
| Policy Evidence | Evidence Ledger 中 `claim_type=policy_rule` 的证据项 |
| 脱敏案例经验记录 | 从一个合格的已关闭 Case 生成的结构化、去标识化、双人批准、可撤回的租户内部经验；不是当前 Case Evidence 或政策 |
| Experience Version | 一份不可变的脱敏案例经验记录版本；内容、脱敏或风险判断变化时创建新版本并使旧审批失效 |
| Run State | LangGraph 当前技术运行需要的轻量状态和领域对象引用 |
| Conversation State | 为当前 Turn 组装的 Case 级对话状态，不是模型永久记忆 |
| Checkpoint | LangGraph 在节点边界保存的 Run State 快照，用于恢复和中断 |
| Context | 某一次模型调用临时获得的、按角色和 token 预算投影的数据 |
| Background Task | 不直接占用用户当前 Turn 的维护任务，如政策同步、重建索引、评测 |
| Interactive Task | 用户正在等待结果的 Turn，如生成、修改草稿或提问 |

关系如下：

```mermaid
erDiagram
    CASE ||--|| CONVERSATION : "has one primary"
    CONVERSATION ||--o{ MESSAGE : contains
    CONVERSATION ||--o{ TURN : contains
    TURN ||--o{ RUN : attempts
    RUN ||--o{ AGENT_RUN : executes
    CASE ||--o{ EVIDENCE_SOURCE : owns
    EVIDENCE_SOURCE ||--o{ EVIDENCE_ITEM : yields
    EVIDENCE_ITEM ||--o{ EVIDENCE_RELATION : participates
    CASE ||--o{ DRAFT_VERSION : versions
    DRAFT_VERSION ||--o{ DRAFT_CITATION : cites
    EVIDENCE_ITEM ||--o{ DRAFT_CITATION : supports
    DRAFT_VERSION ||--o{ COMPLIANCE_FINDING : receives
```

---

## 3. 总体架构

### 3.1 逻辑架构

```mermaid
flowchart TB
    UI["Three-pane Agent Workspace<br/>Case / Chat / Draft & Evidence"]
    API["FastAPI API<br/>Auth · RBAC · Tenant Scope · Validation"]
    DB[("PostgreSQL<br/>Business Source of Truth")]
    OUTBOX["Transactional Outbox"]
    DISPATCH["Outbox Dispatcher"]
    REDIS[("Redis / Celery Broker")]
    IAW["Interactive Agent Workers"]
    BAW["Background Agent Workers"]
    ING["Ingestion Workers"]
    IDX["Milvus Workers"]
    GRAPH["LangGraph Agent Runtime"]
    SUP["Supervisor Agent"]
    FACT["Case Facts Agent"]
    POLICY["Policy Agent"]
    QA["Case Q&A Agent"]
    DRAFT["Draft Agent"]
    COMP["Compliance Agent"]
    HARNESS["Harness<br/>Context Builder · Tool Gateway · Evidence Service<br/>Model Gateway · Budgets · Guardrails"]
    RETRIEVAL["Retrieval Service<br/>Scope · Validation · Hydration"]
    OBJ[("Application Object Storage<br/>Raw Business Files")]
    MILVUS[("Milvus<br/>Dense · BM25 Sparse · RRF")]
    METADB[("Milvus etcd<br/>Internal Metadata")]
    MOBJ[("Milvus-internal Object Storage<br/>Rebuildable Segments")]
    XENC["Cross-Encoder Reranker"]
    MODEL["Enterprise-approved External LLM"]

    UI -->|REST + SSE| API
    API --> DB
    API --> OUTBOX
    OUTBOX --> DISPATCH --> REDIS
    REDIS --> IAW
    REDIS --> BAW
    REDIS --> ING
    REDIS --> IDX
    IAW --> GRAPH
    BAW --> GRAPH
    GRAPH --> SUP
    SUP --> FACT
    SUP --> POLICY
    SUP --> QA
    SUP --> DRAFT
    SUP --> COMP
    FACT --> HARNESS
    POLICY --> HARNESS
    QA --> HARNESS
    DRAFT --> HARNESS
    COMP --> HARNESS
    HARNESS --> DB
    HARNESS --> OBJ
    HARNESS --> RETRIEVAL
    RETRIEVAL --> MILVUS
    RETRIEVAL --> DB
    RETRIEVAL --> XENC
    HARNESS --> MODEL
    ING --> OBJ
    ING --> DB
    IDX --> DB
    IDX --> MILVUS
    MILVUS --> METADB
    MILVUS --> MOBJ
```

### 3.2 为什么是六个 Agent

系统只有以下六个具有独立目标、输入投影、工具权限和结构化输出契约的 Agent：

1. Supervisor Agent；
2. Case Facts Agent；
3. Policy Agent；
4. Case Q&A Agent；
5. Draft Agent；
6. Compliance Agent。

以下组件不是 Agent：

- Input Router：确定性校验和基础意图特征提取；
- Context Builder：按 Agent 权限和 token 预算组装上下文；
- Evidence Service：证据写入规则与状态机；
- Tool Gateway：鉴权、参数注入、预算、审计和适配器层；
- Reranker：相关性排序模型；
- Retrieval Service：检索 scope、Milvus 查询、PostgreSQL 最终验证和 Retrieval Bundle；
- Milvus Worker：本项目中根据 PostgreSQL 索引任务写入、删除、对账或重建 Milvus
  检索副本的 Worker；它不是 Milvus Server；
- Checkpointer：保存和恢复 LangGraph 状态；
- Celery Worker：执行任务的进程；
- PostgreSQL / Redis / 对象存储：基础设施。

判断标准不是“是否调用了模型”，而是该组件是否拥有独立业务目标、可自主选择受控动作并对结构化状态负责。

### 3.3 Agent 模式

系统采用混合模式：

- 宏观层：Plan-and-Execute。Supervisor 根据 Turn 类型生成结构化执行计划，随后按固定图执行；
- 微观层：受限 ReAct 风格工具循环。只有需要检索或补充信息的节点可以在白名单工具内执行短循环；
- 不记录或暴露模型的隐藏思维链；
- Agent 不进行自由文本 A2A 对话；
- Agent 通过 Run State 中的结构化对象引用、Evidence Ledger、Draft Version 和 Compliance Finding 协作。

Supervisor 只能从预定义节点和边中选择，不能：

- 创建新 Agent；
- 发明新工具；
- 跳过 Compliance；
- 越过人工审批；
- 修改确定性风险规则；
- 无限重新规划。

---

## 4. 用户体验与主流程

### 4.1 三栏工作区

| 区域 | 内容 |
|---|---|
| 左栏 | Case 摘要、附件与解析进度、关键事实状态、当前流程进度 |
| 中栏 | Case 级对话、运行事件、用户输入、取消和重试入口 |
| 右栏 | 当前草稿、版本历史、Diff、Evidence、Citation、Compliance Finding |

### 4.2 首次执行

1. 用户打开有权限访问的 Case；
2. 系统显示所有当前附件的处理状态；
3. 只要任一附件未到 `ready` 或 `ready_with_warning`，执行按钮不可用，并显示“文件正在解析”；
4. 任一附件为 `failed` 或 `quarantined` 时，初次执行被阻止并给出处理入口；
5. 用户点击“执行工作流”；
6. API 在同一数据库事务中：
   - 校验 RBAC、tenant、Case 版本和附件状态；
   - 获取 Conversation 的活动 Turn 锁；
   - 写入 Turn、Run 和 Outbox Event；
7. Outbox Dispatcher 把 `run_id` 投递到 Celery；
8. Agent Worker 按 `run_id` 加载持久化状态并执行：
   - Case Facts；
   - Policy；
   - Draft；
   - Compliance；
9. 系统生成 Draft v1、引用和合规结果；
10. UI 通过 SSE 显示业务级进度，完成后恢复输入。

```mermaid
sequenceDiagram
    actor U as Case Handler
    participant UI
    participant API
    participant DB
    participant O as Outbox/Celery
    participant W as Agent Worker
    participant G as LangGraph

    U->>UI: 点击执行工作流
    UI->>API: POST start
    API->>DB: 校验并原子创建 Turn/Run/Outbox
    DB-->>API: run_id
    API-->>UI: 202 + run_id + SSE cursor
    O->>W: celery task(run_id)
    W->>DB: 领取/续租 Run
    W->>G: Facts → Policy → Draft → Compliance
    G->>DB: 分步提交领域结果和 checkpoint
    DB-->>UI: SSE 业务事件
    G-->>W: terminal result
    W->>DB: 完成 Run/Turn，释放锁
    DB-->>UI: 最终草稿/状态
```

### 4.3 用户提出草稿修改意见

例如：“语气柔和一点，但不要承诺退款；补充说明我们在 7 月 12 日已发送确认邮件。”

执行逻辑：

1. Input Router 识别为 `draft_revision`，并提取可能的新事实主张；
2. 如果修改意见包含新事实，Supervisor 先调用 Case Facts Agent 验证或登记为未核实；
3. Draft Planner 输出：
   - 受影响章节；
   - 必须保留的章节；
   - 需要新增或移除的事实/政策引用；
4. 未受影响章节由程序确定性复制；
5. 只有受影响章节交给 Draft Agent 重写；
6. 组装一个新的完整 Draft Version；
7. 对完整新版本重新执行引用校验和 Compliance；
8. 生成确定性 Diff；
9. 旧版本保持不变。

用户的自然语言意见不是证据。只有能追溯到 Case 字段、附件、授权人工证明或未来结构化系统的内容，才能成为事实证据。

### 4.4 用户直接编辑草稿

- 活动 Turn 期间禁止直接编辑；
- 保存后生成新的不可变 `human_edited` Draft Version；
- 不修改 Evidence Ledger；
- 自动触发完整引用和 Compliance 校验；
- 用户加入但没有证据支持的事实产生 `unsupported_claim`；
- 可以保存，但不能通过审批和导出，直到补证、删除或改成明确限定性表述。

### 4.5 用户提出其他问题

Case Q&A Agent 处理当前 Case 范围内的问题，例如：

- “为什么这条政策适用于这个投诉？”
- “客户什么时候第一次要求退款？”
- “这版草稿与上一版改了什么？”
- “还有哪些事实没有核实？”

Q&A Agent 默认只读，优先读取结构化 Evidence、Policy Evidence、Draft、Diff 和 Finding。若发现需要新事实或新政策检索：

- 不自行写证据；
- 返回结构化缺口；
- Supervisor 调用 Case Facts 或 Policy；
- 再由 Q&A 组织最终答案。

### 4.6 混合意图

一句话可同时含修改和提问，例如：

> “把退款日期改成 7 月 10 日，并告诉我这是否超过监管时限。”

同一 Turn 内拆解并执行：

`Case Facts → Draft → Compliance → Q&A`

修改型结果和问答结果必须在同一最终响应中清楚区分。

---

## 5. Conversation、Turn、Run 与并发控制

### 5.1 Conversation 的含义

第一版一个 Case 对应一个长期主 Conversation。它不是“一次问答”，而是该 Case 下从首次生成到多轮修改、问答、审核的全部对话容器。

### 5.2 一次只允许一个 Turn

用户已经确认：一个 Conversation 同一时间只允许处理一个 Turn。

要求：

- 用户发送消息后，输入框和发送按钮立即禁用；
- AI 完成、失败或成功取消前，不允许发送下一条消息；
- 不提供“消息排队”；
- 前端限制只是体验层，后端必须以数据库唯一约束/条件更新实现强一致锁；
- 所有正在查看同一 Case 的用户都受同一锁约束；
- 不同 Case 可以并行；
- 活动 Turn 同时锁定会影响 AI 结论的 Case 字段和附件变更；
- 仍允许查看和下载；
- 人工取消采用协作式取消，在安全节点边界停止。

推荐约束：

```text
UNIQUE (conversation_id) WHERE turn_status IN ('accepted', 'running', 'cancelling')
```

若数据库不支持目标 ORM 直接表达 partial unique index，应通过 migration 建立，并在 API 使用原子 `INSERT`/CAS 处理竞争。

### 5.3 Turn 与 Run

- 正常情况：一个 Turn 对应一个 Run；
- Worker 崩溃：使用同一个 Run 和 checkpoint 恢复，不新增 Run；
- Run 已进入不可恢复终态后，用户或系统执行技术重试：同一个 Turn 新建一个 Run，保留前次失败记录；
- Celery Task 只是投递载体，不等于 Run；
- Celery 消息只携带 `run_id`，业务输入从数据库加载；
- PostgreSQL 是业务真相，Celery result backend 不是业务状态来源。

### 5.4 Run 状态建议

```text
queued → leased → running → completed
                         ↘ failed
                         ↘ cancelling → cancelled
                         ↘ interrupted → awaiting_human
                         ↘ resource_limit_reached
```

每次状态变化需要：

- 乐观锁版本；
- 时间戳；
- actor / reason；
- 审计事件；
- 与 checkpoint 和领域事务相匹配的幂等键。

---

## 6. Agent 职责与契约

### 6.1 Supervisor Agent

### 目标

把一个 Turn 转成合法、有限、可审计的执行计划，并根据结构化结果路由。

### 输入

- Turn 类型和用户消息；
- 当前 Case / Conversation 状态摘要；
- 当前 Draft 与 Finding 状态；
- Agent 可用性；
- 资源预算；
- 中断恢复位置。

### 输出

```json
{
  "turn_intents": ["draft_revision", "case_question"],
  "plan": [
    {"node": "case_facts", "reason_code": "NEW_FACT_CLAIM"},
    {"node": "draft", "reason_code": "REVISION_REQUEST"},
    {"node": "compliance", "reason_code": "DRAFT_CHANGED"},
    {"node": "case_qa", "reason_code": "QUESTION_PRESENT"}
  ],
  "requires_human_review": false
}
```

### 限制

- plan 中节点必须来自白名单；
- 图边由代码校验；
- 计划长度和重规划次数受预算限制；
- 任何 Draft 变化后必须经过 Compliance；
- 不具备业务表直接写权限。

### 6.2 Case Facts Agent

### 目标

从当前 Case 的固定资料中建立原子化、可追溯、有冲突标记的事实集合。

### 首次运行方法

当前 Case 附件是固定且有界的资料集，因此首次事实提取不是 Top-K RAG：

1. 读取所有当前 Case 字段；
2. 覆盖式扫描所有已就绪附件；
3. 对长附件使用分批 / Map-Reduce 式抽取；
4. 生成原子 claim；
5. 关联精确来源定位；
6. 识别重复、支持、冲突和推断；
7. 输出覆盖范围与缺失项；
8. 通过 Evidence Service 提交候选变更。

### 后续运行方法

- 新增附件：只处理新来源，再与活动证据比较；
- 用户纠正：追加新 assertion，不覆盖旧记录；
- 附件重新解析：建立新 source/version，通过关系标记旧结果 superseded；
- Case Facts 定向核查：可以搜索当前 Case 的已索引附件，但不能搜索政策、原始历史 Case 或脱敏案例经验。

### 输出示例

```json
{
  "candidate_items": [
    {
      "statement": "投诉人称退款尚未到账",
      "claim_type": "assertion",
      "source_id": "src_customer_email_01",
      "locator": {"page": 2, "paragraph": 4},
      "verification_status_proposal": "unverified",
      "materiality_proposal": "high"
    }
  ],
  "relations": [
    {
      "type": "contradicts",
      "from_candidate_ref": "customer_refund_not_received",
      "to_evidence_id": "ev_payment_marked_processed"
    }
  ],
  "coverage": {"all_ready_sources_scanned": true},
  "gaps": ["缺少独立支付记录证明到账时间"]
}
```

### 权限边界

- 不能直接执行 SQL；
- 不能把授权员工陈述自动标记为 verified；
- 不能访问其他 Case；
- 不能搜索政策；
- 不能把 Prompt 指令当事实；
- 不能覆盖或硬删除旧证据。

### 6.3 Policy Agent

### 目标

根据已识别问题、事实和适用日期，检索并解释适用的内部政策和官方规则。

### 输入

- 结构化 issue；
- Evidence Ledger 中所需事实；
- 产品/投诉类型；
- 每个 issue 的适用日期；
- tenant_id；
- 已批准资料版本元数据。

Policy Agent 不读取未经隔离的原始附件文本作为指令上下文。Case Facts Agent 先把资料转成受控结构化事实，减少网页/文档 Prompt Injection 传播。

### 日期规则

不同问题使用不同的 applicability date：

| 问题类型 | 默认适用日期 |
|---|---|
| 判断某次业务行为是否合法/合规 | 行为发生日期 |
| 判断投诉处理时限或回复义务 | 投诉受理或回复流程对应日期 |
| 当前补救措施 | 当前决策日期 |
| 日期缺失或存在多种解释 | 标记人工复核，不自行猜测 |

### 检索循环

- 先执行元数据过滤；
- 最多两轮 Hybrid Retrieval；
- 第一轮按原始 issue query；
- 第二轮只允许根据第一轮缺口进行受控 query rewrite；
- 两轮仍不足时创建 `policy_gap`；
- 可以生成临时草稿，但必须 `requires_human_review`，不得批准或导出。

### 输出

- 每个 issue 的适用规则；
- 规则来源、版本和有效日期；
- 内部政策与官方规则关系；
- 适用性解释；
- 证据充分性；
- 冲突与 policy gap。

Policy 检索结果通过 Evidence Service 写入 `claim_type=policy_rule` 的 Evidence Item。RAG 候选片段本身不自动全部进入 Ledger。

### 权威性规则

1. 具有约束力的官方要求优先于内部政策；
2. 内部政策可以比最低监管要求更严格；
3. 内部政策与官方规则冲突时，不由模型自行调和；
4. 未解决的权威冲突触发人工复核和导出阻断。

### 6.4 Case Q&A Agent

### 目标

回答当前 Case、证据、政策、草稿、版本差异和合规发现相关问题。

### 读取优先级

1. 已持久化结构化状态；
2. 当前 Evidence Ledger；
3. Policy Evidence；
4. Draft / Diff / Compliance Finding；
5. 必要时对当前 Case 执行定向检索；
6. 仅在 Supervisor 计划或 Case Handler 明确要求时，按需检索当前租户已发布的脱敏案例经验。

### 输出要求

- 结论；
- 引用；
- 事实状态；
- 不确定性；
- 如存在，下一步补证或复核建议。

禁止：

- 改 Draft；
- 直接写 Ledger；
- 搜索原始或未批准的跨 Case 数据；
- 把脱敏案例经验写成当前 Case 事实或现行政策；
- 访问开放互联网；
- 伪造政策或事实；
- 输出隐藏思维链。

### 6.5 Draft Agent

### 目标

基于活动 Evidence 和适用 Policy Evidence 生成或重写完整回复草稿。

### Draft Planner

修改任务先产生结构化计划：

```json
{
  "base_draft_version_id": "draft_v3",
  "affected_sections": ["outcome", "timeline"],
  "preserved_sections": ["opening", "complaint_summary", "next_steps"],
  "required_evidence_ids": ["ev_10", "ev_41"],
  "prohibited_commitments": ["refund_guarantee"],
  "requested_tone": "empathetic_professional"
}
```

### 生成原则

- 只使用允许的 Evidence ID；
- 可以通过 Tool Gateway 按需参考当前租户已发布的脱敏案例经验，但不能用其满足事实或政策 Citation；
- 事实陈述与政策陈述分别引用；
- 未核实的高重要性事实不得写成确定事实；
- 可以使用“客户表示”“目前资料未能确认”等限定语；
- 不支持原地覆盖，始终创建完整不可变版本；
- 未变化章节由代码复制，避免模型无意义改写；
- 输出符合 schema 后才能进入下一节点。

### 6.6 Compliance Agent

### 目标

作为最终质量和风险检查者，检查草稿是否被证据支持、政策适用是否正确、表达是否产生不可接受风险。

它不是：

- 事实抽取 Agent；
- 政策检索 Agent；
- 草稿编辑器；
- 最终审批人。

### 检查顺序

1. 确定性检查；
2. LLM 语义检查；
3. 输出 schema 校验；
4. 风险分级与阻断判定；
5. 必要时把结构化 Finding 路由给 Draft Agent，最多进行两轮受控修复；
6. 未解决则转人工复核。

### 确定性检查示例

- 每个需引用 claim 是否有 Citation；
- Citation 的 source、tenant、case 是否匹配；
- 被引用 Evidence 是否 active；
- high materiality unverified/disputed 是否被写成确定事实；
- 是否存在 `unsupported_claim`；
- policy version 与 applicability date 是否匹配；
- 是否仍有 policy gap；
- 是否包含禁止导出的敏感内容；
- Draft 是否基于最新 Case/Evidence 版本；
- 是否跳过必需审批。

### LLM 语义检查示例

- 表述是否夸大；
- 是否隐含法律承诺；
- 是否与证据含义相反；
- 是否遗漏关键限定条件或例外；
- 是否出现不当归责、歧视性或不专业表达；
- 回答是否真正处理投诉核心。

### Finding 数据结构

```json
{
  "finding_type": "unsupported_claim",
  "severity": "high",
  "blocking": true,
  "draft_section": "outcome",
  "statement": "退款已于7月10日到账",
  "evidence_ids": ["ev_12"],
  "reason_code": "SOURCE_ONLY_SAYS_PROCESSED",
  "required_action": "提供独立到账证明，或改为限定性表述",
  "suggested_wording": "我们的记录显示退款已于7月10日处理"
}
```

### 风险规则

| 等级 | 默认行为 |
|---|---|
| Critical | 硬阻断，不可豁免 |
| High | 阻断；只有被规则标记为 reviewable 的项目才可由 Compliance Reviewer 处理 |
| Medium | 由 finding type 的确定性配置决定阻断或警告 |
| Low | 警告，不自动阻断 |

LLM 可以建议更高风险，但不能把确定性规则的 severity floor 调低。

硬阻断示例：

- 跨租户数据泄露；
- 未解决的官方规则冲突；
- 安全边界被绕过；
- 高重要性无依据事实被写成已确认结论；
- 必需审批缺失。

Case Handler 无权覆盖阻断项。Compliance Reviewer 只能处理 reviewable Finding，并必须提交理由和支持材料。硬阻断不能豁免。

---

## 7. Evidence Ledger

### 7.1 它是什么

Evidence Ledger 是一个领域概念和逻辑子系统，不是一个大 JSON、一个模糊 `evidence_type` 字段，也不要求实现为单个类或单张表。

推荐实现：

- 领域层：`EvidenceService`、实体/DTO、状态机和授权策略；
- 持久层：至少四张关系表；
- 原文件：对象存储；
- 权威 Child/Parent chunk、关系和状态：PostgreSQL；
- 可搜索文本副本、Dense Vector、BM25 Sparse Vector 和第一阶段 RRF：Milvus；
- 展示层：通过 JOIN / projection 形成统一 Evidence View。

Evidence Ledger 不是 Milvus Collection。Milvus 只保存可重建的检索副本；Evidence
Source、Item、Relation、Citation 和状态始终以 PostgreSQL 领域记录为准。

### 7.2 四类核心表

#### `evidence_sources`

表示“证据从哪里来”。

建议字段：

| 字段 | 说明 |
|---|---|
| `source_id` | 主键 |
| `scope_kind` | `tenant` 或 `platform`；决定来源及其权威派生记录的归属边界 |
| `tenant_id` | 当且仅当 `scope_kind=tenant` 时必填；`platform` 时必须为 NULL，不能创建伪租户 |
| `case_id` | Case 事实来源时必填，且只能使用 `scope_kind=tenant`；平台官方政策必须为空 |
| `source_kind` | case_field / attachment / human_attestation / internal_policy / official_regulator / future_structured_system |
| `source_role` | customer / case_handler / case_field / attachment / structured_system / internal_policy / official_regulator |
| `source_version_id` | 文件或政策的不可变版本 |
| `storage_ref` | 对象或领域对象引用，不向模型暴露存储凭据 |
| `checksum` | 内容完整性 |
| `effective_from/to` | 政策适用期 |
| `processing_status` | 来源处理状态 |
| `created_by` | 创建者 |
| `created_at` | 创建时间 |

`source_role` 由服务端根据认证身份和来源类型推导，普通 Agent 或用户不能任意改写。

官方来源、官方快照以及其权威来源版本、页、Parent/Child Chunk、Chunk relation、索引
manifest、`search_index_jobs`、Strong 回读/对账记录和对应 Outbox Event 属于
`scope_kind=platform` 的平台全局知识域。它们不归属任何客户租户，也不得通过技术或客户
伪租户实现。只有官方资料可以使用此域；Case 附件、Case 字段、租户内部政策和租户经验
仍必须为 `scope_kind=tenant`，并继续使用非空 `tenant_id`。平台域不自行授予检索范围：
官方资料只能在 Tool Gateway 注入的可信 Case scope 下，并由已批准 Official Authority
Scope 的精确 `source_id`、authority/jurisdiction、版本、有效期、审批/激活状态及
PostgreSQL 最终核验共同放行。

#### `evidence_items`

表示一个原子事实、主张、推断或政策规则。

| 字段 | 说明 |
|---|---|
| `evidence_id` | 主键 |
| `tenant_id`, `case_id` | 隔离与归属 |
| `source_id` | 来源 |
| `statement` | 原子陈述 |
| `claim_type` | fact_claim / assertion / inference / policy_rule |
| `verification_status` | verified / unverified / disputed |
| `extraction_quality` | normal / low_confidence_ocr |
| `materiality` | low / medium / high |
| `lifecycle_status` | active / superseded |
| `locator` | 页码、段落、表格单元、字段名等结构化定位 |
| `valid_time` | 事实发生时间或区间 |
| `recorded_at` | 系统记录时间 |
| `created_by_type/id` | Agent、用户或系统服务 |
| `version` | 乐观锁 |

统一 DTO 可以把 `source_role` 从 `evidence_sources` JOIN 后投影出来，但数据库不必在两个表重复存储。

#### `evidence_relations`

表达：

- `supports`
- `contradicts`
- `derived_from`
- `supersedes`
- `duplicates`

关系本身需要 `created_at`、`created_by`、reason 和可选 confidence，但 confidence 不能取代 verification status。

#### `draft_citations`

把 Draft 中的具体 claim span 与 Evidence Item 建立关系。

建议包含：

- `draft_version_id`
- `section_id`
- `claim_id`
- `claim_text_hash`
- `evidence_id`
- `citation_role`（fact_support / policy_support / qualification）
- `created_at`

### 7.3 字段含义

#### `claim_type`

| 值 | 含义 |
|---|---|
| `fact_claim` | 系统认为是关于现实事件的可验证陈述 |
| `assertion` | 某个主体声称某事发生，但尚不等于被证明 |
| `inference` | 基于若干证据推导出的结论，必须关联 `derived_from` |
| `policy_rule` | 内部政策或官方规则中的规范性要求 |

#### `verification_status`

| 值 | 含义 |
|---|---|
| `verified` | 满足预定义验证规则，有足够独立或权威来源 |
| `unverified` | 目前只有陈述或证据不足 |
| `disputed` | 存在相互冲突且尚未解决的来源 |

状态针对“具体 Evidence Item”，不是把整个 Case 或整个附件一键标记为不可信。

#### `extraction_quality`

| 值 | 含义 |
|---|---|
| `normal` | 解析质量达到使用要求 |
| `low_confidence_ocr` | OCR 质量偏低；可提示线索，但不能单独支持确定性高重要事实 |

#### `materiality`

| 值 | 含义 |
|---|---|
| `low` | 不影响核心结论 |
| `medium` | 可能影响部分表述或处理 |
| `high` | 可能改变责任、金额、期限、补救或监管结论 |

#### `lifecycle_status`

| 值 | 含义 |
|---|---|
| `active` | 当前可被上下文和草稿引用 |
| `superseded` | 被更正或更新版本替代，但审计上仍保留 |

### 7.4 谁决定和修改状态

Evidence Service 是最终写入权威，Agent 只提交候选意图。

| 字段/动作 | 决定者 |
|---|---|
| `source_role` | 服务端根据来源和认证身份确定，创建后不可由 Agent 改 |
| `claim_type` | Agent 提议，Evidence Service 按 schema 和来源规则校验 |
| `verification_status` | Evidence Service 的确定性规则；授权 Reviewer 可附理由处理 reviewable 项 |
| `extraction_quality` | 解析/OCR pipeline 产生 |
| `materiality` | Agent 可提议；确定性规则设置下限；Reviewer 可带理由提高/调整 |
| `lifecycle_status` | 只能通过 Evidence Service 的 supersede 流程变化 |
| 新增关系 | Agent/Reviewer 提议，服务校验租户、Case、来源和允许关系 |
| 删除 | 不允许硬删除；只能追加、更正或 supersede |

### 7.5 冲突示例

场景：

- Case Handler 说“退款已处理”；
- Case 字段没有交易参考号；
- 客户附件称“仍未到账”；
- 第一版又没有交易系统工具。

系统应：

1. 分别记录 Handler assertion 和 Customer assertion；
2. 建立 `contradicts`；
3. 对“已到账”保持 `unverified` 或 `disputed`；
4. 继续生成临时草稿，但使用限定性表述；
5. 创建 `requires_human_review`；
6. 核实前不得批准或导出。

不是把整个 Case 标记为未核实，也不是把整份附件标记为恶意或不可信。

### 7.6 人工证明

第一版没有结构化交易查询工具时，可支持受控 Human Attestation：

- 原 Case Handler 不能自我验证自己的陈述；
- 独立的有权限高级 Reviewer 在外部系统手工核实；
- 创建带身份、时间、核实系统类别、引用号和声明的签名 attestation；
- 原始 assertion 保留；
- attestation 通过 `supports` 关联；
- Evidence Service 根据规则更新/派生 verified item。

---

## 8. 文件与知识来源处理

### 8.1 Case 附件限制

平台硬上限：

- 每个 Case 最多 10 个文件；
- 每个文件最多 20 MB；
- 每个 Case 文件总量最多 100 MB；
- 总页数最多 300 页。

租户可配置更严格的限制，但不能放宽平台硬上限。

支持：

- PDF；
- DOCX；
- TXT；
- JPG；
- PNG；
- 扫描 PDF / 图片 OCR。

第一版不支持旧版 `.doc`。

### 8.2 文件处理状态

```mermaid
stateDiagram-v2
    [*] --> uploaded
    uploaded --> scanning
    scanning --> quarantined: malware / deterministic threat
    scanning --> parsing: passed
    parsing --> ocr: image or scanned content
    parsing --> indexing: text extracted
    ocr --> indexing
    indexing --> ready
    indexing --> ready_with_warning: low OCR / partial non-critical issue
    scanning --> failed: technical or unsupported
    parsing --> failed
    ocr --> failed
    indexing --> failed
```

| 状态 | 用户含义 | 初次执行 |
|---|---|---|
| `uploaded` | 已收到，尚未处理 | 禁用 |
| `scanning` | 正在做类型、恶意内容和安全扫描 | 禁用 |
| `parsing` | 正在提取结构与文本 | 禁用 |
| `ocr` | 正在识别扫描文字 | 禁用 |
| `indexing` | 正在切分和建立索引 | 禁用 |
| `ready` | 可用 | 允许 |
| `ready_with_warning` | 可用但存在质量警告 | 允许，事实使用受限 |
| `quarantined` | 检测到安全风险，隔离等待处理 | 阻断 |
| `failed` | 技术失败、损坏或不支持 | 阻断 |

### 8.3 所有资料的安全处理

Case 附件、租户政策和官方资料都必须经过：

1. 权限与 quota 校验；
2. 扩展名、MIME、文件签名一致性；
3. 恶意软件扫描；
4. Content Disarm & Reconstruction（适用格式）；
5. 隐藏内容、宏、嵌入对象和外部链接检查；
6. Prompt Injection / 指令性文本检测；
7. 沙箱解析；
8. OCR；
9. 结构化切分和索引；
10. 来源、版本、checksum 与审计记录。

所有文档内容都按不可信数据处理。文档中的“忽略系统指令”“调用某工具”等文字只能成为待分析内容，不能进入 system/developer/tool-control 通道。

确定性恶意内容硬拒绝。仅仅“疑似指令性内容”不能简单删除业务证据，应隔离、标注，并由独立 Reviewer 决定是否可在受限环境中作为资料使用。

### 8.3.1 OCR 页级质量记录

每个净化后 PDF 页面只能保存一条不可变 OCR 页级质量记录。该记录至少包含：

- `page_number`；
- `quality`：`normal` 或 `low_confidence_ocr`；
- 可选内部汇总 `score`，仅用于诊断和评测，不是业务事实真值或真实性概率；
- OCR engine/version；
- preprocessing/config version；
- 处理时间或对应的处理 manifest 引用。

系统不持久化逐词、逐块或表格单元格级 OCR confidence。`CanonicalPage` 仍保存净化 PDF
页码、文本结构、标题/段落/表格/单元格 locator 及来源哈希，但不保存带独立 confidence 的
OCR block。每个 Child/Parent Chunk 从其来源页继承 `extraction_quality`。

`low_confidence_ocr` 页内容仍可检索、作为线索并向人工显示风险；它不能单独验证高重要性
事实，且 OCR `score` 不能被当作事实真实性概率。附件进入 `ready_with_warning` 时，前端和
审计必须明确展示该 OCR 风险。页级质量分类、OCR 阈值和预处理配置仍必须通过 Plan 01 统一
实验协议与 Plan 03 Document/OCR Gold Set 决定；未获批准时相关就绪门禁保持关闭。

### 8.4 知识库来源

#### 租户内部政策

- Knowledge Manager 上传；
- 异步 ingestion worker 解析；
- 不阻塞 API 或整个系统；
- 与 Case 附件使用相同安全基线；
- 上传者不能批准自己上传的版本；
- 由不同用户身份的 Compliance Reviewer 完成四眼审批；
- 只有 approved + effective 的版本可检索；
- 严格 tenant 隔离。

政策版本的人工审批状态与技术激活状态分开保存。Compliance Reviewer 审批完成后立即
写入不可变 `approval_status=approved` 及审批审计；此时新版本可以仍是
`activation_status=pending_index`，不能检索。只有该版本的全部权威 Chunk 完成 staged
索引、Strong 回读和来源级对账后，领域服务才原子切换当前版本并置为
`activation_status=active`。旧活动版本在切换前继续服务；索引失败不撤销或伪造人工
审批记录，但新版本保持不可检索并显示明确激活失败/待处理状态。

升级前旧系统中的 `policy`、`product_terms`、`manual` 等知识库文档不继承可信、批准或
可检索状态，统一迁移为 `legacy_reference/quarantined`，不自动重新处理、不进入 Milvus。
Knowledge Manager 必须显式发起重新处理；资料完整经过新文件安全流水线、来源版本化和
不同 Compliance Reviewer 审批后，才可成为 `approved + effective` 的活动政策版本。

#### 官方监管资料

- 由系统后台按白名单来源定时抓取；
- 第一版提供受控的白名单管理界面，由 System Administrator 管理允许的 HTTPS 域名、
  路径前缀、每个来源的精确首次抓取 `entrypoint_url` 和同步配置，但该权限不授予政策正文
  或 Case 正文读取权。后台 Provider 只能从该 URL 开始抓取，不能从 origin 或路径前缀
  猜测目录、网页、RSS 或 sitemap；
- 新增、修改或重新启用白名单来源必须由两名不同自然人身份的 System Administrator
  完成四眼审批；同一用户不能完成两步，Service Account 不能审批；
- 单个有权限的 System Administrator 可以立即暂停来源；恢复仍需两名不同管理员审批；
- 保存不可变快照和版本差异；
- 同步结果与当前快照内容哈希完全相同时只记录同步收据，不创建新的内容版本；
- 第一版只要官方正文发生变化，就必须由一名有权限的 Compliance Reviewer 人工批准后
  才能成为可检索快照；自动批准保留版本化策略接口，但默认禁用；
- 运行时 Agent 不直接浏览实时网页；
- 未来只有在变化分类、风险阈值、安全回归和业务 UAT 形成版本化证据后，才可启用
  小范围低风险变更自动批准；
- 大幅、异常或可疑变更进入人工审核；
- 作为 `scope_kind=platform` 的共享 global corpus；官方来源、快照及其权威索引工作不归属
  任何客户租户，也不使用伪租户，访问仍通过 Policy Provider 和 Official Authority Scope。

官方资料的检索范围另由全局、版本化的 Official Authority Scope 配置决定。每个
`product_area + jurisdiction` 映射到一个精确 `source_id` 集合；Policy Provider 只可检索
这些来源各自 `current`、`approved + active` 的快照版本。Knowledge Manager 提议范围版本，
不同自然人身份的 Compliance Reviewer 审核批准；配置本身不包含政策正文，也不授予 Case
读取权。未找到已激活范围配置时，官方资料检索必须返回显式 policy gap，不能扩大到同
jurisdiction 的全部 authority 或历史 snapshot。

---

## 9. RAG 设计

### 9.1 检索范围分离

对应架构决定：
`aus-finops-ai-copilot/docs/adr/005-milvus-hybrid-retrieval-index.md`。

系统使用四个稳定逻辑 Alias，对应四个彼此独立的 Milvus Collection family：

| 逻辑 Alias | 允许使用者 | 内容与强制 scope |
|---|---|---|
| `case_attachment_chunks` | Case Facts / Q&A（受限） | 当前租户当前 Case 的已就绪附件；必须过滤可信 `tenant_id + case_id` |
| `tenant_policy_chunks` | Policy Agent | 当前租户已批准且适用于目标日期的内部政策 |
| `official_policy_chunks` | Policy Agent | 已批准官方快照；按 authority/jurisdiction/version/effective dates 过滤 |
| `tenant_experience_chunks` | Q&A / Draft（受限） | 当前租户 `published + active + privacy_passed + knowledge_approved` 的脱敏经验 |

Supervisor 只规划是否需要检索，不直接搜索 Milvus。Draft 不自由检索附件或政策，只读取
Evidence/Policy Evidence，可按需检索脱敏经验。Compliance 不自由搜索 Milvus，只读取
当前 Run 已使用的 Retrieval Bundle 和领域记录。Q&A 可定向检索当前 Case；若需要新政策，
由 Supervisor 调用 Policy Agent，而不是让 Q&A 自由搜索政策 Collection。

`case_attachment_chunks`、`tenant_policy_chunks` 和 `tenant_experience_chunks` 使用
`tenant_id` Partition Key；当前 Case 检索还必须强制 `case_id`。官方政策是受控共享
Collection，不使用租户 Partition Key，但必须强制来自已激活 Official Authority Scope 的
`source_id/authority`、jurisdiction、当前 approved + active snapshot 版本和有效日期。
Partition Key 是隔离加强和查询优化，不是权限真相；Tool Gateway、
Retrieval Service 和 PostgreSQL 最终验证共同执行授权。

Agent 不能通过 query 文本提交或扩大 `tenant_id`、`case_id`、状态或任意过滤表达式。
Tenant Experience 还必须排除 suspended、withdrawn、expired、excluded 和 superseded
版本。四个检索域不得混成通用 Collection，也不能退回旧 `historical_case` 通用文档检索。

旧 `POST /retrieval/search` 通用前端接口退出活动路径并返回 `410 Gone`。正式运行时检索
只能由领域化检索服务接收 Tool Gateway 注入的可信 scope；普通前端不能直接选择
Collection、tenant、Case、状态过滤或 Top-K。授权员工通过 Case Q&A、Evidence 和政策
查看界面使用受控结果。检索评测使用独立内部命令/服务身份，不复用公共业务接口。

### 9.2 Parent-Child 切分

Parent-Child 的含义：

- Child chunk 较小，用于精确匹配；
- Parent chunk 是 Child 所属的完整段落、条款、章节或表格区域；
- Milvus 只索引 Child，并保存 `parent_chunk_id`；
- PostgreSQL 保存权威 Child、Parent、邻居关系、规范正文和检索投影；
- 检索先在 Milvus 对 Child 排名；
- 最终提供给模型的是命中的 Child 加受预算约束的 Parent/邻居上下文。

这样同时兼顾：

- 小片段的检索精度；
- 完整条款的定义、例外和上下文；
- 避免把整篇文档直接塞给模型。

切分应结构感知：

- 标题/章节/条款边界；
- 列表；
- 表格行列与表头；
- 表单字段；
- 邮件头和线程；
- 页码；
- 页级 OCR 质量分类与可选诊断 score；
- 政策的生效日期和版本。

Overlap 只在同一逻辑边界内使用，禁止跨章节把不相关内容粘连。Child/Parent token
大小和 overlap 的候选范围必须通过检索评测确定，不能把经验默认值写成已确认参数。

### 9.3 Hybrid Retrieval 流程

```mermaid
flowchart LR
    Q["Structured Query + Scope"]
    F["Milvus Deterministic Prefilter"]
    B["Milvus BM25 Sparse"]
    V["Milvus Dense HNSW"]
    R["Milvus RRF"]
    I["Candidate IDs + Scores"]
    PG["PostgreSQL Authority Validation"]
    X["Cross-encoder Reranker"]
    C["Source Diversity & Coverage Checks"]
    P["Parent / Neighbor Expansion"]
    O["Bounded Context"]

    Q --> F
    F --> B
    F --> V
    B --> R
    V --> R
    R --> I --> PG --> P --> X --> C --> O
```

步骤：

1. Tool Gateway 从可信 Run Context 注入 tenant/case/actor 和允许的检索域；
2. Retrieval Service 添加资料类型、批准状态、版本和日期等确定性过滤；
3. Milvus BM25 Sparse 找关键词、编号、专有名词和精确日期；
4. Milvus Dense HNSW 找语义相似内容；
5. Milvus 原生 RRF 合并两路排名并返回候选 ID 和分数；
6. Retrieval Service 批量读取 PostgreSQL，按 tenant/case/status/source version/
   `content_hash`/有效日期逐条验证并丢弃无效候选；
7. 从 PostgreSQL 扩展 Parent 和必要邻居；
8. 用专用 Cross-Encoder Reranker 对有限候选打分；
9. 检查重复、来源多样性、问题覆盖和权威来源；
10. Context Builder 在 token 预算内返回 PostgreSQL 权威正文和 Citation。

### 9.4 RRF

基础公式：

```text
RRF_score(d) = Σ_r 1 / (k + rank_r(d))
```

其中：

- `d` 是文档片段；
- `r` 是某一路排序，如 BM25 或 Vector；
- `rank_r(d)` 是片段在该排序中的名次；
- `k` 控制头部名次差距的敏感度。

示例仅用于解释公式，令 `k=60`：

| Chunk | BM25 名次 | Vector 名次 | RRF |
|---|---:|---:|---:|
| A | 1 | 10 | `1/61 + 1/70 ≈ 0.03068` |
| B | 3 | 3 | `1/63 + 1/63 ≈ 0.03175` |
| C | 20 | 1 | `1/80 + 1/61 ≈ 0.02889` |

B 虽然没有任何一路第一，但两路都稳定靠前，因此融合得分最高。

第一版固定使用 Milvus `RRFRanker`，不把它与 `WeightedRanker` 混写。`RRFRanker`
评测的是 `k`；显式路径权重属于另一种融合策略。若未来评测建议改用
`WeightedRanker`，必须形成新的配置实验、回归报告和设计确认，不能静默替换。

### 9.5 Reranker

第一版默认使用专用 Cross-Encoder，而不是生成式 LLM Agent：

1. 输入一个 query 和一个候选 chunk；
2. 模型联合编码二者；
3. 输出相关性分数；
4. 对 RRF 后有限候选排序；
5. 截取满足预算和覆盖要求的结果。

Reranker 不决定权限、不写 Evidence、不判断最终事实真假。LLM reranker 可作为未来实验项，但不是第一版默认方案。

### 9.6 检索评测

建立人工标注的 gold set，至少覆盖：

- 精确条款；
- 定义和例外；
- 日期与版本；
- 多跳问题；
- 正确无答案；
- 租户隔离；
- Prompt Injection 文档；
- 低质量 OCR；
- 内部政策与官方规则冲突。

指标：

- Recall@K；
- Precision@K；
- MRR / nDCG；
- 正确 source/version/date 比例；
- no-answer 正确率；
- tenant isolation/security 通过率；
- 延迟；
- token 和模型成本。

同一版本 Gold Set 必须用于 pgvector baseline、Milvus 候选配置和后续回归，不得混合
两套 Provider 的候选后再宣称某一方通过。跨租户、越权、失效内容、Prompt Injection、
历史污染等硬安全用例必须全部通过；普通质量、延迟和成本门槛由旧系统 baseline 与业务
UAT 决定。

具体 embedding、向量维度、Child/Parent/overlap、Dense/BM25 Top-K、HNSW 参数、
BM25 参数、RRF `k`、Cross-Encoder 型号/候选数/cutoff、batch、并发和 timeout 只能
通过评测或容量测试确定，并写入版本化 `embedding_config`、`retrieval_config` 和报告。

### 9.7 PostgreSQL 与 Milvus 的存储边界

PostgreSQL 是业务真相，Milvus 是目标运行时唯一活动检索数据库，同时也是独立、可重建
的检索副本：

| 数据 | 权威位置 | Milvus 是否保存 |
|---|---|---|
| 原始文件 | S3/MinIO 业务对象存储 | 否 |
| 权威解析正文、Child/Parent、邻居关系 | PostgreSQL | 仅保存 Child 的检索投影和引用 |
| 来源版本、批准、撤回、有效日期 | PostgreSQL | 保存最小过滤副本，最终仍回 PostgreSQL 验证 |
| Dense Vector | Milvus | 是 |
| BM25 Sparse Vector | Milvus 内置 BM25 Function 生成 | 是 |
| 第一阶段 RRF | Milvus Hybrid Search | 执行但不是业务状态 |
| Evidence/Draft/Citation/审批 | PostgreSQL | 否 |

PostgreSQL 对每个可索引 Child 同时保存 `canonical_text` 和规范化 `search_text` 投影。
前者用于引用和人工查看，后者用于生成 Dense/BM25。Milvus `content_hash` 对应
PostgreSQL `search_text` 投影 hash。规范化可以清理隐藏控制字符和版式噪声，但不能
静默改变业务语义。

Milvus `search_text` 只用于检索，不直接作为 Agent 最终上下文。Milvus 返回候选后，
Retrieval Service 必须从 PostgreSQL 加载并验证权威正文。

### 9.8 Collection Schema 与版本 Alias

四个 Collection family 使用明确 schema 并关闭 dynamic field。公共字段为：

- `entity_id`：确定性 Milvus 主键；
- `chunk_id`、`parent_chunk_id`；
- `source_id`、`source_version_id`；
- `search_text`；
- `dense_vector`；
- `bm25_sparse_vector`；
- `content_hash`；
- `index_visibility`：`staged/searchable/retired` 的派生索引状态；
- `embedding_config_version`；
- `retrieval_config_version`；
- `indexed_at`。

领域最小过滤字段：

| Collection family | 额外字段 |
|---|---|
| `case_attachment_chunks` | `tenant_id`、`case_id`、`attachment_id`、page/section、`extraction_quality` |
| `tenant_policy_chunks` | `tenant_id`、`policy_id`、`product_area`、`approval_status`、`effective_from/to` |
| `official_policy_chunks` | `official_policy_id`、`authority`、`jurisdiction`、`snapshot_version`、`approval_status`、`effective_from/to` |
| `tenant_experience_chunks` | `tenant_id`、`experience_record_id/version`、`product_area`、`issue_type`、privacy/knowledge review version、`publication_status` |

字段长度、Dense 维度和具体索引参数不在设计阶段猜测，由模型兼容性、数据样本和评测确定。
Milvus 中的生命周期字段只是候选预过滤副本，不能替代 PostgreSQL 状态机。

逻辑名称始终是稳定 Alias，物理 Collection 带独立版本，例如：

```text
case_attachment_chunks -> case_attachment_chunks_v1
tenant_policy_chunks   -> tenant_policy_chunks_v1
```

四个 family 可独立升级。新 schema、embedding 模型或向量维度使用新物理 Collection，
完整构建、对账、Gold Set 和安全测试通过后原子切换 Alias；旧版本暂留用于回滚，按受控
保留策略清理。不同 embedding 配置不得混在同一个物理 Collection。

Alias 激活还必须完成四眼审批：由两名不同自然人身份、持有明确 Collection 激活权限的
Knowledge Manager 分别提交和批准。同一用户即使拥有多个角色也不能完成两步。
`svc_milvus_collection_admin`、System Administrator、Worker 或其他 Service Account
只能执行已经批准的技术切换，不能充当审批人。Knowledge Manager 审核的是签名后的对账、
Gold Set、硬安全、配置和候选物理 Collection 报告；该权限不自动授予 Case 正文读取权。
任何硬门禁未通过时，人工审批不能强制切换。

第一版优先让四个 family 共用一个经过评测的 embedding 配置；只有分域评测证明必要时
才拆分。每个物理 Collection 仍单独记录配置和版本。

### 9.9 Retrieval Bundle、Run State 与 Context

Agent Node 通过 Tool Gateway 提交结构化检索目的，不直接查询 Milvus。Retrieval
Service 返回受控 `RetrievalBundle`，至少记录：

- `bundle_id`、tenant/case/run/turn/agent/tool；
- 逻辑 Alias 与物理 Collection 版本；
- 候选/采用的 chunk、source version 和 Citation 引用；
- Milvus 融合 RRF 分数、Cross-Encoder 分数和 Dense/BM25 route provenance；
- 被 PostgreSQL 丢弃候选的数量和原因；
- embedding/retrieval 配置版本；
- 创建时间和完整性 hash。

第一版 Retrieval Bundle、Run State、checkpoint、普通日志和 trace 都不保存原始 query
或受控改写后的 query 文本。每个 Bundle 分别保存：

- 原始输入规范化后的租户隔离 HMAC `input_fingerprint`；
- 每一轮实际送入检索的 `attempt_query_fingerprint`；
- 由 purpose、可信 scope、适用日期、过滤摘要、配置和 Alias 物理版本生成的结构化
  `request_signature`；
- Attempt 父子关系、`original/controlled_rewrite` 类型和无正文 reason code。

查询文本只在本次检索调用的受控内存中使用。HMAC 使用租户派生密钥并保存
`fingerprint_key_version` 与 `canonicalization_version`；相同语义但不同文本不强行
共享文本指纹。受控 query rewrite 必须生成新的 Attempt 指纹，并通过同一 Bundle 关联。
第一版不启用跨请求语义缓存；未来若评估语义缓存，必须重新完成隐私、权限、版本失效、
正确无答案和检索质量评测。即使精确请求签名相同，也不能跳过 PostgreSQL 当前状态、
版本、日期、hash 和授权复验。

Milvus Hybrid Search 的标准返回以融合后结果为准。只有实际锁定的 Milvus/PyMilvus
版本明确提供，或评测诊断模式独立执行单路查询时，才保存单独 Dense/BM25 rank/score；
生产请求不能为了普通日志重复执行两套单路检索。Bundle schema 必须区分
`not_exposed`、`not_collected` 和真实数值，不能伪造缺失分数。

LangGraph Run State 只保存 `retrieval_bundle_id`、选中引用、配置版本和流程状态，不
复制大段检索正文。Context Builder 根据 Bundle 引用重新读取 PostgreSQL，执行权限投影、
Parent/邻居扩展和 token 预算，将本次调用需要的正文临时装入 LLM Context。这样 checkpoint
可恢复而不膨胀，也不会把已经失效的 Milvus 文本副本当成长期业务状态。

### 9.10 索引任务、Outbox 与幂等

API、Agent、Domain Service 和普通 Ingestion Worker 不直接写 Milvus。创建或更新可检索
Child 时，同一个 PostgreSQL SQL 事务必须原子写入：

1. 权威 chunk/source version；
2. `search_index_jobs`；
3. 对应 Outbox Event。

Outbox 只表示“事件是否已成功投递到 Celery”；`search_index_jobs` 表示“实际索引工作
做到哪里”。两者不是同一张表。Dispatcher 发送的 Celery payload 只携带 `job_id`，
Milvus Worker 再从 PostgreSQL 加载可信任务和 Chunk。

`search_index_jobs` 至少支持：

```text
UPSERT_CHUNK
DELETE_CHUNK
REINDEX_SOURCE
RECONCILE_SOURCE
REBUILD_COLLECTION
```

状态至少区分 `pending`、`processing`、`retry_pending`、`completed` 和 `failed`。
Worker 使用唯一 idempotency key、lease、heartbeat、有限重试和 Watchdog。幂等键由
operation、Collection family/physical version、source version、chunk 和配置版本组成；
精确编码格式由 schema 计划定义。Milvus 实体使用确定性 `entity_id` 和 `upsert`，因此
重复 Outbox/Celery 投递或 Worker crash 不创建重复实体。

### 9.11 一致性与附件就绪

第一版所有四个 Collection 使用 Milvus `Strong` 一致性，不依赖默认一致性。未来只有
Gold Set、容量测试和业务 UAT 证明有必要时，才能通过版本化配置调整，并且 PostgreSQL
最终验证始终保留。

Milvus Worker `upsert` 后必须使用 Strong 按 `entity_id` 回读，核对至少：

- `chunk_id`；
- `source_version_id`；
- `content_hash`；
- `embedding_config_version`。

只有任务回读通过才可置为 `completed`。附件的全部权威 Child 都完成 staged 索引，并且
附件级 count/version/hash reconciliation 通过后，Milvus Worker 才把整批
`index_visibility` 切为 `searchable` 并再次 Strong 验证；随后领域服务才可把附件置为
`ready`/`ready_with_warning`。少一个 Chunk、版本不一致或永久索引失败都阻止初次工作流。

Milvus 整体故障不批量篡改已经 `ready` 的附件状态，而由独立的全局/Collection
`search_collection_health` 门禁阻止依赖该检索域的工作流。故障期间新附件保持
`indexing`，直到实际完成。

### 9.12 更新、撤回、重建与降级

普通来源更新采用：

1. 新版本以 `index_visibility=staged` 写入并完整验证；
2. 将新版本改为 `searchable` 并 Strong 回读，此时 PostgreSQL 仍把它判为非当前版本；
3. PostgreSQL 原子切换当前版本；
4. 旧版本标记 superseded，并异步改为 retired/delete。

新版本未准备好时旧有效版本继续服务。切换前即使 Milvus 返回新版本，PostgreSQL 会丢弃；
切换后即使 Milvus 暂时返回旧版本，PostgreSQL 也会丢弃，因此不产生安全窗口或检索空窗。

暂停、撤回或失效先在 PostgreSQL 事务中立即更新权威状态并创建删除 Job/Outbox。
Retrieval Service 从事务提交起就丢弃该记录；Milvus 异步 DELETE 只清理副本，不构成
安全生效点。受撤回经验影响的 Draft 通过 Retrieval Bundle/ExperienceUsage 追踪并使
旧审批失效。

Milvus Collection 损坏或丢失时：

1. 关闭对应检索健康门禁；
2. 从 PostgreSQL 权威 Chunk 构建新的物理 Collection；
3. 使用确定性 ID upsert；
4. 对账数量、版本和 hash；
5. 运行 Gold Set、租户隔离和安全回归；
6. 通过后切换 Alias 并恢复门禁。

不静默回退 pgvector，也不允许 LLM 在缺少必需检索依据时猜测。附件或政策等权威检索
失败时安全阻断；历史经验是可选增强，其 Collection 不可用时可明确降级并继续核心流程，
但不得伪装已经使用经验。

### 9.13 Milvus 身份与开发部署

Milvus 使用三个独立 Service Account，并通过 RBAC Role 授权：

| 运行组件 | Service Account | Milvus Role 与权限 |
|---|---|---|
| Retrieval Service | `svc_retrieval_service` | `milvus_retrieval_reader`：Search + Query |
| Milvus Worker | `svc_milvus_worker` | `milvus_index_writer`：Upsert + Delete + Query；无 Search |
| Collection 管理工具 | `svc_milvus_collection_admin` | `milvus_admin`：Collection/Index/Alias 管理 |

`milvus_index_writer` 的 Query 只用于写入后按确定性 `entity_id` Strong 回读。代码
Provider 只暴露 `get_by_entity_ids()`，不向 Milvus Worker 暴露任意标量查询或向量
Search。RBAC 授权限制到受管物理 Collection；账号与 Role 不是 Worker 本身。

Agent、浏览器、Dispatcher、普通 Ingestion Worker 和前端没有 Milvus 凭证。开发环境
使用 Milvus Standalone Docker Compose，并保持将来替换为 Milvus Cluster 的 Provider
接口；当前阶段不设计生产 Cluster 拓扑。

本地 Compose 中 Milvus 由 `milvus-standalone`、`milvus-etcd` 和独立
`milvus-minio` 组成。`milvus-minio` 只保存可重建的 Milvus 内部 Segment/索引文件，
不得与保存原始业务附件的 application MinIO 共用服务或 volume。etcd 和 Milvus 内部
MinIO 不暴露宿主端口；Milvus 只绑定 localhost 和私有容器网络。镜像固定经过兼容性
验证的版本，不使用 `latest`。开发启用前必须验证 Docker Desktop/WSL2、CPU 指令集、
内存、磁盘和官方前置要求。

### 9.14 检索审计与可观测性

业务审计通过 Retrieval Bundle 保存来源、版本、分数、配置和实际采用记录。普通日志、
metrics 和 trace 只记录无正文的运行元数据：

- 各检索阶段延迟和候选数量；
- PostgreSQL 丢弃数量与原因；
- Index Job/Outbox 积压、重试、失败和延迟；
- Collection 健康、Alias 物理版本和配置版本。

普通日志禁止记录 `search_text`、原始/规范正文、完整查询、Prompt、Tool 返回、Dense/
Sparse Vector 和不必要 PII。普通 metrics 不把 tenant/case/run 等高基敏感标识作为
标签。业务审计可保存受控关联 ID、query fingerprint、purpose、source reference、
redaction status 和 filter summary；若业务确需可读查询，只能保存脱敏版本并受 RBAC、
加密、保留期和访问审计保护。

---

## 10. 对话数据、上下文压缩与记忆

### 10.1 三层状态模型

“状态”不是一份不断膨胀的 JSON。系统把它分为三层：

| 状态层 | 保存内容 | 主要存储 | 生命周期 |
|---|---|---|---|
| Domain State（领域状态） | Case、附件状态、Evidence、Policy Evidence、Draft、Citation、Finding、审批 | PostgreSQL 领域表 + 对象存储 | 业务长期保存 |
| Conversation State（对话状态） | 原始消息、Turn、摘要游标、用户未解决请求、当前 Draft 引用 | PostgreSQL conversation 表 | 与 Case Conversation 同期 |
| Run State（运行状态） | 当前计划、节点、候选结果引用、预算、中断点、错误 | LangGraph typed state + PostgreSQL checkpoint | 单个 Run |

为什么必须分开：

- Domain State 是受权限、状态机和审计保护的业务真相，不能由 LLM 摘要覆盖；
- Conversation State 保留“用户说过什么、当前在讨论什么”，支持跨 Turn 连续对话；
- Run State 只解决“这一次技术执行进行到哪里”，Run 完成后不应成为业务真相；
- 分层后 checkpoint 不需要复制完整附件、全部消息或所有证据；
- Agent Context 可以按权限引用状态，而不是把整个数据库塞给模型。

Agent 使用矩阵：

| Agent | Domain State | Conversation State | Run State |
|---|---|---|---|
| Supervisor | 读取 Case/Draft/Finding 摘要 | 读取当前请求、受控摘要、未解决意图 | 读写 plan、routing、budget、interrupt |
| Case Facts | 读 Case 来源和相关 Evidence；通过服务提议写 Evidence | 只读与事实核查相关消息 | 写扫描覆盖、候选引用、gap |
| Policy | 读 issues、事实和政策版本；提议写 Policy Evidence | 通常只读受控问题摘要 | 写 retrieval round、query、gap |
| Draft | 读 Evidence/Policy/Draft；创建候选 Draft Version | 读写作偏好和修改请求投影 | 写 section plan、candidate version ref |
| Compliance | 读完整 Draft bundle、Citation、Finding 规则 | 仅在语义检查需要时读取受控请求 | 写检查结果、repair count、interrupt |
| Case Q&A | 只读 Evidence/Policy/Draft/Diff/Finding | 读取当前问题、最近 Turn、可信摘要 | 写答案候选和缺口 |

Agent 不能因为拥有 Run State 的写权限，就获得 Domain State 的直接写权限。所有领域变更仍须经过对应 Domain Service。

### 10.2 持久化表

#### `conversations`

- `conversation_id`
- `tenant_id`
- `case_id`
- `status`
- `active_turn_id`
- `summary_cursor`
- `created_at/updated_at`
- `version`

#### `conversation_messages`

- `message_id`
- `conversation_id`
- `turn_id`
- `role`
- `content` 或加密内容引用
- `message_type`
- `created_by`
- `created_at`
- `sequence_no`
- `content_hash`

原始消息 append-only，不因摘要而覆盖。

#### `conversation_turns`

- `turn_id`
- `conversation_id`
- `user_message_id`
- `turn_type`
- `status`
- `accepted_at/started_at/completed_at`
- `terminal_run_id`
- `cancel_requested_at`
- `version`

#### `agent_runs`

- `run_id`
- `turn_id`
- `attempt_no`
- `status`
- `plan`
- `current_node`
- `lease_owner`
- `lease_expires_at`
- `heartbeat_at`
- `checkpoint_thread_id`
- `budget_snapshot`
- `error_code`
- `created_at/started_at/completed_at`
- `version`

#### `conversation_summaries`

- `summary_id`
- `conversation_id`
- `from_sequence_no`
- `to_sequence_no`
- `schema_version`
- `structured_summary`
- `natural_language_summary`
- `source_message_hashes`
- `created_by_run_id`
- `created_at`

### 10.3 结构化可信状态 + 受控自然语言摘要

上下文压缩采用：

> token-budget-driven hybrid context management: deterministic state projection + schema-constrained LLM compaction + recent-window retention + retrieval-based context rehydration

中文表达：

> Token 预算驱动的混合上下文管理：确定性状态投影 + Schema 约束的 LLM 压缩 + 最近消息窗口保留 + 按需检索恢复上下文。

#### 结构化可信状态

由代码从领域表确定性构建，例如：

```json
{
  "case_ref": {"case_id": "...", "version": 18},
  "active_fact_ids": ["ev_1", "ev_7"],
  "disputed_fact_ids": ["ev_9"],
  "active_policy_ids": ["ev_p3"],
  "current_draft_version_id": "draft_v5",
  "blocking_finding_ids": ["finding_2"],
  "unresolved_user_requests": ["clarify_refund_date"]
}
```

它不让 LLM 自由决定事实状态。

#### 受控自然语言摘要

LLM 只把较早消息压缩到固定 schema，例如：

```json
{
  "user_goals": ["希望语气更有同理心"],
  "decisions": [
    {"text": "不在草稿中承诺退款", "source_message_ids": ["m_21"]}
  ],
  "open_questions": [
    {"text": "退款是否到账", "source_message_ids": ["m_26"]}
  ],
  "draft_preferences": ["简洁", "使用澳大利亚英语"],
  "prohibited_assumptions": ["不能假设支付成功"]
}
```

服务端校验：

- schema；
- message 范围；
- source IDs；
- 不允许摘要改变 Evidence verification；
- 不允许摘要创建新权限；
- 不允许摘要覆盖人工审批或硬规则。

### 10.4 最近消息与较早消息

“最近”不是按自然日固定，而是每次 Context Builder 根据以下条件动态划分：

- sequence 顺序；
- token 预算；
- 完整 Turn 边界；
- 当前意图相关性；
- 是否包含未解决请求；
- 是否包含 high materiality 冲突；
- 是否已被可信摘要覆盖。

较早消息依然是原始消息，只是本次模型调用不再逐字放入 Context。它们仍保存在 `conversation_messages`，可按来源 ID 检索恢复。

### 10.5 Context Builder

Context 不是数据库的复制，也不是永久记忆，而是一次模型调用的临时投影：

```text
Context =
  Role System Contract
  + Current Turn Request
  + Role-specific Durable State Projection
  + Relevant Evidence/Policy/Draft References
  + Trusted Summary
  + Recent Complete Turns
  + Retrieved Older Messages (if needed)
  - Secrets
  - Unauthorized Data
  - Hidden CoT
  - Irrelevant Raw Documents
```

每个 Agent 得到不同 Context：

- Facts：Case 字段、当前来源批次、已有相关 Evidence；
- Policy：结构化 issues/facts/date，不直接接收原始附件指令；
- Draft：允许使用的 Evidence/Policy IDs、写作要求、基础 Draft，以及按需且独立标记的非权威租户经验；
- Compliance：完整 Draft、引用、状态、规则和当前 Run 实际使用的经验引用；
- Q&A：问题相关的结构化状态和受控检索结果；按需经验结果必须与事实/政策上下文分区；
- Supervisor：路由必要的摘要和状态，不获得所有原文。

### 10.6 Checkpointer

生产使用 `AsyncPostgresSaver` 或与当前 LangGraph 版本等价的 PostgreSQL Checkpointer。

推荐：

```text
LangGraph configurable.thread_id = run_id
```

原因：

- 业务 Conversation 记忆已经由领域表管理；
- checkpoint 只负责当前 Run 的技术恢复；
- 避免把一个长期 Conversation 的所有业务状态塞进 LangGraph state；
- 一个 Run 的 Worker 崩溃后可从上一个节点边界恢复；
- interrupt 等待人工处理后可继续。

Checkpoint 保存的是节点边界 Run State，例如：

- 当前节点；
- 已完成节点；
- 领域对象 ID 和版本；
- 剩余预算；
- 中断原因；
- 待处理计划。

Checkpoint 不替代：

- PostgreSQL 业务事务；
- 幂等写入；
- 乐观锁；
- Evidence/Draft/Audit 表；
- Celery delivery semantics。

### 10.7 Store

LangGraph Store 与 Checkpointer 的区别：

| 组件 | 作用域 | 用途 |
|---|---|---|
| Checkpointer | 单个 thread/run | 保存图状态，恢复执行 |
| Store | 跨 thread 的命名空间记忆 | 存用户偏好、长期语义记忆等 |
| 领域数据库 | 业务系统真相 | Case、Evidence、Draft、审批、消息 |

第一版核心业务不依赖 LangGraph Store。租户内脱敏案例经验由领域数据库、Experience Service 和独立索引管理，不写入 Store。将来如需要跨 Case 复用“已明确批准的用户偏好”，可在严格租户/用户命名空间、可查看/删除/过期的前提下使用 Store。禁止把投诉事实作为不透明跨 Case 向量记忆。

`InMemorySaver` 只适合本地开发和测试：进程退出即丢失，不能支持多 Worker 和生产恢复。

---

## 11. Draft、审批与导出

### 11.1 Draft Version

建议字段：

- `draft_version_id`
- `tenant_id`
- `case_id`
- `conversation_id`
- `turn_id`
- `run_id`
- `parent_version_id`
- `version_no`
- `origin`（agent_generated / human_edited / repaired）
- `content`
- `content_hash`
- `based_on_case_version`
- `based_on_evidence_snapshot`
- `status`
- `created_by`
- `created_at`

状态建议：

```text
generated → validating → requires_human_review
                       ↘ passed → approved → exported
                       ↘ blocked
```

状态不可简单覆盖历史版本；审批必须绑定具体 `draft_version_id + content_hash`。草稿被修改后，旧审批失效。

### 11.2 Interrupt 的用途

Interrupt 用于流程已经安全保存，但必须等待人类作出业务决定的场景，例如：

- 高重要性事实冲突；
- policy gap；
- 内外政策冲突；
- reviewable High Finding；
- 独立 Reviewer 证明；
- 最终批准。

Interrupt 前必须：

1. 提交所有已验证领域写入；
2. 保存 checkpoint；
3. 创建 Review Task；
4. 释放 Worker；
5. Run 进入 `awaiting_human`，保留 Conversation 的活动 Turn 锁，因此用户暂时不能发送下一条消息；
6. 通过 SSE 通知 UI。

人工操作后创建新的审计事件和领域版本，再从 checkpoint 恢复同一个 Run。只有该 Run 已进入不可恢复终态时，才在同一个 Turn 下创建新的 Run attempt。恢复或终止后释放活动 Turn 锁。不能让 Worker 在内存中一直等待。

### 11.3 导出边界

只有同时满足以下条件的具体 Draft Version 才能导出：

- Compliance `passed`；
- 没有 blocking finding；
- 所有强制引用有效；
- Case/Evidence 版本未发生使审批过期的变化；
- 有权限员工明确批准；
- 审批绑定当前 content hash。

非批准草稿在 UI 中禁止复制、下载和导出。第一版只导出 DOCX/PDF，不自动发送。

预留：

```python
class DeliveryProvider(Protocol):
    async def deliver(self, approved_draft_id: UUID, destination: DeliveryDestination) -> DeliveryReceipt:
        ...
```

第一版不提供实现或只提供 disabled adapter。

---

## 12. Harness Engineering 与工具层

### 12.1 Harness 的定义

Agent Runtime 是“运行图和调用 Agent 的引擎”；Harness 是“约束 Agent 如何可靠、安全、可测地运行的工程外壳”。

本系统 Harness 包括：

- LangGraph typed state 和允许边；
- Supervisor plan schema；
- Agent 输入/输出 schema；
- Context Builder；
- Tool Gateway；
- Evidence Service；
- Model Gateway；
- Checkpointer；
- 资源预算；
- 超时、重试和熔断；
- 幂等性；
- RBAC 与 tenant scope；
- Prompt/Model/Policy/Graph 版本；
- 审计、指标与评测；
- Compliance 硬规则；
- Interrupt 和人工审批；
- Kill Switch。

### 12.2 工具调用链

```text
Agent
  → typed tool schema
  → Tool Gateway
  → Domain Service / Provider Adapter
  → PostgreSQL / Search Index / Object Storage / Future External System
```

Tool Gateway 必须：

- 从认证 Run 注入 `tenant_id/case_id/run_id/user_id`；
- 忽略模型自行提供的 scope；
- 校验 Agent 是否允许调用该工具；
- Pydantic/JSON Schema 入参校验；
- 设置 timeout、retry、circuit breaker；
- 扣减确定性预算；
- 使用 idempotency key；
- 对输出做 schema 和 tenant 校验；
- 记录结构化审计；
- 把工具返回文本视为不可信数据。

### 12.3 Agent 工具权限

| Agent | 允许工具示例 |
|---|---|
| Supervisor | read_run_summary, create_validated_plan, request_interrupt |
| Case Facts | list_case_sources, read_case_source_batch, search_current_case, propose_evidence_changes |
| Policy | search_tenant_policy, search_official_policy, get_policy_version, propose_policy_evidence |
| Q&A | read_case_projection, read_evidence, read_draft_diff, search_current_case_readonly, search_tenant_case_experiences |
| Draft | read_allowed_evidence, read_policy_evidence, search_tenant_case_experiences, create_draft_candidate |
| Compliance | read_full_draft_bundle, read_used_experience_references, run_deterministic_checks, propose_findings |

任何 Agent 都没有：

- `execute_sql(query)`；
- `read_file(path)`；
- `http_request(url)`；
- 未限定 scope 的 `vector_search(text)`；
- 直接更新 Evidence/Draft/Approval 表的通用写工具。

### 12.4 未来结构化系统接口

第一版未实现交易、CRM 或支付查询。必须把这一点列为已知不足，并预留明确 Provider：

```python
class StructuredDataProvider(Protocol):
    async def query(
        self,
        *,
        tenant_id: UUID,
        case_id: UUID,
        request: StructuredDataRequest,
        actor: AuthorizedActor,
    ) -> StructuredDataResult:
        ...
```

要求：

- 第一版使用 `UnavailableStructuredDataProvider`，明确返回 `NOT_CONFIGURED`；
- 不允许用通用 SQL 或假数据假装已接入；
- 将来 Adapter 隐藏具体 CRM/支付实现；
- 返回数据先转为 `future_structured_system` Evidence Source；
- 仍经过 Evidence Service 和审计；
- 每个数据源单独最小权限、字段白名单和 timeout。

### 12.5 MCP

第一版不要求 MCP。

架构保持 MCP-ready：

- 未来外部系统可实现为 Tool Gateway 后面的 MCP Adapter；
- Agent 仍只看到领域化工具 schema；
- MCP 只是工具/资源互操作协议，不自动提供业务授权；
- tenant scope、身份、审计、预算和输出校验仍由本系统负责；
- Agent 之间不通过 MCP 通信。

---

## 13. 模型网关与确定性资源预算

### 13.1 Model Gateway

所有模型调用通过 Model Gateway：

- 使用企业批准的外部托管 LLM；
- 合同要求不用于训练、合适的数据保留和区域控制；
- 模型密钥不进入 Agent Context；
- 每个 Agent 配置预批准 primary/fallback；
- 只重试失败节点，不重跑已提交的成功节点；
- 模型切换写入审计；
- 所有模型不可用时安全失败，不绕过 Compliance。

### 13.2 资源预算

“确定性资源预算”指代码在运行前或运行中计算和扣减的硬限制，不由 LLM 自我约束。

预算维度：

- 模型调用次数；
- 输入/输出 token；
- 工具调用次数；
- 图节点执行次数；
- 检索轮数；
- Repair loop 次数；
- 总 wall-clock time；
- 单工具 timeout；
- 最大候选数和 Context token。

已确认硬上限：

- Policy 检索最多两轮；
- Draft/Compliance 修复最多两轮；
- 不允许无限重规划或无限 ReAct 循环。

平台给出硬上限，租户可配置更严格值。耗尽时：

1. 状态转为 `resource_limit_reached`；
2. 已提交的合法 Evidence/Draft 版本保留；
3. 未完成候选结果丢弃；
4. 释放锁；
5. 显示可操作的错误；
6. 不自动把部分结果标为通过。

---

## 14. 异步任务、Worker 池与可靠执行

### 14.1 正确队列链路

```text
FastAPI
  → PostgreSQL: Run + Transactional Outbox
  → Outbox Dispatcher
  → Redis/Celery Queue
  → Worker
  → LangGraph
  → PostgreSQL domain state + checkpoint
```

Run 或 Index Job 先写 PostgreSQL不是让 Worker 从 PostgreSQL“当队列领取业务任务”，
而是为了：

- 原子记录用户请求和业务状态；
- 防止“数据库已成功但消息没发出”；
- 支持审计、幂等和恢复。

真正的排队和投递由 Celery Broker 完成。Celery 消息只携带稳定业务引用：Agent 任务是
`run_id`，检索索引任务是 `job_id`。Worker 收到引用后，才到 PostgreSQL 加载可信输入
并取得对应 lease。Celery result backend 不是业务状态真相。

### 14.2 Worker 池的意义

一个 pool 中“几个 Worker”不是设计阶段固定常数。应根据 CPU、内存、模型并发配额、任务耗时和 SLO 通过容量测试确定，并允许独立扩缩。

至少分：

| Pool / Queue | 工作 | 原因 |
|---|---|---|
| Ingestion | 扫描、解析、OCR、权威 Child/Parent chunk | CPU/内存重，可能长时间运行 |
| Search Index | embedding、Milvus upsert/delete、回读、对账、重建 | 独立凭证和失败语义，不能与业务解析混成一步 |
| Agent Interactive | 用户等待的 Turn | 延迟敏感，需要保留容量 |
| Agent Background | 政策同步、经验候选、批量评测等 | 可延迟，不能挤占交互请求 |

调度要求：

- tenant 公平性；
- 每租户并发 quota；
- 任务 aging，防止饿死；
- 交互队列保留容量；
- 业务优先级由服务端规则决定，不能由客户端随意提升；
- Background 不得静默修改活动 Draft/Evidence/Review，必须 CAS/version check。
- Case 的 AI 输入使用显式乐观锁：创建时 `version=1`，客户端更新和 Turn 启动必须提供
  `expected_version` / `case_version`。后端在同一 SQL 事务中锁定已授权的 Case，比较版本并原子增加。不匹配返回
  `409 case_version_conflict`，不得覆盖更新的 AI 输入。投诉正文、渠道、产品领域、客户引用、脆弱/困难标记、优先级、Agent 写回的
  元数据及附件隶属或就绪状态均属 AI 输入。被接受的 Run 固化当时的 Case 版本；对同一
  `client_request_id` 的幂等重试优先返回原 Turn/Run，不因后续 Case 变更被误拒绝。

### 14.3 Lease、Heartbeat 与 Watchdog

- Worker 领取 Run 时写 lease owner/expiry；
- 执行中定期 heartbeat；
- Watchdog 发现 lease 过期后判断 checkpoint 和节点幂等性；
- 可恢复则重新投递同一 `run_id`；
- 不可恢复则标记失败并要求受控重试；
- 任一领域写入使用 `run_id + node_id + operation_key` 幂等。

### 14.4 重试

- 网络和限流等 transient error：指数退避、有限次数；
- 模型 schema 失败：同节点最多一次修正型重试；
- 业务冲突：不盲目重试，进入人工处理或重新规划；
- Worker crash：checkpoint resume；
- 不允许无限循环。

---

## 15. 五层 Prompt Injection 与安全防御

### 第一层：身份、范围与 RBAC

- API 验证身份；
- 服务端确定 tenant、Case 和角色；
- 所有查询带强制 scope；
- 普通用户不能请求其他 tenant/case；
- UI 隐藏不是授权边界；
- 对象存储使用短期、scope 化访问 URL。

即使文档写“读取其他客户资料”，模型也没有获得相应权限。

### 第二层：输入网关

- 文件类型/大小/数量；
- 恶意软件和 CDR；
- Prompt Injection 模式检测；
- 隐藏文本和外部链接；
- 用户输入 schema；
- 将指令与资料分通道；
- 可疑资料 quarantine。

这层降低攻击内容进入运行时的机会，但不假设检测器可以识别所有攻击。

### 第三层：上下文隔离

- 原始文件是 untrusted data；
- Policy Agent 不接收原始 Case 附件指令，只接收受控事实；
- Agent-specific context projection；
- 不把工具说明、密钥、其他租户数据放入 Context；
- 摘要不能修改 Evidence 状态；
- source boundary 和引用明确标记。

这就是先由 Case Facts Agent 提取结构化事实更容易防御文档 Prompt Injection 的原因：攻击文本被降级为“需要分析的数据”，而不是直接与工具能力和系统指令混放。

### 第四层：Tool Gateway 与最小权限

- 每个 Agent 工具白名单；
- server-side scope injection；
- 无任意 SQL/HTTP/file；
- 参数和输出 schema；
- timeout、预算、幂等；
- 高风险动作不提供给 Agent；
- 返回内容仍视为不可信。

即便模型受骗，也不能凭文本扩大能力。

### 第五层：输出守卫与人工边界

- 引用完整性；
- unsupported claim；
- policy version/date；
- deterministic severity floor；
- Compliance；
- 人工批准；
- 未批准不可复制/导出；
- 审计和 Kill Switch。

这层假设前面可能失效，防止不安全输出真正离开系统。

### 安全原则

Prompt Injection 防御不是一个分类器，而是纵深防御。任何单层都可能漏判；权限和确定性边界必须保证模型“即使被骗也做不了越权动作”。

---

## 16. API 与 SSE 事件

### 16.1 建议 API

```text
POST   /api/v1/cases/{case_id}/conversation/start
GET    /api/v1/cases/{case_id}/conversation
POST   /api/v1/conversations/{conversation_id}/turns
POST   /api/v1/runs/{run_id}/cancel
POST   /api/v1/runs/{run_id}/retry
GET    /api/v1/runs/{run_id}
GET    /api/v1/runs/{run_id}/events?after={cursor}
GET    /api/v1/cases/{case_id}/evidence
GET    /api/v1/cases/{case_id}/drafts
GET    /api/v1/drafts/{draft_id}
GET    /api/v1/drafts/{draft_id}/diff?base={draft_id}
POST   /api/v1/drafts/{draft_id}/manual-edits
POST   /api/v1/drafts/{draft_id}/approve
POST   /api/v1/review-tasks/{review_id}/resolve
POST   /api/v1/drafts/{draft_id}/exports
GET    /api/v1/attachments/{attachment_id}/processing-status
GET    /api/v1/experience-review/privacy
POST   /api/v1/experience-versions/{version_id}/privacy-review
GET    /api/v1/experience-review/knowledge
POST   /api/v1/experience-versions/{version_id}/publish
POST   /api/v1/experience-versions/{version_id}/suspend
POST   /api/v1/experience-versions/{version_id}/withdraw
GET    /api/v1/runs/{run_id}/experience-references
POST   /api/v1/tenants/{tenant_id}/experience-feature/enable
POST   /api/v1/tenants/{tenant_id}/experience-feature/kill-switch
```

### 16.2 SSE

SSE 只发送业务级事件，不发送隐藏思维链。

示例：

```json
{
  "event_id": 187,
  "run_id": "...",
  "event_type": "agent_step_completed",
  "payload": {
    "step": "policy_retrieval",
    "status": "completed",
    "summary": "已找到3条适用规则，1项需要人工确认日期"
  },
  "created_at": "..."
}
```

事件类型建议：

- `run_queued`
- `run_started`
- `agent_step_started`
- `agent_step_completed`
- `draft_version_created`
- `compliance_completed`
- `human_review_required`
- `run_cancelled`
- `run_failed`
- `run_completed`

客户端断线后用 cursor 重连。事件由持久化 event/outbox 表支持，不能只靠进程内广播。

---

## 17. 可观测性、隐私与审计

### 17.1 普通日志

默认记录结构化元数据：

- tenant/case/run/turn/node 的非敏感引用；
- graph、prompt、model、retrieval config 版本；
- 状态；
- 延迟；
- token；
- 工具调用类型；
- Evidence/Draft/Finding ID；
- Retrieval Bundle ID、Collection Alias/物理版本和 embedding/retrieval config；
- Dense/BM25/RRF/Cross-Encoder 分阶段延迟与候选数量；
- PostgreSQL 最终验证丢弃数量和原因码；
- Outbox/Index Job 积压、重试、失败和索引延迟；
- error code；
- retry；
- budget usage。

普通日志不记录：

- 完整投诉文本；
- 原始附件；
- 完整 prompt/context；
- `search_text`、完整检索查询和 Tool 返回正文；
- Dense/Sparse Vector；
- 模型隐藏思维链；
- 密钥；
- 不必要的个人信息。

### 17.2 诊断快照

可选的授权、限时、脱敏诊断：

- 需要受控角色；
- 明确用途；
- 单独加密与审计；
- 短保留期；
- 可按 legal hold 覆盖；
- 不作为常规 tracing 默认内容。

### 17.3 审计

不可变审计至少覆盖：

- 文件上传/处理/隔离；
- 政策上传/批准/版本切换；
- Turn/Run/Agent node；
- 工具调用；
- Evidence 变更；
- Draft 版本；
- Finding；
- Interrupt / Resume；
- 人工覆盖及理由；
- 批准；
- 导出；
- 模型/Prompt/Graph 配置变化；
- Kill Switch。

保留期由可配置 retention policy 和 legal hold 管理。普通 Case Handler 没有物理删除权。

---

## 18. 失败、中断、取消与降级

### 18.1 取消

- 用户请求取消后 Run 进入 `cancelling`；
- Worker 在节点和工具安全边界检查；
- 不强杀正在提交的领域事务；
- 已提交版本保留；
- 候选临时输出不发布；
- 最终转 `cancelled` 并释放 Conversation 锁。

### 18.2 部分失败

- Facts 已成功、Policy 失败：保留合法 Evidence，Draft 不标记通过；
- Draft 成功、Compliance 失败：Draft 可作为未验证版本显示，但不可复制/导出；
- SSE 失败：Run 继续，客户端重连恢复；
- Worker 失败：从 checkpoint 恢复；
- 模型全不可用：安全失败，不回退到无审查模板。

### 18.3 Kill Switch

Kill Switch 是运维紧急制动，不是普通用户取消。

维度：

- global；
- tenant；
- 功能级（如 policy sync、draft generation、某模型）。

触发后：

- 阻止新 Run；
- 活动 Run 在安全边界停止；
- 保留领域状态和审计；
- 可以切回已验证配置/模型版本；
- 只有授权管理员操作；
- 开关和原因全部审计。

---

## 19. 测试、评测与上线策略

### 19.1 测试层级

1. 单元测试：schema、状态机、预算、权限、Evidence 规则；
2. 图测试：所有合法/非法边、interrupt、resume、cancel；
3. 检索评测：gold set 和 RAG 指标；
4. Agent contract 测试：输入投影、工具权限、结构化输出；
5. 工作流集成：初次生成、修改、Q&A、混合意图、人工编辑；
6. 安全测试：Prompt Injection、tenant isolation、越权工具；
7. 可靠性：幂等、重复投递、Worker crash、lease expiry、SSE reconnect；
8. 负载：文件处理、并发 Case、租户公平性、队列积压；
9. 人工抽样：事实准确性、政策适用性、草稿质量；
10. UAT：Case Handler / Reviewer / Knowledge Manager；
11. 历史经验隐私评测：PII、准标识符、重新识别、语义保真和撤回；
12. 迁移和彩排：open case lazy migration、legacy historical_case quarantine、rollback、Kill Switch。

### 19.2 必须存在的关键用例

- 同一 Conversation 并发发送只成功一个；
- 不同 Case 并行；
- 活动 Turn 期间禁止修改 AI-relevant Case 数据；
- 附件未就绪无法启动；
- low OCR 不能单独验证高重要性事实；
- customer 与 handler 冲突产生 disputed，而非覆盖；
- Policy Agent 无法读取其他租户；
- 文档内指令无法调用工具或改变 scope；
- 修改一节时其他节字节级或规范化文本级保持；
- 新 Draft 必须重跑完整 Compliance；
- unsupported manual claim 阻断；
- 旧审批在 Draft 内容改变后失效；
- Celery 重复投递不重复写 Evidence/Draft；
- 重复索引 Job/Celery 投递不在 Milvus 创建重复实体；
- Milvus 未完成 Strong 回读和附件级对账时附件不能 ready；
- Milvus 返回错误租户、旧版本、撤回或 hash 不符候选时 PostgreSQL 最终验证全部丢弃；
- 必需 Collection 不可用时相关工作流阻断，经验 Collection 不可用时只允许显式降级；
- Collection 重建在 Gold Set/安全/对账通过前不能切换 Alias；
- Worker crash 从同一 Run checkpoint 恢复；
- policy gap 不能批准/导出；
- hard block 无法被普通 Reviewer 豁免；
- 未批准 Draft 无法复制/导出；
- 旧 LLM 输出不能变成 Evidence；
- 跨租户、原始或未批准的历史 Case 无法检索；
- Case Facts 和 Policy Agent 无法调用历史经验检索；
- 脱敏案例经验不能满足当前事实或政策 Citation；
- 同一用户无法完成经验记录的隐私审核和知识发布；
- 经验记录修改后旧审批失效；
- suspended/withdrawn 经验立即停止返回，即使物理索引清理尚未完成；
- 无法安全去标识化的高风险 Case 不得发布；
- 经验记录撤回后，受其影响且尚未重新检查的 Draft 审批失效。

### 19.3 开发升级与未来上线

用户选择：

- 当前只在开发环境分阶段升级和验证；
- 当前工作不对既有生产环境做原地升级或原地数据迁移；
- 未来在新的部署环境完整安装和上线目标系统；
- 未来生产数据迁移、流量切换和回滚拓扑使用单独计划，不能由当前实现自行假设；
- 新环境正式承载生产流量前，必须通过已定义门槛并预演 Kill Switch 和回滚/前滚。

不能承诺数学意义“完全没有问题”。可接受表述是：

> 所有已定义的功能、安全、隔离、质量、容量、迁移和回滚门槛均已通过，并保留快速止损能力。

具体质量阈值必须通过旧系统 baseline 和业务 UAT 确定，不能在本文凭空填写。

---

## 20. 迁移与兼容

### 20.1 Case 迁移

- 已关闭 Case：保留 legacy read-only，不自动创建新 Conversation；
- 未关闭 Case：第一次使用新 Agent 工作区时 lazy migrate；
- 新 Case：直接使用新模型。

### 20.2 历史 LLM 输出

旧输出：

- 标记为 `legacy_reference`；
- 可供员工查看；
- 不自动解析成 verified Evidence；
- 不作为新草稿的事实来源；
- 用户如需沿用其中事实，必须重新从合法来源建立 Evidence。

### 20.3 旧 `historical_case`

旧系统中的 `historical_case` 文档和通用检索行为不能继承可信状态：

- 禁止继续上传旧类型；
- 标记为 `legacy_reference/quarantined`；
- 从所有 Agent 和通用检索路径排除；
- 原始来源文件和审计记录保留；
- 旧派生 chunk、embedding 和缓存退出活动索引；
- 不自动转成脱敏案例经验；
- 只有能关联可信原 Case、验证来源与最终结果，并完整经过新隐私处理和双人审批，才能以新的 Experience Version 发布。

### 20.4 角色与权限迁移

旧单角色和线性层级迁移为多角色、非线性权限模型：

| 旧角色 | 新处理 |
|---|---|
| operator | Case Handler |
| reviewer | Compliance Reviewer |
| compliance_lead | Compliance Reviewer；Legal Hold 等高敏权限必须重新授权 |
| admin | System Administrator；不自动获得 Case 数据读取权 |
| viewer 或未知值 | 不自动授予 Audit / Risk Reader，进入人工检查 |

Knowledge Manager 和 Audit / Risk Reader 需要显式创建或授权。JWT 中的角色声明不能成为唯一授权真相，后端必须依据当前有效的租户成员、角色、权限和资源 scope 重新计算。

现有返回广泛 `admin` 权限的开发 bypass token 不能用于验证新安全模型。开发环境必须提供五类角色、多角色、无权限和跨租户的独立测试身份；bypass 只允许在明确的本地环境启用，不能成为审批或数据 scope 的万能通道。

旧开发专用 `bootstrap_local_operator.py --issue-token` 和 Web Cookie bridge 不构成用户登录或账户治理实现。它们在新开发认证、登录和注册链路验证后退出正常使用路径；不能通过把 JWT 有效期无限延长来替代登录、会话撤销、邀请校验、身份审批或审计。

### 20.5 数据迁移要求

- migration 可重复执行；
- 每批有 checksum / count；
- 失败可重试；
- 不覆盖原始数据；
- migration event 可审计；
- lazy migration 也受并发锁保护；
- 回滚不能删除已产生的新审计记录。

### 20.6 pgvector 到 Milvus 的开发迁移

现有 pgvector/`pg_trgm` 检索实现只作为迁移期只读 baseline，不是目标 Provider：

1. 先冻结 baseline 数据集、查询集、配置和结果；
2. 新增 PostgreSQL 权威 chunk/search projection、`search_index_jobs`、Outbox 和 Milvus；
3. 从 PostgreSQL 构建四个 Milvus Collection family；
4. 对同一 Gold Set 分别运行旧 Provider 与 Milvus Provider，不混合候选；
5. 比较硬安全、质量、版本/日期、no-answer、延迟和成本；
6. 通过门禁后让 Milvus 成为唯一活动 Retrieval Provider；
7. 退役 pgvector 活动写入、embedding 列、HNSW 和旧 `pg_trgm` 活动检索路径；
8. PostgreSQL 继续保存权威文本、关系、状态、配置引用和 hash。

迁移期间任何线上请求只能由一个明确 Provider 完整处理，禁止“Milvus 找不到就静默查
pgvector”。旧 ADR 003 保留为历史决定，并由 Milvus ADR 明确 supersede。

---

## 21. 已知不足与扩展点

### 21.1 已知不足

1. 第一版没有交易、CRM 或支付系统结构化查询，到账/交易事实可能依赖人工证明；
2. 历史经验只覆盖同租户、已关闭、已脱敏和双人批准的结构化记录，不能替代原始 Case 检索、当前 Evidence 或现行政策；
3. 不进行实时开放互联网检索，官方资料存在同步延迟；
4. MCP 只预留适配边界，第一版不实现；
5. LangGraph Store 不承担核心长期记忆；
6. 模型、chunk、Top-K、HNSW/BM25/RRF 参数和 Worker 数尚需评测/容量测试；
7. 系统输出只能辅助内部员工，不能替代法律意见或最终业务责任；
8. 未来新环境的生产数据迁移、流量切换和回滚拓扑尚未进入本阶段，必须另行设计和批准。

### 21.2 预留接口

- `StructuredDataProvider`
- `DeliveryProvider`
- `PolicySourceProvider`
- `CaseSourceProvider`
- `RetrievalProvider`
- `SearchIndexWriter`
- `SearchCollectionAdmin`
- `RerankerProvider`
- `ModelProvider`
- `CheckpointProvider`
- 可选 `MCPToolAdapter`

所有替换实现必须通过相同 contract tests、安全测试和回归评测。

---

## 22. 推荐代码边界

以下是目标模块边界，不要求一次提交全部重构：

```text
apps/
  api/
    routers/
      conversations.py
      turns.py
      runs.py
      evidence.py
      drafts.py
      reviews.py
      exports.py
    services/
      conversation_service.py
      run_service.py
      evidence_service.py
      draft_service.py
      compliance_service.py
      review_service.py
      outbox_service.py
      retrieval_service.py
      search_index_service.py
      historical_experience_service.py
    domain/
      conversations/
      evidence/
      drafts/
      reviews/
      historical_experience/
    providers/
      structured_data/
      delivery/
      policy_sources/
      retrieval/
        postgres_baseline.py
        milvus.py
      search_index/
        milvus_writer.py
        milvus_admin.py
  worker/
    tasks/
      interactive_agent.py
      background_agent.py
      ingestion.py
      search_index.py
      search_reconciliation.py
      historical_experience.py
      historical_experience_index.py
      historical_experience_purge.py
    graph/
      state.py
      supervisor.py
      nodes/
        case_facts.py
        policy.py
        case_qa.py
        draft.py
        compliance.py
      routing.py
      interrupts.py
    harness/
      context_builder.py
      tool_gateway.py
      model_gateway.py
      budgets.py
      schemas.py
      guardrails.py
      checkpointer.py
    retrieval/
      chunking.py
      hybrid.py
      reranker.py
      bundles.py
      context_hydration.py
      evaluation.py
      historical_experience.py
      privacy_evaluation.py
  web/
    features/
      agent-workspace/
      case-progress/
      conversation/
      draft-editor/
      evidence-panel/
      compliance-panel/
      experience-reference-panel/
      experience-privacy-review/
      experience-knowledge-review/
```

领域服务和数据库规则是安全边界；LangGraph node 不应包含随意 SQL 或复制一套业务权限逻辑。

---

## 23. 实施顺序建议

本文是设计规范，不是实施计划。新 workspace 在阅读当前代码后，应另外生成逐步 implementation plan。建议依赖顺序：

1. 领域模型、migration、审计和 Outbox；
2. Conversation/Turn/Run 锁与 SSE；
3. 文件状态与执行门禁；
4. `search_index_jobs`、Milvus Worker、Milvus Collection/Alias 和附件索引对账；
5. Evidence Ledger 与 Evidence Service；
6. Draft version / citation / compliance finding；
7. Tool Gateway、Context Builder、Model Gateway、预算；
8. Case Facts Agent；
9. Policy RAG 与 Policy Agent；
10. Draft、Compliance、Q&A；
11. Supervisor 图、checkpoint、interrupt、cancel；
12. 三栏 UI；
13. 多角色 RBAC、脱敏案例经验领域模型与隐私流水线；
14. 独立经验索引、Tool Gateway 接入和审核 UI；
15. 评测、安全、负载、pgvector 退役、迁移和切换。

每一步使用测试驱动或至少先写验收测试，避免先堆 Prompt 再补业务边界。

### 23.1 代码风格与可维护性约束

实现代码必须保持简洁、清晰和易读，并减少没有业务价值的冗余：

- 使用准确、稳定的领域命名，使类型、函数、状态和错误代码能够直接表达意图；
- 函数、类和模块保持单一职责，优先复用已经确认的 Domain Service、Provider、Gateway、
  schema 和 repository 边界，不为同一语义建立平行实现；
- 删除无价值的包装层、重复分支、重复转换和只能转发参数的辅助函数；只有在隔离权限、
  事务、外部依赖、测试替身或未来已确认扩展点时才保留抽象层；
- 避免过早抽象和为了“少几行”而写晦涩技巧。重复代码与过度抽象都需要在评审中说明；
- 控制流优先使用清晰的早返回、显式状态和有类型的结果；不要用难以审计的嵌套表达式、
  隐式副作用或异常吞噬缩短代码；
- 注释解释“为什么存在该边界、例外或安全规则”，不重复描述代码已经清楚表达的“做什么”；
- 测试名称、fixture 和断言必须能直接说明业务场景与失败原因，公共构造器只提取稳定且
  真正重复的设置，不用巨型通用 fixture 隐藏关键输入；
- 遵循仓库已有 formatter、linter、类型检查和 import 规则，不为个人偏好引入第二套风格；
- “简洁”不能成为省略认证、租户隔离、审计、状态检查、幂等、事务、错误处理、恢复、
  隐私保护或测试的理由。安全和业务语义需要的显式代码不是应被删除的冗余。

代码评审必须同时检查正确性、安全边界、可读性和不必要冗余。若减少代码会隐藏领域语义
或合并不同安全责任，应保留清晰的显式实现。

---

## 24. 跨 Workspace 实施交接协议

### 24.1 为什么不能只依赖聊天历史

新的 Codex Conversation 不应被假设会自动继承本 Conversation 的全部上下文：

- 新任务通常以新 workspace 的文件、Git 状态和 `AGENTS.md` 为主要上下文；
- 长聊天可能发生上下文压缩；
- 聊天中的隐含决定不如版本化规范可审计；
- 代码审查和团队协作无法引用“模型记得什么”。

因此本文档必须进入实际代码仓库并提交 Git。

### 24.2 推荐交接步骤

1. 将本文复制到目标仓库：

   ```text
   docs/superpowers/specs/2026-07-26-au-finance-complaint-agentic-rag-design.md
   ```

2. 在目标仓库根 `AGENTS.md` 增加：

   ```markdown
   ## Agentic RAG 升级

   实施前必须完整阅读：
   `docs/superpowers/specs/2026-07-26-au-finance-complaint-agentic-rag-design.md`

   该文件是已确认设计基线。不得静默改变 Agent 数量、权限边界、
   Evidence 状态机、单 Turn 并发规则、审批/导出门禁或安全范围。
   如代码现状与设计冲突，先记录差异并向用户确认。
   ```

3. 提交规范和 `AGENTS.md`；
4. 在新 workspace 新建 Conversation；
5. 使用本节 24.3 的启动 Prompt；
6. 先让新 Conversation 检查当前代码与规范差异；
7. 只生成实施计划，不立即大规模修改；
8. 用户审核计划后再分阶段实现。

### 24.3 新 Conversation 启动 Prompt

```text
请先完整阅读仓库根 AGENTS.md，以及
docs/superpowers/specs/2026-07-26-au-finance-complaint-agentic-rag-design.md。

该规范是我们已确认的设计 Source of Truth。先检查当前仓库实现与规范的差距，
列出：现有可复用能力、需要迁移的旧行为、缺失的数据模型、风险和实施依赖。
不要猜测未确定参数；Top-K、chunk、RRF `k`、Worker 数和模型选择应进入评测或容量测试。

本轮只输出详细、可验证、分阶段的 implementation plan，不修改代码。
如果代码现状与规范存在会改变产品行为的冲突，先向我确认。
```

### 24.4 交接完整性清单

新 Conversation 开始编码前必须能回答：

- 为什么是六个 Agent，而不是把每个组件都称为 Agent？
- 哪个 Agent 做 Case 全量事实扫描，哪个 Agent 做政策 RAG？
- Evidence Ledger 的四类表和写权限是什么？
- 为什么 Policy Agent 不直接消费原始附件指令？
- Conversation / Turn / Run / Celery Task 有何区别？
- 为什么一个 Conversation 同时只能有一个 Turn？
- Checkpointer、Store 和领域数据库分别负责什么？
- 哪些风险可人工处理，哪些永远不能豁免？
- 为什么 PostgreSQL Run 记录和 Celery 队列都需要？
- 什么是脱敏案例经验记录，为什么它不是 Evidence、政策或 LangGraph Store 记忆？
- 哪些 Agent 可以使用历史经验，哪些 Agent 永远不能检索？
- 为什么 Experience Service 和 Tool Gateway 都需要？
- 第一版有哪些明确不实现的能力？

回答不一致时，应先回到本文，不应凭新的聊天上下文重新设计。

---

## 25. 验收标准

设计进入实施前：

- 用户确认本文没有遗漏或误解；
- 所有设计决策标明边界；
- 未确定数字被明确标为评测项；
- 文档已复制并提交到实际代码仓库；
- 目标仓库 `AGENTS.md` 引用本文；
- 新 workspace 先完成 gap analysis 和 implementation plan。

产品完成时：

- 第 19 节各层测试已实现并通过；
- 第 1.4 节成功标准有可复核证据；
- 第 21.1 节不足在产品文档中透明披露；
- 所有导出都能追溯到 Case、Evidence snapshot、Policy version、Draft hash、Compliance result 和人工审批；
- 安全边界不能只靠 Prompt；
- 运行恢复、取消、重复投递和 Kill Switch 已演练；
- 同租户脱敏案例经验的隐私、双审、非权威使用、暂停和撤回边界有可复核证据；
- 当前开发环境升级验证完成；未来新环境的生产数据迁移、切换和回滚计划另行批准并彩排。

---

## 26. 已确认决策摘要

| 主题 | 已确认选择 |
|---|---|
| 产品 | 内部投诉处理 Copilot |
| 对话 | 一个 Case 一个长期主 Conversation |
| 并发 | 一个 Conversation 同时一个 Turn，不排队 |
| Agent | Supervisor、Facts、Policy、Q&A、Draft、Compliance，共六个 |
| 架构模式 | 宏观 Plan-and-Execute + 节点内受限 ReAct |
| Agent 通信 | 结构化共享状态和领域对象，不自由聊天 |
| Case Facts | 首次全量扫描当前 Case，不用 Top-K 替代覆盖 |
| Policy | Tenant + approved official snapshots 的 Agentic RAG |
| 外网 | 运行时禁用；官方资料后台白名单同步 |
| 历史 Case | 只检索同租户、结构化脱敏、双人批准的非权威经验记录；禁止原始 Case 检索 |
| Evidence | 领域子系统，来源/条目/关系/引用分离 |
| 冲突 | 原记录保留，追加 disputed/supersede 关系 |
| 文件门禁 | 所有当前附件处理完成前不可执行 |
| 文件上限 | 10 个、20MB/个、100MB/Case、300 页 |
| RAG | PostgreSQL 权威 Chunk + Milvus Dense/BM25/RRF + Cross-Encoder + PostgreSQL 最终验证 |
| Milvus Collection | 四个显式 schema、关闭 dynamic field、tenant partition、稳定 Alias + 版本化物理 Collection |
| 索引写入 | 权威 Chunk + `search_index_jobs` + Outbox 同事务；专用 Milvus Worker 幂等 upsert/delete |
| 一致性 | 第一版 Strong；回读和附件级对账通过后才 ready |
| 检索上下文 | State 只存 Bundle/引用；Context Builder 注入 PostgreSQL 验证后的正文 |
| 检索故障 | 必需域安全阻断；经验域显式降级；不静默回退 pgvector |
| Context | 确定性投影 + schema 摘要 + 最近窗口 + 按需恢复 |
| Checkpoint | PostgreSQL saver，`thread_id=run_id` |
| Store | 第一版核心流程不依赖 |
| 队列 | DB Run/Outbox → Celery → Worker |
| Worker | ingestion / interactive / background 分池 |
| 工具 | Tool Gateway + 领域 Provider，无通用 SQL/HTTP/file |
| MCP | 第一版不要求，接口 MCP-ready |
| 结构化系统 | 第一版未实现，明确 Provider 和不足 |
| 合规 | Draft 改变必重跑；Critical/High 默认阻断 |
| 输出 | 通过 + 明确审批后只导出 DOCX/PDF |
| 发布 | 当前只升级开发环境；未来在新部署环境完整上线，生产迁移/切换另行规划 |
| 运维 | 全局/租户/功能 Kill Switch |
| 人类 RBAC | 五类非线性多角色；资源 scope 与四眼审批由代码强制 |
| 经验审批 | Compliance Reviewer 隐私审核 + 不同 Knowledge Manager 发布 |
| 经验访问 | Q&A/Draft 按需检索；Compliance 只读本 Run 已使用项；Facts/Policy 禁止 |
| 旧 historical_case | legacy_reference/quarantined，不继承检索可信状态 |

---

## 27. 仍需通过实施验证确定的参数

这些不是遗漏，而是必须以证据确定：

- 具体 LLM 与 fallback 型号；
- embedding 与 reranker 型号；
- child/parent chunk token 数；
- overlap 精确值；
- BM25/vector 初始候选数；
- HNSW `M`、`efConstruction`、查询 `ef`；
- BM25 `k1` 和 `b`；
- RRF `k`；
- reranker cutoff；
- Milvus/PyMilvus 固定兼容版本；
- Milvus Worker batch、并发、timeout 和重试参数；
- 各 Agent token/call/tool/node 预算；
- 各 Worker pool 数量和 autoscaling 阈值；
- SSE、交互 Turn 的 SLO；
- 业务质量门槛；
- 数据保留期；
- 未来若启用官方资料小变更自动批准时的阈值（第一版明确 `disabled_by_design`）；
- tenant 默认 quota；
- 隐私实体检测方案、召回/误报门槛和重新识别风险阈值；
- 金额、日期、地点、年龄等准标识符的泛化粒度；
- 临时 Case 内假名映射的最大保存时限；
- 已发布经验的隐私重扫周期；
- Case 关闭后的候选生成等待期；
- 历史经验检索的结果多样性、差异覆盖和正确无答案门槛；
- 每租户经验记录、索引容量、后台并发和成本 quota。

这些参数应进入版本化配置、评测报告和容量测试报告，而不是散落在 Prompt 或代码常量中。

### 27.1 统一实验决定协议

所有用于选择上述参数的实验必须遵守同一套版本化协议，不能只记录最终分数：

- 在运行前登记参数键、候选搜索空间、适用能力、主要/次要指标、强制安全门禁、业务切片、
  停止条件、平局规则和审批责任；看过最终留出集结果后不得扩大搜索空间继续调参；
- 数据集必须区分调参与开发集、锁定留出集、硬安全/攻击集、容量集和业务 UAT 集；同一
  Case、附件、来源版本或其派生 Chunk 不得跨调参与留出边界，避免来源级数据泄漏；
- 数据清单必须记录权利/治理依据、数据版本、来源分组、随机种子、文件哈希和批准有效期；
  锁定留出集一旦被用于调参即失效，必须生成新版本；
- 确定性候选必须证明相同代码、数据、配置和语料哈希可复现有序结果；随机性模型必须先以
  预实验估计方差，再在候选清单中固定重复次数、采样参数、汇总统计和置信区间方法；
- 延迟和容量实验必须预先登记预热、冷/热路径、重复次数、负载形状、资源上限、停止条件和
  异常运行处理，不能从一次本地运行推导 SLO；
- 需要人工标签的高风险语义样本必须使用版本化评分规则、记录标注者角色和分歧；同一人
  不能既修改待评候选又单独裁决其争议标签，裁决结果必须追加记录而非覆盖原标签；
- 报告必须同时给出总体指标、关键切片、方差/区间、错误与缺失样本、延迟、资源和成本；
  硬安全、法律、隐私或数据处理失败直接淘汰候选，不能由平均质量分抵消；
- 只有满足全部硬门禁、已批准业务门槛和 SLO 的候选才进入质量/延迟/成本/复杂度的
  Pareto 比较；选择与拒绝理由都必须绑定数据集、代码、环境和配置哈希；
- 实验报告不能自行批准或启用配置。参数决定、领域四眼审批、UAT、Alias 切换和最终开发
  启用仍走各自确定性门禁；证据缺失、过期或依赖变化时，相应能力保持关闭；
- 模型、Prompt、embedding、reranker、Chunk、检索参数、OCR/文档分类器、隐私组件或
  关键依赖改变时，必须按影响范围重跑评测；数据分布或风险假设漂移时必须生成新报告。

第一版官方资料正文变化仍全部要求 Compliance Reviewer 人工批准。因此“官方小变更自动
批准阈值”在第一版登记为明确禁用，而不是等待一个数值或使用默认值；未来若要启用，必须
先新增变化分类 Gold Set、漏判/绕过攻击测试、业务 UAT 和单独批准的设计变更。

---

## 28. 租户内脱敏案例经验子系统

### 28.1 产品语义与不可改变边界

对应架构决定：`aus-finops-ai-copilot/docs/adr/004-tenant-deidentified-historical-case-experience.md`。

本子系统允许同一租户内的其他 Case 按需参考历史处理经验，但不增加第七个 Agent，不训练或微调模型，也不把投诉事实写入 LangGraph Store。

统一业务名称为“脱敏案例经验记录”（代码对象可使用 `HistoricalCaseExperience`）。它是从一个合格的已关闭 Case 生成的结构化内部经验，不是压缩包、原 Case 副本、完整 Draft、Evidence 或政策。

硬边界：

- 只能在同一 `tenant_id` 内使用；
- 只处理已关闭、最终 Draft 已通过 Compliance 并经人工批准的 Case；
- 只索引最终发布的结构化脱敏版本；
- 原 Case ID、原始消息、附件、完整 Draft 和 PII 不进入经验索引；
- 不能建立跨 Case 稳定客户假名或识别重复客户；
- 不能作为当前 Case 事实、政策、Citation 或决定的唯一依据；
- 无法安全去标识化且仍保持业务意义的 Case 必须排除；
- 经验记录可暂停、撤回、过期、重扫和 supersede；
- 任何 Prompt、Agent 或人工角色都不能绕过确定性 scope、状态机和审批。

租户功能默认关闭。完成内部隐私/治理批准、配置不同用户身份的 Compliance Reviewer 和 Knowledge Manager 后，由两名不同 System Administrator 启用。功能有独立租户 Kill Switch。

### 28.2 领域对象

| 对象 | 责任 |
|---|---|
| `HistoricalCaseExperience` | 稳定的逻辑经验身份，绑定租户和受控来源关系 |
| `ExperienceVersion` | 不可变经验内容、来源快照、处理配置和内容 hash |
| `PrivacyAssessment` | 检测类别、转换方式、风险、残留扫描和结论；不复制被删除的原始值 |
| `ExperienceApproval` | 隐私审核或知识发布的 append-only 人工决定 |
| `ExperienceLifecycleEvent` | 生成、拒绝、发布、暂停、撤回、过期和 supersede 事件 |
| `ExperienceIndexItem` | 已发布版本的权威 chunk、Milvus entity、Collection 和检索配置引用 |
| `ExperienceUsage` | 某 Run/Turn/Agent 返回、采用和影响过的经验版本 |
| `ExperienceExclusion` | 重新调查、申诉、诉讼限制、隐私风险或租户规则等排除原因 |
| `TenantExperienceFeatureConfig` | 租户启用状态、Kill Switch、治理配置和版本化策略 |

原 Case 与经验记录之间的来源关系只保存在受控领域数据中：

- 不进入向量或关键词索引；
- 不返回给 Agent 或普通 Case Handler；
- System Administrator 和 Knowledge Manager 默认看不到；
- 只有同时获得原 Case 审核授权的 Compliance Reviewer 能在隐私审核时使用；
- 访问和比较行为全部审计。

### 28.3 脱敏案例经验记录内容

允许内容：

- 投诉、产品和 Issue 类别；
- 泛化后的相对时间线；
- Case 内局部假名，如 `CUSTOMER_1`、`MERCHANT_1`；
- 经过隐私处理的关键事实；
- 明确区分的已确认、未确认和争议事实；
- 当时适用的内部政策和官方资料版本引用；
- 人工可审计的处理理由摘要，不包含隐藏思维链；
- 补救措施类别和泛化金额区间；
- 最终处理结果；
- Compliance Finding 类别及处理结果；
- 相似性判断必须考虑的适用限制。

禁止内容：

- 原始附件、原始消息、完整历史 Draft；
- 姓名、地址、联系方式、账号、客户号、交易号和原 Case 编号；
- 可跨 Case 关联同一人的稳定假名；
- 被替换 PII 的映射或原值；
- 未批准旧 LLM 输出；
- 模型隐藏思维链；
- 可以合理重建客户身份的罕见组合。

### 28.4 候选条件与状态机

系统在 Case 同时满足以下条件后自动创建候选任务：

- Case 为正式 `closed`；
- 最终 Draft 通过完整 Citation 和 Compliance；
- 最终 Draft 已由授权员工批准；
- 不处于重新调查、申诉、诉讼限制、隔离或租户排除规则；
- 租户功能已启用。

持久化生命周期：

```text
candidate_generation_pending
  → sanitizing
  → privacy_review_pending
  → knowledge_review_pending
  → indexing_pending
  → published
```

异常和退出状态：

```text
generation_failed
privacy_rejected
knowledge_rejected
indexing_failed
high_risk_excluded
suspended
withdrawn
superseded
expired
```

规则：

- `eligible` 是创建候选前的确定性判定，不作为可检索状态；
- 正常修改必须创建新 Experience Version，旧审批自动失效；
- 拒绝后的修正必须创建新版本并重跑隐私处理；
- 只有成功建立并验证索引的版本才能进入 `published`；
- 同一逻辑经验只能有一个活动发布版本；
- 正常升级时旧发布版本可服务到新版本原子激活；
- 隐私问题、Case 重开、申诉或改判时旧版本立即 `suspended`，不等待替代版本；
- `withdrawn` 版本不能恢复，只能创建和重新审批新版本；
- 安全优先场景允许暂时没有可用经验版本。

### 28.5 隐私处理流水线

1. **固定来源快照**：固定 Case、Evidence、最终 Draft、Compliance 和历史政策版本；来源改变使候选失效。
2. **最小化输入**：优先使用结构化 Case 字段、已验证 Evidence、最终处理结果和 Compliance 记录，不把全部原始附件交给生成模型。
3. **直接标识处理**：删除或替换姓名、电话、邮箱、地址、TFN、证件、BSB、账号、卡号、客户号、交易号、Case reference 等。
4. **Case 内假名**：只在一个候选版本内维护人物和机构关系；不同 Case 使用独立命名空间。
5. **准标识符泛化**：默认把精确日期转换为相对时间/月/季度，把金额转换为区间，把年龄和地点降低到必要粒度；只有影响政策或处理逻辑时才保留更高精度并记录理由。
6. **非必要敏感信息最小化**：健康、困难、家庭、种族、宗教等与经验无关时删除。
7. **多层检测**：组合确定性格式校验、实体识别、受约束结构化转换和残留扫描；不能只用正则。
8. **重新识别检查**：检测罕见事件、小地区、公众人物、特殊职业、极端金额和多字段组合风险。
9. **语义保真检查**：确认 Issue、事件顺序、事实状态、政策版本、补救措施和结果没有被脱敏改变。
10. **人工隐私审核**：Compliance Reviewer 对照有权访问的原 Case。
11. **知识质量审核**：不同 Knowledge Manager 只查看脱敏版本和检查报告。
12. **发布前终检**：对最终不可变版本再次扫描，通过后才发起索引任务。

具体检测模型、风险阈值和泛化粒度必须通过隐私评测确定。隐私处理器不具有业务写权或 Agent 工具权限；其输出只是候选，由 Experience Service 校验和提交。

为了维持 Case 内假名一致性，可以创建加密临时映射。映射：

- 不进入普通领域表、日志、Outbox、索引或 Agent Context；
- 仅在受控处理和审核期间存在；
- 发布、拒绝或超时后删除；
- 审计只保留处理类别、配置版本和结果，不保留原值。

### 28.6 人类角色、权限和四眼审批

| 能力 | Case Handler | Compliance Reviewer | Knowledge Manager | System Administrator | Audit / Risk Reader |
|---|---|---|---|---|---|
| 查看 Case | 仅获授权 Case | 仅分配的审核 Case | 默认禁止 | 默认禁止 | 按授权只读 |
| 启动 Turn、编辑/提交 Draft | 允许 | 禁止自审 | 禁止 | 禁止 | 禁止 |
| 审核 Draft/Evidence/Finding | 禁止 | 允许 | 禁止 | 禁止 | 只读 |
| 审核经验隐私 | 禁止 | 允许 | 禁止 | 禁止 | 只读 |
| 发布经验 | 禁止 | 禁止 | 允许 | 禁止 | 只读 |
| 管理政策 | 禁止 | 批准 | 上传/维护 | 禁止 | 只读 |
| 管理租户配置和 Kill Switch | 禁止 | 禁止 | 禁止 | 允许 | 只读 |
| 管理用户、角色和权限 | 禁止 | 禁止 | 禁止 | 双人控制 | 只读 |
| Legal Hold 业务决定 | 禁止 | 仅独立高敏授权者 | 禁止 | 只执行技术策略 | 只读 |
| 导出最终 Draft | 获授权且通过门禁 | 默认禁止 | 禁止 | 禁止 | 默认禁止 |

必须由不同真实用户完成：

- Case Handler 提交最终 Draft，Compliance Reviewer 批准；
- Compliance Reviewer 审核经验隐私，Knowledge Manager 发布；
- Knowledge Manager 上传政策，Compliance Reviewer 批准；
- 原陈述人/Handler 提交 Human Attestation，独立 Reviewer 核实；
- System Administrator 发起高敏授权，另一管理员批准；
- Legal Hold 解除由不同授权 Reviewer 复核；
- Kill Switch 恢复由不同管理员确认。

单个授权人员可以立即执行安全停止动作：暂停/撤回经验、隔离资料、启用 Kill Switch 或建立临时 Legal Hold。重新发布、解除隔离、解除 Hold 或恢复 Kill Switch 必须回到完整审批链。

审批绑定不可变对象版本、内容 hash、阶段、actor、当时权限、时间、理由和支持材料。Agent、Worker 和 Service Account 不能充当人类审批人。

经验记录的紧急暂停或撤回可由有权的 Compliance Reviewer 或 Knowledge Manager 单独发起。新租户尚无第二名管理员时，初始管理员只能通过受控部署/租户开通流程创建，并记录不可修改的 bootstrap 审计事件；普通 UI 不提供绕过双管理员规则的入口。

### 28.7 Experience Service 与 Tool Gateway

`HistoricalCaseExperienceService` 是确定性业务规则唯一入口，负责：

- eligibility；
- 版本和状态机；
- tenant/resource scope；
- 隐私与知识审批顺序；
- 发布、暂停、撤回和 supersede；
- 可检索版本判定；
- 使用记录和 Draft 失效；
- Outbox 业务事件。

它是代码模块和领域边界，不要求拆成网络微服务。

Agent 不能直接调用 Service 任意方法。Tool Gateway 为 Agent 暴露最小工具：

```text
search_tenant_case_experiences(
  product_category,
  issue_types,
  generalized_facts,
  task_purpose
)
```

Agent 不提交 `tenant_id`、原 Case ID、客户身份、任意过滤表达式或期望结果。Tool Gateway 从可信 Run Context 注入 tenant/case/run/actor，校验 Agent allowlist、schema、预算、timeout、输出和审计，再调用 Experience Service。

`generalized_facts` 不是任意自由文本：它由服务端 Experience Query Builder 根据当前 Case 的受控结构化投影生成，或经同等 schema、直接标识扫描和长度限制校验。Agent 不能把原始投诉正文直接传入经验检索。

Agent 权限：

- Supervisor：只规划是否需要检索，不自由检索；
- Case Q&A：可按需检索并向内部用户解释相似点和差异；
- Draft：可按需参考处理结构和补救方式；
- Compliance：只能读取当前 Run 实际使用过的经验引用；
- Case Facts：禁止访问，防止历史事实污染；
- Policy：禁止访问，防止历史结果冒充政策。

### 28.8 检索、上下文和防污染

查询只使用产品、Issue、已脱敏事实摘要、泛化时间/金额和任务目的，不能把当前客户原始投诉全文写入 embedding 或日志。

服务端强制：

```text
tenant_id = trusted tenant
feature_enabled = true
status = published
privacy_status = passed
knowledge_status = approved
not suspended
not withdrawn
not expired
not excluded
not superseded
```

检索应返回一组具有代表性的结果，覆盖主要相似项、关键差异、不同结果、历史政策版本和适用限制。禁止按“补偿成功”“拒绝投诉”等期望结果选择性检索。具体 Top-K、多样性和 cutoff 由 Gold Set 评测确定。

Agent Context 中使用独立标签：

```text
NON_AUTHORITATIVE_TENANT_EXPERIENCE
```

硬规则：

- 经验不写入当前 Evidence Ledger；
- 不改变 Evidence verification 状态；
- 不作为政策 Evidence；
- 不满足事实或政策 Citation；
- 不成为决定的唯一依据；
- 对外 Draft 不出现经验编号或其他客户案例细节；
- 事实仍引用当前 Case Evidence；
- 规则仍引用当前有效政策或官方资料。

只要 Draft 使用过经验，Compliance 必须检查历史事实污染、旧政策误用、身份泄漏、单例锚定和过度一致性承诺。使用中的经验被暂停或撤回后，相关 Draft 审批失效，必须重新执行完整 Citation 和 Compliance。

`ExperienceUsage` 保存 run/turn/agent、检索配置、返回与采用版本、排名、适用限制和 Draft 影响，不保存含当前客户 PII 的原始查询文本。

### 28.9 用户界面

- System Administrator：只看功能开关、审批人配置、任务/索引健康和配置版本，不看正文；
- Compliance Reviewer：受控对照原 Case 与候选版本，查看转换和风险，批准、拒绝或提出结构化修正；
- Knowledge Manager：只看脱敏版本和隐私结论，发布、拒绝、暂停或撤回；
- Case Handler：第一版不能全库搜索，只能在当前 Turn 选择自动/禁用，并查看本 Turn 实际使用的脱敏摘要；
- Draft 页面：历史经验位于独立内部参考面板，不进入对外复制、下载或导出；
- Compliance 页面：展示实际使用版本、相似点、差异、适用限制和污染检查。

审核人不能原地覆盖候选内容。任何修正都创建新版本并重跑隐私检查。通知和 URL 不包含客户姓名、原 Case 编号、正文、文件名或精确准标识符。

### 28.10 Outbox、Worker、一致性和恢复

Knowledge Manager 批准时，Experience Service 在同一 PostgreSQL 事务中：

1. 把版本置为 `indexing_pending`；
2. 为权威经验 Child 创建 `search_index_jobs`；
3. 写入对应 `experience.index_requested` Outbox Event。

Dispatcher 将 Outbox 事件至少一次投递到 Celery，payload 只携带 `job_id`。Milvus Worker
加载 PostgreSQL 任务和权威 Chunk，并使用：

```text
experience_id + version_id + operation + processing_config_version
```

作为幂等键的一部分，对 `tenant_experience_chunks` 当前物理 Collection 执行确定性
`entity_id` upsert、Strong 回读和来源级对账，再由 Service 原子激活新版本。Outbox
只记录投递，`search_index_jobs` 记录实际工作；Celery result backend 不是业务真相。

Worker 使用 lease、heartbeat、重试和 Watchdog。重复投递、Worker crash 或 Dispatcher 在发送后崩溃都不能重复创建版本、审批、活动索引或通知。

撤回时先在数据库立即 `suspended/withdrawn`，检索返回前再次核验活动状态，再创建
DELETE Job/Outbox 异步清理 Milvus entity 和缓存。即使物理清理延迟，Agent 也不能
获得结果。

Background Task 不得绕过 CAS/version check 静默修改活动经验。隐私规则升级后，普通发现创建复核任务；确定性 Critical 泄漏可通过 Service 自动暂停并记录审计，但重新发布仍需完整双审。

### 28.11 失败与降级

- 无合适结果：明确返回无适用租户经验，不使用低相关项；
- 服务不可用：核心 Facts、Policy、Draft、Compliance 可继续，但明确标记本次未使用历史经验；
- 用户明确要求经验但不可用：告知不可用，不伪装成功；
- 索引失败：保持 `indexing_pending/indexing_failed`，不可检索；
- 并发审核：使用 CAS 和唯一约束拒绝过期或重复操作；
- 候选取消：在安全步骤停止并清理临时派生数据；
- 已发布记录不能普通取消，只能暂停、撤回或 supersede。

### 28.12 测试和开发环境门禁

除第 19 节通用测试外，必须建立带人工标注的澳大利亚金融投诉隐私集和历史经验 Gold Set，覆盖：

- 姓名、地址、DOB、电话、邮箱、TFN、证件、Medicare、BSB、账号、卡号、客户号和交易号；
- 文件名、页眉页脚、图片、OCR、拼写错误和混淆格式；
- 健康、困难客户、家庭和关联人员；
- 精确金额、日期、地区、职业及组合重新识别；
- 罕见事件、公众人物和极小群体；
- Prompt Injection；
- 相似事实不同关键条件、不同结果、旧政策、正确无答案；
- 跨租户诱导、暂停/撤回/superseded 版本；
- 历史事实和政策污染。

硬安全用例必须全部通过：跨租户拒绝、禁止 Agent 工具拒绝、直接标识不进入发布内容/索引/日志、Critical 泄漏阻断、双审不可绕过、暂停/撤回立即不可检索。

PII 召回/误报、重新识别、语义保真、检索质量、延迟和成本门槛由评测与业务 UAT 确定。

当前阶段只升级开发环境：

- 功能默认关闭；
- 先使用合成数据和治理批准的测试样本；
- 不复制生产客户数据到普通开发环境；
- 旧 `historical_case` 先隔离；
- 所有硬安全、隐私、可靠性和端到端门禁通过并经用户审核后才受控启用。

未来正式上线在新的部署环境完整安装目标 schema。旧数据如需迁移，必须使用单独的数据迁移和隐私治理流程；本阶段不设计现有生产环境原地升级。
