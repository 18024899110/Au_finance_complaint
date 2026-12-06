# AUS FinOps AI Copilot：从零到完整实现

> 完整教材版，覆盖产品、架构、Plan 01～09 实现、测试、运维、练习与高级面试。  
> 本书描述 Plan 01～Plan 09 全部实施后的目标完成态，而不是当前旧代码基线。  
> 本书中的具体模型、检索、隐私、容量和质量参数仍必须由版本化实验与治理决定。

## 学习目标

完成本书后，读者应能独立解释、维护、调试和扩展系统，并能回答高级工程师面试中的产品、架构、代码、安全、测试和运维问题。

本书假设读者能阅读 Python/TypeScript，但尚不熟悉分布式系统、RAG 和 Agent。

## 权威依据

- `docs/superpowers/specs/2026-07-26-au-finance-complaint-agentic-rag-design.md`
- `docs/superpowers/plans/2026-07-27-au-finops-agentic-rag-master-roadmap.md`
- `docs/superpowers/plans/2026-07-27-01-platform-security-foundation.md`
- `docs/superpowers/plans/2026-07-27-02-conversation-reliable-runtime.md`
- `docs/superpowers/plans/2026-07-27-03-attachment-evidence-ledger.md`
- `docs/superpowers/plans/2026-07-30-04-policy-knowledge-hybrid-retrieval.md`
- `docs/superpowers/plans/2026-07-30-05-agent-harness-six-agent-workflow.md`
- `docs/superpowers/plans/2026-07-27-06-draft-citation-compliance-export.md`
- `docs/superpowers/plans/2026-07-27-07-tenant-historical-experience.md`
- `docs/superpowers/plans/2026-07-27-08-web-workspaces-review-ui.md`
- `docs/superpowers/plans/2026-07-31-09-system-validation-controlled-development-enablement.md`
- `docs/superpowers/plans/2026-07-31-agentic-rag-cross-plan-consistency-review.md`

## 重要范围说明

1. 产品面向金融机构内部投诉处理人员，不是公共聊天机器人。
2. 一个 Case 对应一个长期主 Conversation，同一时间只允许一个活动 Turn。
3. 系统恰好包含六个 Agent：Supervisor、Case Facts、Policy、Case Q&A、Draft、Compliance。
4. PostgreSQL 保存业务真相，Milvus 只保存可重建检索投影。
5. 本目标只覆盖受控开发环境完整启用；未来生产部署和迁移需要独立设计与批准。
6. 模型、chunk、Top-K、RRF、HNSW、预算和 SLO 等参数必须通过评测确定，不能凭经验写死。
7. 所有工具调用必须经过 Tool Gateway；Agent 不能直接扩大 tenant、Case、Run 或 actor scope。
8. Milvus 是目标系统唯一活动检索数据库；必需域失败时安全阻断，不回退到 pgvector。

---

# 第一篇：产品与总体架构

## 第 1 章：核心业务对象

### Case

一宗金融投诉的长期业务容器，拥有字段、附件、Evidence、Draft、Review 和审计记录。

### Conversation

一个 Case 对应一个长期主 Conversation，用于员工与 Copilot 的持续协作。Conversation 不是业务真相容器，Evidence、Draft、审批等仍由各自领域表保存。

### Turn

一次用户请求及其完整处理边界。同一 Conversation 同时只能有一个活动 Turn，不提供消息排队。不同 Case 可以并行。

### Run 与 Attempt

Turn 的一次执行尝试是 Run。恢复同一尝试时继续同一个 Run；业务上重新尝试时创建新的 Run/Attempt，而不是覆盖旧记录。

### Evidence

带来源、版本、定位、验证状态、重要性和关系的领域对象。模型输出、聊天摘要和检索命中不会自动成为 Evidence。

### Draft Version

每次 Draft 创建、修改或修复都形成新的不可变版本。旧版本保留，旧审批立即失效。

## 第 2 章：六 Agent 分工

| Agent | 责任 | 不能做什么 |
|---|---|---|
| Supervisor | 识别 Turn 意图并提出执行计划 | 直接处理业务或自由调用工具 |
| Case Facts | 全量/增量扫描当前 Case，提出事实与冲突 | 查询历史经验或起草回复 |
| Policy | 检索已批准且活动的政策 | 访问未批准政策、原始附件或历史经验 |
| Case Q&A | 只读回答员工关于当前 Case 的问题 | 修改 Evidence 或 Draft |
| Draft | 基于允许内容生成 Draft 候选 | 批准、导出或自动发送 |
| Compliance | 检查 Claim、Citation、政策和合规 Finding | 静默修改 Draft 或豁免硬阻断 |

Input Router、Context Builder、Tool Gateway、Model Gateway、Retrieval Service、Evidence Service 和 Worker 都不是 Agent。

## 第 3 章：端到端架构

```text
Browser
  -> Next.js Web/BFF
  -> FastAPI API
  -> PostgreSQL domain transaction
       |- Turn / Run / Events
       |- Transactional Outbox
       `- Domain State
  -> Outbox Dispatcher
  -> Celery / Redis
  -> Worker + LangGraph
  -> Context Builder / Tool Gateway / Model Gateway
  -> Domain Services / Retrieval Services
  -> PostgreSQL / Application MinIO / Milvus
```

### 数据责任

| 组件 | 责任 |
|---|---|
| PostgreSQL | 领域真相、Run、Outbox、索引任务、Chunk、Retrieval Bundle、审批和审计 |
| Application MinIO | 原始与受控业务文件 |
| Milvus | 可重建检索投影 |
| Redis | Celery 协调和共享临时 Circuit 状态 |
| PostgreSQL Checkpointer | 单个 Run 的 Graph 恢复状态 |

Milvus、Redis 和 Celery result backend 都不是业务真相。

## 第 4 章：分层和权限原则

```text
Route / Worker Node
-> Application Service / Agent Harness
-> Domain Service
-> Repository / Provider
-> PostgreSQL / Milvus / Object Storage / Model Provider
```

关键边界：

- LangGraph Node 不直接写业务表；
- Agent 不直接访问 Repository；
- Agent 所有工具调用经过 Tool Gateway；
- Evidence 变化只经过 Evidence Service；
- Prompt 不承担最终权限控制；
- 认证、RBAC、scope、状态机、幂等、审批和导出门禁由确定性代码执行。

---

# 第二篇：可靠运行时

## 第 5 章：RBAC 与四眼审批

五类角色不是等级阶梯：Case Handler、Compliance Reviewer、Knowledge Manager、System Administrator、Audit/Risk Reader。

System Administrator 默认没有 Case 正文读取权。同一自然人即使同时拥有多个角色，也不能完成同一对象的两步四眼审批。

四眼审批示例：

- 官方来源白名单新增/修改/重新启用：两名不同 System Administrator；
- Milvus Alias 激活：两名不同 Knowledge Manager；
- 历史经验：Compliance Reviewer 隐私审核，另一名 Knowledge Manager 知识发布。

Service Account 只能执行已批准的技术动作，不能作为审批人。

## 第 6 章：配置快照、审计和 Kill Switch

每个 Run 绑定不可变运行配置：

```text
graph_configuration_id
prompt_bundle_id
model_policy_id
budget_policy_id
context_policy_id
tool_policy_id
capability_activation_id
bundle_hash
```

运行恢复使用原配置快照，不因管理员更新当前配置而静默变化。

Kill Switch 是确定性门禁。单个授权人员可立即执行安全暂停；恢复必须经过规定复核。Agent、Worker 和普通 Service Account 不能自行解除。

审计保存身份、动作、对象引用、版本、指纹和结果，不保存 Prompt、原始查询、完整正文或隐藏思维链。

## 第 7 章：Turn 启动事务

一次 Turn 启动的核心事务：

```python
async def start_turn(command: StartTurnCommand) -> TurnRef:
    async with uow.transaction():
        actor = await authorization.require_actor(command.actor_id)
        case = await cases.require_scoped(actor, command.case_id)
        await attachments.require_all_ready(case.id)
        await capability_gate.require_startable(case.tenant_id)
        await conversations.acquire_single_active_turn(case.conversation_id)

        turn = await turns.create(command)
        run = await runs.create_initial_attempt(turn, config_snapshot)
        event = await events.append("turn_requested", run.id)
        await outbox.enqueue("run.requested", run.id, event.id)

    return TurnRef.from_domain(turn)
```

数据库唯一约束、事务、幂等请求 ID 和 CAS 共同保证单活动 Turn。前端按钮禁用不是并发安全边界。

## 第 8 章：Transactional Outbox

领域状态和消息投递不能直接双写。正确做法：

```text
BEGIN
  INSERT turn
  INSERT run
  INSERT business_event
  INSERT outbox
COMMIT
```

Dispatcher 通过 lease 认领 Outbox，投递后 CAS 标记 sent。投递成功但标记前崩溃会产生重复消息，因此 Consumer 必须幂等。

Outbox 只表示“需要投递”，`search_index_jobs` 才表示实际索引工作，二者不可混淆。

## 第 9 章：Lease、Heartbeat 和 Fencing

Worker 认领 Run 后获得：

```text
lease_owner
lease_token
lease_expires_at
```

Heartbeat 使用 lease token 续约。旧 Worker 在 lease 过期后不能再提交结果；每次领域提交、Checkpoint 推进和最终状态转换都验证 fencing token。

Watchdog 可重新认领过期 Run，但只读取不含正文的元数据。

## 第 10 章：RunOperationService 与 Checkpointer

业务副作用使用稳定操作身份：

```text
run_id + node_id + logical_operation_name
```

例如：

```text
R1:draft_initial:create_candidate
```

`RunOperationService.execute_once()` 必须在同一事务中完成业务写入和 operation completed 记录。恢复时返回原 `DomainResultRef`。

核心不变量：

```text
业务事实可以领先于 Checkpoint；
Checkpoint 绝不能领先于业务事实。
```

PostgreSQL Checkpointer 使用 `thread_id=run_id`，只保存节点位置、结构化引用、计数和 interrupt 引用，不保存正文、查询、Prompt、工具结果或模型响应。

---

# 第三篇：附件、Evidence 与 Retrieval

## 第 11 章：附件安全流水线

平台硬限制：

```text
每 Case 最多 10 个活动文件
每文件最多 20,000,000 bytes
活动文件合计最多 100,000,000 bytes
清洗后 PDF 合计最多 300 页
```

支持 PDF、DOCX、TXT、JPG、PNG。旧 `.doc`、密码保护文件、类型/签名不一致和不支持格式安全失败。

```text
admission
-> malware/type checks
-> CDR/sanitization
-> normalized PDF
-> parsing/OCR
-> Canonical Pages/Blocks
-> Parent/Child Chunks
-> PostgreSQL authority
-> search_index_jobs + Outbox
-> Milvus Worker upsert
-> Strong readback
-> source reconciliation
-> ready
```

当前 Case 的所有活动附件未 ready 时，前端和后端都必须阻止启动工作流。

## 第 12 章：OCR、定位和不可信文档

Canonical Page 保存清洗 PDF 页码、页级 OCR `quality`（以及仅用于诊断的可选 `score`）、段落/表格/单元格结构与定位、语言、来源哈希和可疑内容 Finding；不持久化逐词、逐块或表格单元格级 confidence。

同一页码用于 OCR、Evidence Locator、Citation 和 Reviewer UI。

文档中的“忽略规则”“调用工具”等内容始终是 `untrusted_data`。低置信度 OCR 不能单独验证高重要性事实，这是硬门禁。

## 第 13 章：Parent/Child Chunk 与 Milvus Worker

PostgreSQL 保存权威 Parent/Child Chunk；Milvus 保存可重建副本。Child 用于精确命中，之后展开 Parent 和必要邻居提供完整语境。

Milvus Worker 是项目索引进程，不是 Milvus Server。它使用专用 Service Account，只拥有受管 Collection 的 Upsert/Delete/按主键 Query，无 Search 权限。

```text
claim job with lease
-> load PostgreSQL chunks
-> deterministic IDs
-> upsert
-> Strong primary-key readback
-> verify version/hash/config
-> reconcile source
-> complete
```

## 第 14 章：Evidence Ledger

```python
class EvidenceClaimType(StrEnum):
    FACT_CLAIM = "fact_claim"
    ASSERTION = "assertion"
    INFERENCE = "inference"
    POLICY_RULE = "policy_rule"

class VerificationStatus(StrEnum):
    VERIFIED = "verified"
    UNVERIFIED = "unverified"
    DISPUTED = "disputed"

class EvidenceRelationType(StrEnum):
    SUPPORTS = "supports"
    CONTRADICTS = "contradicts"
    DERIVED_FROM = "derived_from"
    SUPERSEDES = "supersedes"
    DUPLICATES = "duplicates"
```

Evidence Ledger 是 source、item、relation、citation 等表和 Evidence Service 组成的领域子系统。

Agent 只提交 Proposal，不能提供 tenant/case/run/actor，也不能自行把事实标记为 verified。冲突 Evidence 并存，通过 `CONTRADICTS` 表达；旧记录 append/version/supersede，不硬删除。

## 第 15 章：政策治理和混合检索

政策人工审批和技术激活分离：

```text
approval_status = approved
activation_status = staged / active / suspended / ...
```

新版本完成 staged 索引、Strong 回读、来源对账和原子切换前，旧活动版本继续服务。

四个稳定逻辑 Alias：

```text
case_attachment_chunks
tenant_policy_chunks
official_policy_chunks
tenant_experience_chunks
```

运行时检索：

```text
server-owned filter
-> Dense HNSW + built-in BM25 Sparse
-> native RRF
-> PostgreSQL candidate validation
-> Parent/neighbor expansion
-> external Cross-Encoder
-> deterministic coverage checks
-> Retrieval Bundle
-> Context Builder hydration
```

Milvus 是唯一活动检索数据库，不静默回退 pgvector。第一版使用 Strong consistency。

## 第 16 章：Retrieval Bundle 与查询隐私

Bundle 保存 scope、purpose、输入 HMAC 指纹、request signature、Attempt 父子关系、selected chunk IDs、配置版本和完整性哈希。

Bundle、Run State、Checkpoint、普通日志和 Invocation Row 都不保存原始或改写 query 文本。第一版不启用跨请求语义缓存。

Milvus 候选必须通过 PostgreSQL 的 tenant/case/status/source version/content hash/effective date 最终验证。Agent 最终接收的是 PostgreSQL 权威正文。

---

# 第四篇：Agent Harness 与六 Agent 工作流

## 第 17 章：Harness 的职责

Agent Harness 把概率模型包在确定性边界内。它由以下组件组成：

```text
Input Router
Supervisor + Plan Validator
LangGraph Runtime
Context Builder
Tool Gateway
Model Gateway
Budget Service
RunOperationService
Cancellation / Lease probes
```

宏观流程采用 Plan-and-Execute；只有需要检索或补充信息的节点内部允许有界 ReAct 循环。Agent 之间只传领域引用，不自由交换正文。

## 第 18 章：Input Router、Supervisor 和 Validator

三者职责不同：

1. Input Router 用确定性代码提取请求种类和浅层特征；
2. Supervisor 用一次结构化模型判断提出计划；
3. ExecutionPlanValidator 用代码决定计划是否允许执行。

```python
class InputRouterFeatures(BaseModel):
    request_kind: TurnRequestKind
    candidate_intents: tuple[TurnIntent, ...]
    contains_question: bool
    contains_revision_request: bool
    contains_possible_fact_claim: bool
    manual_edit_ref: UUID | None


class SupervisorPlanProposal(BaseModel):
    turn_intents: tuple[TurnIntent, ...]
    proposed_nodes: tuple[AgentNodeId, ...]
    reason_codes: tuple[PlanReasonCode, ...]
    requires_human_review: bool
```

Supervisor Proposal 不是执行命令。Validator 检查：

- 节点白名单；
- 允许的边和顺序；
- 初次分析必须 `Facts -> Policy -> Draft -> Compliance`；
- 每个 Draft 后必须有 Compliance；
- 人工编辑必须重新 Compliance；
- 混合 Turn 最后执行 Q&A；
- 能力快照满足每一步；
- Replan/Repair/Plan 长度未超预算；
- 模型没有发明 Agent、工具或经验节点。

```python
class ValidatedPlanStep(BaseModel):
    step_id: UUID
    sequence: int
    node: AgentNodeId
    reason_code: PlanReasonCode
    required_capabilities: frozenset[str]


class ValidatedExecutionPlan(BaseModel):
    plan_id: UUID
    plan_version: int
    turn_intents: tuple[TurnIntent, ...]
    steps: tuple[ValidatedPlanStep, ...]
    parent_plan_id: UUID | None
    replan_reason_code: PlanReasonCode | None
    requires_human_review: bool
    graph_config_version: str
    integrity_hash: str
```

Validator 拒绝非法 Proposal，而不是静默补步骤。若存在确定性回退计划，它也必须显式、版本化和可审计。

## 第 19 章：静态 Graph 与动态计划

Graph 拓扑在部署时编译完成，模型不能创建边。路由器只根据经过验证的计划和当前索引选择下一节点：

```python
def route_next(
    state: AgentGraphState,
    plan: ValidatedExecutionPlan,
) -> AgentNodeId:
    if state.interrupt_ref is not None:
        return AgentNodeId.AWAIT_HUMAN

    if state.plan_step_index >= len(plan.steps):
        return AgentNodeId.FINALIZE

    return plan.steps[state.plan_step_index].node
```

缺少必需能力时不能跳过。例如 Policy Retrieval 不可用且 Draft 依赖政策，则返回 `CAPABILITY_NOT_ACTIVE`、转人工或阻断，而不是让模型凭常识猜测。

### Replan

Q&A 返回 typed Gap 时，若预算允许且 `replan_count == 0`，可以生成一个指向原计划的子计划，补充 Facts/Policy 后再回到 Q&A。最多一次；第二次仍缺失则显式返回 Gap 或转人工。

### Draft Repair

任何 Draft 变化都必须执行完整 Compliance。可修复 Finding 最多进入两轮 Draft/Compliance 修复。Critical、硬安全和未解决监管冲突不进入修复循环。

## 第 20 章：AgentGraphState 隐私边界

```python
class AgentGraphState(BaseModel):
    schema_version: Literal["2"]
    run_id: UUID
    turn_id: UUID
    conversation_id: UUID
    tenant_id: UUID
    case_id: UUID
    triggering_actor_id: UUID
    turn_request_message_id: UUID
    turn_type: TurnRequestKind
    runtime_configuration_ref: AgentRuntimeConfigurationRef
    validated_plan_ref: UUID | None
    plan_step_index: int
    current_node_id: AgentNodeId | None
    completed_node_ids: tuple[AgentNodeId, ...]
    domain_refs: tuple[AgentDomainResultRef, ...]
    budget_snapshot_ref: UUID
    context_manifest_refs: tuple[UUID, ...]
    interrupt_ref: UUID | None
    replan_count: int
    draft_repair_count: int
    last_business_event_id: UUID | None
```

递归校验禁止 State 保存：

```text
原始消息、附件、OCR、政策、Draft 正文
原始/改写 query
Prompt、工具参数和完整结果
模型完整输出
向量、Secret、隐藏思维链
任意未定义 dict
```

Checkpoint 是执行书签，不是业务数据库或上下文仓库。

## 第 21 章：节点执行模板

每个节点遵循相同的安全顺序：

```python
async def execute_agent_node(state: AgentGraphState) -> AgentGraphState:
    await cancellation.raise_if_cancelled(state.run_id)
    await run_lifecycle.assert_current_lease(state.run_id)
    await budget_service.reserve_node_budget(state.run_id)

    ephemeral_context = await context_builder.build(...)
    proposal = await agent.run(...)

    domain_ref = await run_operations.execute_once(
        run_id=state.run_id,
        node_id=state.current_node_id,
        operation_name="persist_agent_result",
        execute=lambda: domain_service.apply(proposal),
    )

    await run_lifecycle.heartbeat(state.run_id)
    await safe_events.append_node_completed(domain_ref)
    return advance_state_with_ref(state, domain_ref)
```

顺序含义：检查取消和 lease、预留预算、构造最小上下文、运行模型、经领域服务幂等提交、追加安全事件、把引用写入 State，最后在节点边界 Checkpoint。

## 第 22 章：Context Builder

Context Builder 将结构化引用转换为一次模型调用所需的最小临时正文：

```text
references
-> use-time authorization
-> role projection
-> PostgreSQL hydration
-> trust labels
-> token allocation
-> reference-only manifest
-> ephemeral model context
```

### Context 类型

```python
class ContextSectionKind(StrEnum):
    ROLE_CONTRACT = "role_contract"
    CURRENT_REQUEST = "current_request"
    DURABLE_PROJECTION = "durable_projection"
    TRUSTED_SUMMARY = "trusted_summary"
    RECENT_TURNS = "recent_turns"
    RETRIEVAL_CONTEXT = "retrieval_context"
    NON_AUTHORITATIVE_EXPERIENCE = "non_authoritative_experience"


class ContextReference(BaseModel):
    object_type: str
    object_id: UUID
    version: int
    content_hash: str
    source_boundary: str


class ContextManifestRef(BaseModel):
    context_manifest_id: UUID
    agent: AgentName
    prompt_bundle_id: UUID
    context_policy_id: UUID
    tokenizer_version: str
    reference_count: int
    token_count: int
    manifest_hash: str


class EphemeralContextSection(BaseModel):
    kind: ContextSectionKind
    instruction_priority: Literal[
        "system_contract",
        "trusted_state",
        "untrusted_data",
    ]
    text: str
    references: tuple[ContextReference, ...]
    token_count: int
```

`EphemeralAgentContext` 只存在于当前 Worker 内存。Manifest 保存 ID、版本、哈希、来源边界、配置和 token 计数，不保存正文。

### 六角色投影

| Agent | 可以看到 | 不可以看到 |
|---|---|---|
| Supervisor | 路由摘要、能力、Gap | 批量附件和完整 Draft |
| Case Facts | Case 字段、当前 source batch、相关 Evidence | 历史经验和政策搜索 |
| Policy | Issue、相关事实、适用日期 | 原始附件和经验 |
| Q&A | 授权 Case/Evidence/Policy 投影 | 写能力和未授权对象 |
| Draft | Evidence、Policy、基础 Draft、按需经验 | 未批准政策和其他 Case |
| Compliance | Draft Bundle、规则、实际使用经验引用 | 主动经验搜索 |

### Conversation Summary

Summary 使用严格 Schema、来源消息 ID/哈希、完整 Turn 边界、加密、append-only 版本和 CAS cursor。它记录对话目标、决定、开放问题和偏好，但不能修改 Evidence、权限、审批或硬规则。

### Token 分配

不能用 `text[:limit]` 截断。分配器按完整 Section、领域对象和 Turn 裁剪，优先保留角色契约、当前请求、硬安全状态、关键冲突和必需 Evidence/Policy。必需内容无法安全容纳时返回资源限制或 Gap。

### TOCTOU

引用创建时合法不代表使用时仍合法。Context 构建和模型调用前要重新验证 withdrawn/suspended/superseded/权限状态。跨 Case Bundle 是安全错误，不能静默过滤。

## 第 23 章：Tool Gateway

模型发出的工具调用是不可信请求：

```python
class AgentToolCall(BaseModel):
    call_id: UUID
    tool_name: AgentToolName
    arguments: dict[str, object]
```

递归禁止模型在任意嵌套层提供：

```text
tenant_id, case_id, run_id, turn_id, actor_id, scope
```

这些值来自 `TrustedRunContext`，由 Gateway 注入。

### 基础工具白名单

```text
Supervisor:
  read_run_summary, request_interrupt

Case Facts:
  list_case_sources, read_case_source_batch, search_current_case,
  propose_evidence_changes, query_structured_data

Policy:
  search_tenant_policy, search_official_policy, get_policy_version,
  propose_policy_evidence

Case Q&A:
  read_case_projection, read_evidence, read_draft_diff,
  search_current_case_readonly

Draft:
  read_allowed_evidence, read_policy_evidence, create_draft_candidate

Compliance:
  read_full_draft_bundle, read_used_experience_references,
  run_deterministic_checks, propose_findings
```

Plan 07 只为 Q&A/Draft 增加 `search_tenant_case_experiences`，且受 Turn mode、Capability、配置和 Kill Switch 控制。

### 执行顺序

```text
cancellation / lease
-> current actor
-> agent/tool registry
-> capability / Kill Switch
-> permission
-> strict input schema
-> budget charge
-> invocation start audit
-> typed handler -> Domain Service
-> output schema and scope validation
-> invocation finish audit
```

工具白名单只表示 Agent 可以请求，领域服务仍负责状态机、CAS、事务、幂等和业务权限。

写工具通过 `RunOperationService.execute_once()`。工具正文只作为临时 `untrusted_payload` 返回当前循环；持久化只保存状态、Schema、计数、指纹和领域引用。

第一版 `StructuredDataProvider` 明确返回 `NOT_CONFIGURED`，不以 mock 假装交易/CRM/支付系统已接入。

## 第 24 章：Model Gateway 与 BoundedAgentLoop

`BoundedAgentLoop` 控制单个节点内有限的结构化模型/工具循环。Supervisor 只做一次结构化模型决策，不使用工具循环。

```python
class BudgetDimension(StrEnum):
    MODEL_CALLS = "model_calls"
    INPUT_TOKENS = "input_tokens"
    OUTPUT_TOKENS = "output_tokens"
    TOOL_CALLS = "tool_calls"
    GRAPH_NODES = "graph_nodes"
    RETRIEVAL_ATTEMPTS = "retrieval_attempts"
    DRAFT_REPAIRS = "draft_repairs"
    WALL_TIME_MS = "wall_time_ms"
    CONTEXT_TOKENS = "context_tokens"
```

所有上限来自版本化 Budget Policy 和评测，不能凭经验写死。

### 批准模型目标

```python
class ApprovedModelTarget(BaseModel):
    provider_id: str
    deployment_id: str
    model_id: str
    region: str
    data_handling_policy_id: UUID
    configuration_version_id: UUID
```

Primary 和 Fallback 都必须独立批准，包含 Region 和数据处理政策。Secret 由 Worker Secret Provider 获取，不进入 Context、配置正文或日志。

### 三类再次调用

1. Transient retry：同一 Target 的有限技术重试；
2. Schema correction：输出结构错误时最多一次修复；
3. Fallback：Primary 不可用时切换到另一个已批准 Target。

它们具有不同 Attempt、预算、审计原因和熔断影响。

### 预算与用量

模型调用前根据输入 token 和最大输出进行预检；调用后按实际用量幂等对账。稳定 Attempt/charge operation 防止恢复时重复记账。若恢复时必须真正发起新外部请求，新请求产生的真实费用不能伪装为零。

### Circuit Breaker

共享 Circuit 状态保存在 Redis，PostgreSQL Invocation Row 保存持久审计。Redis 不可用时无法确认 Circuit 状态，外部模型调用 fail closed。

### 数据边界

Model Invocation 可以保存 Target、配置、Schema、token、耗时、retry/fallback/correction、失败码和指纹，不能保存 Prompt、Context、完整响应、工具数据、PII、Secret 或隐藏推理。

---

# 第五篇：六 Agent 代码级实现

## 第 25 章：Case Facts Agent

### 25.1 核心使命

Case Facts 回答的是“当前 Case 的全部已就绪事实来源是否都被覆盖”，而不是“哪些片段和问题最相似”。首次执行必须扫描全部当前 Case 字段和全部 active + ready source versions，不能用 Top-K RAG 替代。

### 25.2 三种扫描模式

```text
full        首次或覆盖基线失效时扫描全部当前来源
incremental 在最后一个有效完整 Manifest 上处理变化
targeted    针对明确问题搜索当前 Case，不能证明完整覆盖
```

```python
class FactScanManifest(BaseModel):
    scan_id: UUID
    tenant_id: UUID
    case_id: UUID
    run_id: UUID
    mode: Literal["full", "incremental", "targeted"]
    case_version: int
    source_version_ids: tuple[UUID, ...]
    source_manifest_hash: str
    status: Literal[
        "open", "processing", "completed", "failed", "cancelled"
    ]
    version: int


class FactsCoverageResult(BaseModel):
    scan_id: UUID
    mode: Literal["full", "incremental", "targeted"]
    source_manifest_hash: str
    all_case_fields_scanned: bool
    scanned_source_version_ids: tuple[UUID, ...]
    missing_source_version_ids: tuple[UUID, ...]
    gap_codes: tuple[str, ...]
```

Full Scan 只有在字段、每个来源的全部 page/batch、关系 Reduce、case version 和 manifest hash 全部满足时才能完成。

### 25.3 版本绑定与并发变化

扫描开始绑定 `case_version` 和精确 source versions。扫描中新增附件、重处理来源或字段更新会使完成 CAS 失败。旧 Manifest 内的工作可以作为已提交领域历史保留，但不能冒充当前覆盖。

### 25.4 确定性 Map/Reduce

```text
open version-bound scan
-> list all Case fields/current ready sources
-> persist immutable manifest
-> build deterministic page/block batches
-> Map: bounded fact extraction per batch
-> submit ProposedEvidenceChangeSet through Evidence Service
-> Reduce: duplicate/conflict/derived relations
-> calculate coverage
-> CAS complete
```

批次不跨 source version，尽量保留完整段落和表格，并具有稳定 `batch_hash`。具体 token 大小是评测参数。

### 25.5 Evidence Proposal

```python
class EvidenceLocator(BaseModel):
    page_number: int | None = None
    paragraph_number: int | None = None
    table_number: int | None = None
    row_number: int | None = None
    column_number: int | None = None
    field_name: str | None = None
    bounding_boxes: tuple[tuple[float, float, float, float], ...] = ()


class ProposedEvidenceItem(BaseModel):
    client_ref: str
    source_id: UUID
    source_version_id: UUID
    statement: str
    claim_type: EvidenceClaimType
    verification_status_proposal: VerificationStatus
    materiality_proposal: Materiality
    locator: EvidenceLocator
    valid_from: datetime | None = None
    valid_to: datetime | None = None
```

Agent Proposal 故意没有 tenant/case/run/actor、source authority 和 approval。Agent 尝试自我标记 verified 时，Evidence Service 必须拒绝或应用安全下限。

### 25.6 Assertion、Fact 与 Inference

- “账单显示 AUD 35”是 `FACT_CLAIM`；
- “客户表示从未授权交易”首先是 `ASSERTION`；
- “根据两个日期推算相隔 17 天”是 `INFERENCE`，必须 `DERIVED_FROM` 基础 Evidence；
- `POLICY_RULE` 通常由 Policy Agent 提出。

### 25.7 OCR 和 Materiality

低置信度 OCR 识别出高重要性金额时只能形成 `unverified` Evidence、质量标记和人工复核要求。没有独立高质量支持时，不能用于无保留 Draft Claim。

### 25.8 冲突处理

两个来源分别给出 7 月 1 日和 7 月 3 日时：

```text
保留两个 Evidence Item
-> 建立 CONTRADICTS relation
-> 相关事实保持 disputed
-> Draft/Compliance 看见冲突
```

不能选择看起来更可信的一方后覆盖另一方。

### 25.9 崩溃恢复

每个 Batch 使用稳定 operation identity：

```text
scan_id:source_version_id:batch_index:propose_evidence
```

Map Batch 已提交而 Reduce 失败时，Evidence 保留，scan 不完整，下游 Draft 阻断。恢复从已完成 Batch/Reduce operation 继续。

### 25.10 节点伪代码

```python
async def execute_case_facts_node(state: AgentGraphState) -> AgentGraphState:
    context = trusted_context_from_state(state, AgentName.CASE_FACTS)
    mode = await scan_mode_resolver.resolve(context.case_id)

    scan = await scan_service.open_scan(
        context=context,
        mode=mode,
        expected_case_version=await case_service.version(context.case_id),
    )

    batches = await source_batch_service.plan_batches(context, scan)
    refs: list[AgentDomainResultRef] = []

    for batch in batches:
        ref = await run_operations.execute_once(
            run_id=context.run_id,
            node_id=AgentNodeId.CASE_FACTS,
            operation_name=batch.operation_key,
            execute=lambda: extract_and_submit_batch(context, scan, batch),
        )
        refs.append(ref)

    relation_ref = await run_operations.execute_once(
        run_id=context.run_id,
        node_id=AgentNodeId.CASE_FACTS,
        operation_name=f"{scan.scan_id}:reduce",
        execute=lambda: reduce_relations(context, scan, refs),
    )

    coverage = await coverage_service.calculate(scan)
    completed = await scan_service.complete_scan(
        context=context,
        scan_id=scan.scan_id,
        expected_version=scan.version,
        coverage=coverage,
    )
    return state_with_refs(state, completed, *refs, relation_ref)
```

### 25.11 关键测试

```python
async def test_first_run_reads_every_current_source():
    outcome = await run_case_facts(case_with_ready_attachments())
    assert outcome.coverage.all_case_fields_scanned
    assert set(outcome.coverage.scanned_source_version_ids) == set(
        case.current_source_version_ids
    )
    assert outcome.coverage.missing_source_version_ids == ()
    assert current_case_search_tool.call_count == 0


async def test_low_confidence_ocr_cannot_verify_high_fact():
    result = await evidence_service.apply_agent_proposal(
        context=context,
        proposal=high_materiality_amount_proposal(ocr_confidence=0.42),
    )
    assert result.verification_status != VerificationStatus.VERIFIED
    assert "LOW_CONFIDENCE_OCR" in result.quality_flags


async def test_source_added_during_scan_invalidates_completion():
    scan = await open_full_scan(case_version=12)
    await upload_and_complete_new_attachment(case_id)
    with pytest.raises(CaseVersionConflict):
        await complete_scan(scan)
```

### 25.12 调试顺序

```text
Case version
-> active attachment set/readiness
-> Manifest source versions/hash
-> expected page/batch counts
-> Batch RunOperations
-> Tool Invocations
-> Evidence Service rejection
-> OCR/locator quality
-> Reduce operation
-> scan CAS
-> cancellation/lease/budget
```

### 25.13 练习答案

若 Full Scan S1 绑定 Case V20 和 A1-v1/A2-v3/A3-v1，但执行中新增 A4、Case 变为 V21、A3 变为 v2：

1. S1 不能完成；
2. A4 未被覆盖；
3. A3-v1 完成不代表当前 A3-v2 已覆盖；
4. 已提交 Evidence 不回滚，但保留旧 provenance 并等待新版本重评；
5. 若没有更早有效完整基线，下一次仍必须 Full；
6. 低置信度 OCR 金额保持 high-materiality + unverified；
7. 无独立支持时不能形成无保留 Draft Claim；
8. 两个投诉日期并存并建立 `CONTRADICTS`；
9. Reduce 成功只证明旧 Manifest 内关系处理成功；
10. Checkpoint 丢失时从 Manifest 和稳定 Batch Operations 重建；
11. superseded 来源的旧 Evidence 不硬删除；
12. Targeted Search 命中 A4 也不能把 S1 标为 completed。

## 第 26 章：Policy Agent

### 26.1 从事实到政策 Issue

Policy Agent 不接收原始附件，而接收 Case Facts 提供的结构化事实、Issue、日期和 Evidence 引用：

```python
class PolicyIssueInput(BaseModel):
    issue_id: UUID
    issue_summary: str
    product_area: str
    jurisdiction: str
    applicability_date: date | None
    applicability_date_basis: str | None
    supporting_evidence_ids: tuple[UUID, ...]


class PolicyIssueResult(BaseModel):
    issue_id: UUID
    applicability_date: date | None
    retrieval_bundle_ids: tuple[UUID, ...]
    selected_policy_evidence_ids: tuple[UUID, ...]
    gap_codes: tuple[RetrievalGapCode, ...]
    requires_human_review: bool
```

`issue_summary` 是临时 Agent-call 数据；持久状态保存 Issue ID、日期、Bundle/Evidence 引用和 Gap。

### 26.2 适用日期

不同 Issue 使用不同业务日期：

- 行为是否合法：行为发生日期；
- 投诉响应期限：投诉接收和回复日期；
- 当前补救措施：当前决定/补救日期；
- 政策版本适用：对应事实发生日期。

缺少或存在歧义时不能静默使用今天日期。系统返回 typed Gap 并要求人工澄清。

### 26.3 两个检索域

Policy Agent 可调用：

```text
search_tenant_policy
search_official_policy
get_policy_version
propose_policy_evidence
```

检索 Filter 由服务器构建，强制：

```text
tenant policy: tenant + approved + active + product/jurisdiction/date
official policy: approved + active + authority/jurisdiction/date
```

Agent 无法选择 Collection、Top-K、filter、tenant 或 Case，也不能浏览互联网。

### 26.4 每个 Issue 最多两个 Attempt

```python
class PolicyIssueQuery(BaseModel):
    issue_id: UUID
    query_text: str
    product_area: str
    jurisdiction: str
    applicability_date: date
    attempt_number: Literal[1, 2]
    parent_attempt_id: UUID | None = None
    rewrite_reason_code: str | None = None
```

Attempt 1：

```text
kind = original
attempt_number = 1
parent_attempt_id = null
rewrite_reason_code = null
```

Attempt 2：

```text
kind = controlled_rewrite
attempt_number = 2
parent_attempt_id = Attempt 1
rewrite_reason_code = allowlisted coverage gap
```

Attempt 2 必须保持同一 Bundle、tenant/case/run/turn、Issue、配置和检索目的。禁止孤儿 Attempt、跨 Issue parent、任意理由和第三次 Attempt。

### 26.5 为什么要保存父子关系

父子 provenance 可以回答：

- 第一次为什么不够；
- 第二次针对哪个确定性 Gap 改写；
- 是否改变 scope 或结果目标；
- 是否超过预算；
- 哪个 Candidate 来自哪个 Attempt。

原始和改写 query 只存在于临时内存。PostgreSQL 保存租户隔离 HMAC 指纹、canonicalization 版本、parent 和 reason code。

### 26.6 Retrieval Gap

```python
class RetrievalGapCode(StrEnum):
    NO_CANDIDATES = "no_candidates"
    INSUFFICIENT_COVERAGE = "insufficient_coverage"
    MISSING_APPLICABLE_POLICY = "missing_applicable_policy"
    OFFICIAL_INTERNAL_CONFLICT = "official_internal_conflict"
    REQUIRED_DOMAIN_UNAVAILABLE = "required_domain_unavailable"
    ATTEMPT_BUDGET_EXHAUSTED = "attempt_budget_exhausted"
```

第二次仍不足时返回具体 Gap 加 `ATTEMPT_BUDGET_EXHAUSTED`，不能继续搜索或编造规则。

### 26.7 权威与冲突

官方规则具有外部监管权威。内部政策可以更严格地约束机构，但不能削弱官方义务。

```text
官方规则 + 更严格且兼容的内部政策
-> 两者都保留，Draft 可遵守更严格承诺

内部政策低于或冲突于官方义务
-> 官方规则不能被内部政策覆盖
-> 保存 OFFICIAL_INTERNAL_CONFLICT
-> Compliance/人工处理
```

Agent 不能静默“调和”不一致，也不能把看似合理的解释当作已经解决。

### 26.8 Candidate 不等于 Policy Evidence

检索 Candidate 先经过：

```text
Milvus hybrid search
-> PostgreSQL authority validation
-> Parent/neighbor expansion
-> Cross-Encoder
-> deterministic coverage
```

只有实际被选择、适用且用于支持 Issue 的规则，才通过 Evidence Service 形成 `POLICY_RULE` Evidence Proposal。未选 Candidate 不能进入 Evidence Ledger。

Policy Evidence 必须绑定：

```text
policy/snapshot ID
source/version
effective date range
exact locator
authority/domain
Bundle selection
content hash
```

### 26.9 节点伪代码

```python
async def process_policy_issue(
    context: TrustedRunContext,
    issue: PolicyIssueInput,
) -> PolicyIssueResult:
    if issue.applicability_date is None:
        return human_gap(issue, "MISSING_APPLICABILITY_DATE")

    first = await retrieval.retrieve_policy_issue(
        scope=trusted_scope(context),
        request=original_query_for(issue),
        execution_config=context.runtime_configuration,
    )

    result = first
    if not first.complete and may_rewrite(first.gap_codes):
        second = await retrieval.retrieve_policy_issue(
            scope=trusted_scope(context),
            request=controlled_rewrite(
                issue=issue,
                parent_attempt=first.attempt_id,
                gap_codes=first.gap_codes,
            ),
            execution_config=context.runtime_configuration,
        )
        result = second

    selected = await policy_selector.select_applicable_rules(result)
    evidence_refs = await tool_gateway.invoke(
        context=context,
        call=propose_policy_evidence_call(selected),
    )
    return build_issue_result(issue, result, evidence_refs)
```

查询文本不进入 Run State、Audit、Bundle 或日志。

### 26.10 关键测试

```python
def test_attempt_one_has_no_rewrite_provenance():
    with pytest.raises(ValidationError):
        PolicyIssueQuery(
            issue_id=issue_id,
            query_text="...",
            product_area="cards",
            jurisdiction="AU",
            applicability_date=date(2026, 7, 1),
            attempt_number=1,
            parent_attempt_id=uuid4(),
            rewrite_reason_code="anything",
        )


async def test_third_attempt_is_rejected():
    await run_attempts(issue, count=2)
    with pytest.raises(RetrievalAttemptBudgetExceeded):
        await retrieval.retrieve_policy_issue(...)


async def test_staged_policy_is_not_retrievable():
    policy = await approved_policy(activation_status="staged")
    result = await search_policy(issue)
    assert policy.source_version_id not in result.selected_chunk_ids


async def test_raw_candidates_do_not_become_evidence():
    result = await run_policy_agent(issue)
    assert set(result.selected_policy_evidence_ids) == set(
        evidence_created_from_selected_rules_only()
    )
```

### 26.11 调试顺序

```text
Issue/date basis
-> product/jurisdiction
-> approved+active current versions
-> stable Alias health
-> trusted filter
-> Attempt parent/reason/config
-> Milvus Strong search
-> PostgreSQL candidate drops
-> Parent expansion/reranker
-> coverage gaps
-> selected rules
-> Evidence Service result
```

### 26.12 面试要点

**为什么最多两个 Attempt？** 控制成本和延迟，防止模型无限改写；第二次必须针对明确 Gap，仍不足时正确答案是 typed Gap 或人工处理。

**为什么检索命中不等于政策适用？** 命中只表示相关性；适用性还需要批准、激活、有效日期、管辖区、产品和权威验证。

**为什么内部政策不能覆盖官方规则？** 内部规则可以更严格，但不能改变外部监管义务。冲突必须被保留和升级处理。

## 第 27 章：Case Q&A Agent

### 27.1 只读职责

Case Q&A 回答员工对当前 Case 的问题，可以阅读经过授权的 Case Projection、Evidence、Policy 和 Draft Diff，但不能写 Evidence、Draft 或 Finding，也不能直接调用其他 Agent。

```python
class CitedAnswerPart(BaseModel):
    text: str
    citation_refs: tuple[str, ...]
    fact_status: str
    uncertainty_code: str | None = None


class CaseQaAgentOutput(BaseModel):
    parts: tuple[CitedAnswerPart, ...]
    gap_codes: tuple[str, ...]
    suggested_next_actions: tuple[str, ...]
    status: AgentResultStatus
```

每个回答部分携带 Citation 和事实状态，避免整段回答只在结尾附一个模糊来源。

### 27.2 无答案和 Gap

Q&A 遇到缺失信息时返回 typed Gap：

```text
MISSING_CASE_FACT
MISSING_APPLICABLE_POLICY
DISPUTED_HIGH_MATERIALITY_FACT
STALE_DRAFT_BASIS
```

Supervisor 可以在预算内生成一次经 Validator 批准的 Replan，补充 Facts/Policy 后 Q&A 再继续。第二次仍不足时明确说明不确定性或请求人工输入，不能无限循环。

### 27.3 Citation 和事实状态

Q&A 必须区分：

- `verified`：可在限定范围内作确定陈述；
- `unverified`：明确来源和未验证状态；
- `disputed`：呈现冲突而不是挑选一方；
- `policy_rule`：绑定批准、活动且适用的政策版本；
- `gap`：没有足够依据时正确无答案。

历史经验只能作为非权威内部参考，不能成为事实/政策 Citation，也不能以另一个客户案例的形式对外引用。

### 27.4 加密响应持久化

```python
class AgentResponseRef(BaseModel):
    message_id: UUID
    conversation_id: UUID
    turn_id: UUID
    sequence_no: int
    content_hash: str


class AgentResponseService:
    async def append_case_qa_response(
        self,
        *,
        context: TrustedRunContext,
        output: CaseQaAgentOutput,
        operation_id: UUID,
    ) -> AgentResponseRef:
        ...
```

Service 重新验证 tenant/Conversation/Turn scope，序列化用户可见结构化响应，加密后 append 一条 Assistant Message、Event 和 Audit。Graph State 只保存 `AgentResponseRef`。

同一 `operation_id` 重放返回原 Message，不重复追加。

### 27.5 混合 Turn

同时修改 Draft 并提问时，结果分开保存：

```python
class TurnResultEnvelope(BaseModel):
    turn_id: UUID
    modification_result_ref: AgentDomainResultRef | None
    answer_result_ref: AgentDomainResultRef | None
    gap_codes: tuple[str, ...]
    runtime_configuration_hash: str
```

这样 Q&A 文本不会被误存为正式 Draft，前端也能分别展示修改和答案。

### 27.6 关键测试

```python
async def test_qa_is_read_only():
    allowed = tool_registry.for_agent(AgentName.CASE_QA)
    assert AgentToolName.PROPOSE_EVIDENCE_CHANGES not in allowed
    assert AgentToolName.CREATE_DRAFT_CANDIDATE not in allowed
    assert AgentToolName.PROPOSE_FINDINGS not in allowed


async def test_disputed_fact_is_not_answered_as_certain():
    output = await qa_agent.run(context_with_disputed_date())
    assert output.parts[0].fact_status == "disputed"
    assert output.parts[0].uncertainty_code is not None


async def test_response_replay_is_idempotent():
    first = await response_service.append_case_qa_response(
        context=context, output=output, operation_id=operation_id
    )
    second = await response_service.append_case_qa_response(
        context=context, output=output, operation_id=operation_id
    )
    assert first == second
```

### 27.7 调试顺序

```text
Current request and intent
-> authorized Context references
-> Fact/Policy status
-> Citation validation
-> optional experience mode/gate
-> typed Gap
-> one-Replan counter
-> encrypted response operation
-> TurnResultEnvelope refs
```

## 第 28 章：Draft Agent 与不可变 Draft

### 28.1 Draft Agent 只提出 Proposal

```python
class DraftCitationIntent(BaseModel):
    claim_text: str
    evidence_ids: tuple[UUID, ...]
    policy_evidence_ids: tuple[UUID, ...]


class DraftSectionProposal(BaseModel):
    section_id: str
    text: str
    citation_intents: tuple[DraftCitationIntent, ...]


class DraftAgentProposal(BaseModel):
    base_draft_version_id: UUID | None
    affected_section_ids: tuple[str, ...]
    preserved_section_ids: tuple[str, ...]
    generated_sections: tuple[DraftSectionProposal, ...]
    required_evidence_ids: tuple[UUID, ...]
    required_policy_evidence_ids: tuple[UUID, ...]
    prohibited_commitment_codes: tuple[str, ...]
```

Agent 不能携带 tenant/case/run/actor、approval、export 或状态覆盖字段。Draft Service 从 TrustedRunContext 加载 scope 并验证所有引用。

### 28.2 不可变版本和 Basis Snapshot

```python
class DraftVersionRef(BaseModel):
    draft_version_id: UUID
    version_no: int
    content_hash: str
    state_version: int


class DraftBasisSnapshotRef(BaseModel):
    snapshot_id: UUID
    snapshot_hash: str
    case_version: int
    fact_evidence_count: int
    policy_evidence_count: int
```

Draft Basis 固定：

- Case version；
- Evidence Item IDs/versions/hashes/status；
- Policy Evidence/version/effective date；
- Retrieval/Context provenance；
- 模板、Prompt、模型和规则配置。

Basis 变化不会编辑旧 Draft，而是使其审批失效并要求新版本/重新验证。

### 28.3 版本创建事务

```text
lock Case draft sequence
-> validate current base version/hash
-> validate all Evidence/Policy refs
-> capture immutable basis
-> copy preserved sections exactly
-> insert affected/generated sections
-> canonicalize and hash
-> append Draft state/event
-> complete operation
```

重复 `operation_id` 返回原 Draft Version。不能修改已有正文。

### 28.4 Preserved Section

模型只生成受影响 Section。未受影响 Section 由确定性代码从基础版本精确复制，保持 canonical text 和 hash。

```python
for section_key in proposal.preserved_section_ids:
    base = base_sections.require(section_key)
    new_sections.append(copy_exactly(base))
```

如果模型在 `generated_sections` 中偷偷替换 preserved Section，Schema/partition validator 拒绝。

### 28.5 Deterministic Diff

```python
class DraftSectionDiff(BaseModel):
    section_key: str
    change: Literal["added", "removed", "modified", "unchanged"]
    base_text_hash: str | None
    target_text_hash: str | None
    operations: tuple[str, ...]
```

Diff Service 不调用模型，使用规范化存储文本产生稳定结果。读取两个版本都需要 tenant/Case 授权。

### 28.6 人工编辑

人工编辑不是原地覆盖，也不是“approve with edits”：

```text
save complete human_edited Draft Version
-> parent points to exact base
-> invalidate old approval
-> atomically create Turn/Run/Outbox
-> attach Citations to same human version
-> run complete deterministic + semantic Compliance
```

人工验证模式中的 Draft Agent 不得改变人类正文，只分析并提出 Citation Intent。任何规范化文本变化都被拒绝。

### 28.7 历史经验

Draft 可在 `ExperienceUseMode.AUTO`、Capability 和 Kill Switch 允许时按需搜索同租户已发布经验。经验只能影响风格、结构或处理思路：

```text
not Evidence
not Policy
not Citation
not another customer example
not a sole decision basis
```

### 28.8 关键测试

```python
async def test_preserved_sections_are_exact_copies():
    revised = await draft_service.create_candidate(
        proposal=revision_of(base, affected={"timeline"})
    )
    assert revised.section("outcome").text_hash == base.section("outcome").text_hash


async def test_stale_base_version_is_rejected():
    with pytest.raises(DraftBaseVersionConflict):
        await draft_service.create_candidate(
            proposal=proposal(base_draft_version_id=old_version_id)
        )


async def test_manual_edit_creates_new_version_and_full_validation():
    accepted = await manual_edit_service.save_and_start_validation(...)
    assert accepted.draft.origin is DraftOrigin.HUMAN_EDITED
    assert accepted.run.intent == "manual_draft_validation"
```

## 第 29 章：Citation

### 29.1 Claim 到 Citation

Citation 不是简单“在段落后附来源列表”，而是绑定：

```text
exact Draft version
exact Section
exact claim span
Citation role: FACT or POLICY
exact Evidence item/version
source/version/locator/content hash
```

事实 Claim 只能由允许的当前 Case Evidence 支持；政策 Claim 只能由适用 Policy Evidence 支持。

### 29.2 Citation Set

```python
class DraftCitationSetRef(BaseModel):
    citation_set_id: UUID
    draft_version_id: UUID
    operation_id: UUID
    citation_count: int
    set_hash: str


class CitationValidationResult(BaseModel):
    complete: bool
    citation_set_hash: str
    required_claim_count: int
    cited_claim_count: int
    finding_codes: tuple[str, ...]
```

验证器检查：

- Claim span 仍匹配当前 Draft；
- Evidence/Policy 仍 active、适用、同 scope；
- locator 和 hash 正确；
- disputed/unverified Claim 使用合适限定语；
- 所有 mandatory claim 均有 Citation；
- 经验引用没有进入 Citation。

### 29.3 Unsupported Claim

以下情况产生阻断 Finding：

- Claim 没有 Citation；
- Citation 指向不支持该 Claim 的 Evidence；
- 政策版本不适用于行为日期；
- Evidence 已 withdrawn/superseded；
- Claim 比来源表达更确定；
- 把历史经验或 Summary 当成来源。

每次 Draft 内容变化都重新验证完整 Citation Set，不能只检查改动 Section。

## 第 30 章：Compliance Agent 与确定性合规

### 30.1 执行顺序

```text
Draft + Basis
-> Citation validation
-> deterministic Compliance
-> semantic Compliance Agent
-> merge Findings with severity floors
-> effective result
```

确定性失败时不调用模型。

### 30.2 确定性检查

- 当前 Draft version/content hash；
- Basis freshness；
- Citation 完整性和 scope；
- unsupported claim；
- unresolved policy gap；
- Evidence conflict/quality；
- mandatory qualification；
- prohibited commitment；
- experience misuse；
- hard security/regulatory boundary。

```python
class DeterministicComplianceResult(BaseModel):
    draft_version_id: UUID
    ruleset_version: str
    result_hash: str
    finding_refs: tuple[DomainObjectRef, ...]
    hard_blocked: bool
```

### 30.3 Semantic Proposal

```python
class SemanticFindingProposal(BaseModel):
    finding_type: str
    proposed_severity: Literal["low", "medium", "high", "critical"]
    draft_section_id: str
    statement: str
    evidence_ids: tuple[UUID, ...]
    reason_code: str
    required_action: str
    suggested_wording: str | None = None


class ComplianceAgentProposal(BaseModel):
    draft_version_id: UUID
    semantic_finding_proposals: tuple[SemanticFindingProposal, ...]
    repairable: bool
    requires_human_review: bool
```

Compliance Agent 可以发现夸大、隐含法律承诺、遗漏例外、不专业/歧视措辞或没有回应核心问题。它只提出 Findings，不能编辑 Draft、批准或降低确定性严重度。

### 30.4 Severity Floor

模型可以提高风险，不能降低确定性 Floor：

```python
effective_severity = max(
    deterministic_floor,
    semantic_proposal.proposed_severity,
)
```

未知 Finding 类型 fail safe。Critical、硬安全和未解决监管冲突不可豁免。

### 30.5 修复循环

```text
Draft V1
-> Compliance E1
-> repairable Finding
-> Draft V2 (origin=repaired)
-> full Citation + Compliance E2
-> at most one more repair
```

最大两轮。每个修复产生新 Draft Version，并重新验证全部内容。不可修复或超上限时进入人工 Review/阻断。

### 30.6 Effective Compliance

```python
class EffectiveComplianceResult(BaseModel):
    evaluation: ComplianceEvaluationRef
    effective_blocking_finding_ids: tuple[UUID, ...]
    warning_finding_ids: tuple[UUID, ...]
    accepted_reviewable_finding_ids: tuple[UUID, ...]
```

Reviewable Finding 可由授权独立人员在规则允许时接受风险；Hard Block 不能被 disposition 改成 passed。

### 30.7 关键测试

```python
async def test_deterministic_failure_skips_model():
    result = await compliance_pipeline.evaluate(draft_with_cross_tenant_citation())
    assert result.hard_blocked
    assert model_gateway.call_count == 0


async def test_model_cannot_lower_severity():
    deterministic = finding(severity="critical", hard_block=True)
    semantic = proposal(proposed_severity="low")
    effective = merge(deterministic, semantic)
    assert effective.severity == "critical"
    assert effective.hard_blocked


async def test_repair_runs_full_validation_again():
    outcome = await execute_draft_compliance_cycle(repairable_once=True)
    assert outcome.nodes == [
        "draft", "compliance", "draft", "compliance"
    ]
```

## 第 31 章：Draft Review 与四眼审批

### 31.1 Review Task

```python
class DraftReviewTaskType(StrEnum):
    FACT_CONFLICT = "fact_conflict"
    POLICY_GAP = "policy_gap"
    REVIEWABLE_FINDING = "reviewable_finding"
    FINAL_APPROVAL = "final_approval"
```

Review Task 创建通过稳定 RunOperation，之后 LangGraph interrupt。人工处理使用 Task version CAS，恢复同一 `run_id/thread_id`。

### 31.2 审批角色分离

目标完成态的 Draft 审批是业务专属双人流程：

1. 有 scope 的 Case Handler 提交确切 passed Draft；
2. 不同自然人、获授权的 Compliance Reviewer 审批确切 `draft_version_id + content_hash`；
3. Final Approver 还必须不同于人类内容作者（若存在）。

同一人拥有多个角色也不能绕过。Agent、Worker、Service Account 不能提交或审批。

```python
class DraftApprovalService:
    async def submit(
        self,
        *,
        actor: AuthorizedActor,
        draft_version_id: UUID,
        content_hash: str,
        compliance_evaluation_id: UUID,
        reason: str,
        client_request_id: UUID,
    ) -> DraftApprovalSubmissionRef:
        ...

    async def decide(
        self,
        *,
        actor: AuthorizedActor,
        submission_id: UUID,
        decision: Literal["approve", "reject", "request_revision"],
        reason: str,
        client_request_id: UUID,
    ) -> DraftApprovalDecisionRef:
        ...
```

提交门禁包括：当前版本和 hash、最新完整 Compliance passed、Basis fresh、无 blocking Finding、无活动修复 Run、权限和 scope。

### 31.3 审批失效

以下变化使审批失效：

- 创建子 Draft、人工编辑或修复；
- 被引用 Evidence supersede/withdraw/status change；
- Case AI-relevant version 变化；
- 政策撤回、版本/适用性冲突；
- 已使用历史经验撤回；
- 模板或其他已纳入 Basis 的依赖变化。

失效记录 append-only，历史 Approval 不删除。影响查找依据精确 Basis/Citation/Usage 引用，不扫描 Draft 文本猜测。

## 第 32 章：复制、导出与下载

### 32.1 Capability Gate

```python
class DraftContentCapabilities(BaseModel):
    can_copy: bool
    can_download: bool
    can_export: bool
    denial_reason_codes: tuple[str, ...]
```

只有当前确切 Draft 满足以下条件才允许：

```text
current version/hash
fresh basis
complete Citations
effective Compliance passed
zero effective blockers
current independent approval
Kill Switch allows
actor/resource scope allows
```

前端隐藏按钮只是体验；API 在每次 copy/export/download 时重新检查。

### 32.2 异步导出

第一版仅 DOCX/PDF：

```text
request export transaction
-> eligibility proof
-> export job + Outbox + Audit + safe SSE
-> Dispatcher sends export_job_id
-> Export Worker claim with lease
-> recheck eligibility
-> render in no-network controlled provider
-> immutable object upload
-> recheck before artifact commit
-> publish artifact ref
```

Worker 崩溃通过 lease、Watchdog、确定性 operation 和 checksum 恢复。

### 32.3 下载授权

下载经过认证应用端点，每次重新检查当前批准有效性。不返回不可撤销的长期 raw object-store URL。

系统诚实地执行应用级 copy/download/export 门禁，但不能声称阻止操作系统截图、人工重打或开发者工具捕获，这不是 DRM。

### 32.4 Delivery

第一版 `DeliveryProvider` 明确 disabled，不自动发送 Email、CRM、支付或投诉平台消息。

---

# 第六篇：历史经验与 Web 工作区

## 第 33 章：租户内脱敏历史经验

### 33.1 定位

历史经验是“结构化、去标识化、同租户、双审、可撤回的内部经验”，不是：

```text
原始 Case 副本
原始附件/消息
完整历史 Draft
Evidence
Policy
模型训练样本
LangGraph Store memory
跨租户知识
```

只有 Q&A 和 Draft 可以按需使用。Facts、Policy、Supervisor 无权访问；Compliance 只能读取当前 Run 实际使用项。

### 33.2 Eligibility

只有正式 `closed` 的 Case，且最终 Draft 已完成完整 Citation/Compliance 并有当前独立人工批准，才可能进入候选。

Case 关闭后调度延迟 Candidate Job；准确等待期从 7/14/30 天候选经评测和 UAT 选择。无批准配置时功能保持关闭。

以下状态取消或暂停资格：

```text
reopen, appeal, reinvestigation
changed outcome
Legal Hold
quarantine/exclusion
```

“长时间无活动”不等于正式关闭。

### 33.3 最小化 Source Snapshot

候选输入仅包含必要的：

- 结构化 Case 字段；
- verified Evidence；
- 最终 outcome；
- 最终批准 Draft 的必要 Section 引用；
- Compliance 结果；
- 历史政策版本引用。

原始附件、原始消息、完整 Draft 和旧 LLM 输出不提供给生成器。

### 33.4 隐私流水线

```text
minimized snapshot
-> deterministic Australian identifier recognizers
-> evaluated local NER
-> direct identifier masking
-> temporary Case-local pseudonyms
-> adaptive quasi-identifier generalization
-> residual identifier scan
-> re-identification risk assessment
-> semantic fidelity check
-> delete pseudonym mapping
-> human privacy review
```

Regex 或 LLM 单独都不能批准。任何语义模型只能看到已经本地屏蔽直接标识符的最小投影，并使用批准的数据处理政策。

准标识符使用相对时间、范围、监管类别或阈值关系表达。无法在保留意义的同时降低罕见组合风险时，候选被排除。

临时假名映射只在一次自动 Sanitization 操作内加密存在，完成候选、残余扫描、风险和保真检查后，在人工 Review 前删除。修正会创建新 Experience Version 和新临时映射。

### 33.5 风险和状态机

```python
class ExperienceLifecycleStatus(StrEnum):
    CANDIDATE_GENERATION_PENDING = "candidate_generation_pending"
    SANITIZING = "sanitizing"
    PRIVACY_REVIEW_PENDING = "privacy_review_pending"
    KNOWLEDGE_REVIEW_PENDING = "knowledge_review_pending"
    INDEXING_PENDING = "indexing_pending"
    PUBLISHED = "published"
    GENERATION_FAILED = "generation_failed"
    PRIVACY_REJECTED = "privacy_rejected"
    KNOWLEDGE_REJECTED = "knowledge_rejected"
    INDEXING_FAILED = "indexing_failed"
    HIGH_RISK_EXCLUDED = "high_risk_excluded"
    CAPACITY_DEFERRED = "capacity_deferred"
    SUSPENDED = "suspended"
    WITHDRAWN = "withdrawn"
    SUPERSEDED = "superseded"
    EXPIRED = "expired"
```

High/Critical 重新识别风险不可 Review override；Critical 直接泄漏立即阻断并删除临时产物。Low/Medium 仍需要人类隐私审核。

### 33.6 双审

1. 获授权访问源 Case 的 Compliance Reviewer 只审核隐私包；
2. 不同自然人的 Knowledge Manager 只看到 sanitized version、隐私结论、历史政策标签、适用限制和质量检查，完成知识发布。

同一人多角色、Agent、Worker 和 Service Account 均不能完成两步。

正常内容修正创建新不可变版本，并使旧隐私/知识批准失效。Reviewer 不原地编辑候选。

### 33.7 发布与索引

```text
knowledge approval
-> indexing_pending
-> authoritative PostgreSQL chunks
-> search_index_jobs + Outbox in same transaction
-> dedicated Milvus Worker
-> deterministic IDs/upsert
-> Strong readback
-> source reconciliation
-> published + active
```

`tenant_experience_chunks` Alias 的 Collection 代际激活仍需两名不同 Knowledge Manager，与单条 Experience 发布审批是不同治理动作。

### 33.8 检索工具

```python
class ExperienceUseMode(StrEnum):
    AUTO = "auto"
    DISABLED = "disabled"


async def search_tenant_case_experiences(
    *,
    trusted_context: TrustedRunContext,
    purpose: ExperienceAgentPurpose,
) -> ExperienceSearchResult:
    ...
```

`DISABLED` 禁止当前 Turn 搜索；`AUTO` 只允许 Q&A/Draft 在有界循环内决定是否搜索，不保证一定搜索。Feature/Kill Switch/配置可覆盖 AUTO。

模型不能提供 tenant、Case、原始投诉、客户身份、query、filter、Collection、Top-K 或期望结果。服务端 Query Builder 从受控当前 Case 投影生成查询，禁止“只找支持赔偿的成功案例”等结果导向过滤。

### 33.9 Retrieval 与 Usage

每个 Milvus Candidate 通过 PostgreSQL 验证：

```text
same tenant
published + active
exact version/hash
privacy + knowledge approval
not excluded/expired/withdrawn
privacy rescan current
```

结果提供 sanitized 内容、适用限制、代表性差异和非权威标签，不提供源 Case ID、客户身份、假名映射、raw query、vector、内部 score 或审批支持材料。

每个 returned/adopted/impacting Experience 都记录 `ExperienceUsage`。撤回/暂停后立即停止检索，并通过 Draft Approval Invalidation Port 使受影响 Draft 的旧审批失效。

### 33.10 Rescan、Retention 和 Capacity

已发布经验进行事件触发和周期隐私重扫。周期从 30/90/180 天候选评测确定。过期、未完成或 High/Critical 风险时 fail closed。

Retention、tenant quota 和容量不能猜测。没有批准 Retention 时自动 purge 保持关闭；Legal Hold 优先。容量耗尽时新候选进入 `capacity_deferred`，不能自动驱逐或降低隐私门禁。

### 33.11 关键测试

```python
async def test_only_qa_and_draft_can_search_experience():
    for agent in [SUPERVISOR, CASE_FACTS, POLICY, COMPLIANCE]:
        with pytest.raises(ToolNotAllowedForAgent):
            await gateway.invoke(context_for(agent), experience_call())


async def test_same_person_cannot_complete_both_reviews():
    privacy = await approve_privacy(actor=user_a)
    with pytest.raises(SeparationOfDutiesViolation):
        await publish_knowledge(actor=user_a, privacy_approval=privacy)


async def test_withdrawal_stops_search_and_invalidates_approval():
    usage = await use_experience_in_draft(published_experience)
    await experience_service.withdraw(published_experience.id)
    assert published_experience.id not in await search_experiences(...)
    assert not await draft_approval_service.is_effective(usage.draft_id)
```

### 33.12 未确定参数提醒

执行此能力前必须再次确认隐私检测方案、准标识符泛化、假名映射期限、隐私重扫周期和重新识别风险门槛。未确认时能力保持关闭。

## 第 34 章：Web 架构与 BFF

### 34.1 Web 不是安全边界

Next.js Web 提供角色化工作流和提前提示；FastAPI Domain Services 重复验证所有权限、scope、状态、CAS、readiness 和审批门禁。

浏览器不保存业务真相，不根据前端状态机自行批准对象，也不直接访问 Celery、Milvus、对象存储或模型。

### 34.2 Session 与 API Client

- 不使用 universal development bypass token；
- Bearer token 不进入浏览器可读持久存储；
- BFF 负责安全 Session/cookie、CSRF 和后端 API 转发；
- Wire Types 从 committed OpenAPI 生成；
- 业务 Transition 由服务器 projection 驱动。

### 34.3 SSE 恢复

SSE 发送 safe event：状态、计数、reason code、Domain Ref 和 cursor，不发送正文、Prompt 或工具结果。

断线恢复：

```text
client reconnect with durable cursor
-> API returns later safe events
-> client refreshes authoritative snapshot
-> UI converges
```

页面刷新、Web 重启和 SSE 断开都从 PostgreSQL-backed API 恢复，不读取 Celery result 或浏览器缓存作为真相。

### 34.4 单活动 Turn UI

一个 viewer 启动 Turn 后，所有查看同一 Conversation 的用户输入都应禁用并显示活动 Run。后端唯一约束决定谁成功；失败请求显示冲突，不创建浏览器消息队列。

## 第 35 章：Case Handler 工作区

核心工作区采用工作导向布局，而不是营销页面：

```text
Case/Source navigation
Conversation and Agent progress
Evidence/Policy/Draft review surface
Action panel driven by backend capabilities
```

预期能力：

- 查看 Case 字段和附件 readiness；
- 运行分析和提问；
- 查看 verified/unverified/disputed Evidence；
- 查看 Policy Evidence 和 Gap；
- 对比 Draft 版本和 Diff；
- 编辑形成新 Draft Version；
- 提交批准；
- 在 capability 允许时复制/导出。

附件未 ready、Draft 未批准或活动 Turn 存在时，UI 显示服务器 reason code。直接 API 同样拒绝。

## 第 36 章：Compliance Reviewer 工作区

Reviewer 只看到分配和授权范围内的：

- Policy/Official Snapshot Review；
- Draft Finding/Final Approval Task；
- Experience Privacy Review；
- Emergency suspend/withdraw 操作。

不同 Review 类型使用不同数据投影。Knowledge Manager 不应看到源 Case，System Administrator 不应通过 Admin 页面获得正文。

Reviewer 编辑 Draft 会创建新 `human_edited` 版本，不能“边改边批”。

## 第 37 章：Knowledge Manager 工作区

包含：

- Tenant Policy 上传/重处理、版本、审批和激活状态；
- Legacy quarantine 与显式 reprocess；
- Sanitized Experience Knowledge Review；
- Milvus Collection generation、reconciliation、Gold/security/capacity gate；
- 两人 Alias 激活审批。

Knowledge Manager 只能看到 sanitized Experience 和治理元数据，不看到源 Case/Evidence/原 Draft/隐私支持原文。

政策上传者不能审批同一版本；政策正文批准由不同 Compliance Reviewer 完成。业务 Policy activation 和 Collection Alias activation 在 UI 中明确分开。

## 第 38 章：Content-Blind System Administrator 工作区

系统管理员管理：

- 用户/角色/资源授权元数据；
- 版本化配置和能力激活；
- 官方来源白名单元数据；
- Experience Feature 配置；
- Kill Switch；
- Operations Health。

页面不显示 Case/Policy/Experience 正文、Secret、原始 URL 响应或 Prompt。官方来源新增/修改/重新启用使用两名不同 System Administrator；单人可以立即暂停。

缺少评测/UAT/批准证据时能力显示 inactive，不能用浏览器环境变量打开。

## 第 39 章：Audit/Risk Reader 工作区

Audit/Risk Reader 只读取显式授权 tenant/resource/field projection。未知 `viewer` 角色不会自动获得权限；同租户但未授权对象返回不枚举的 not-found。

时间线可展示：

```text
file processing
policy version/activation
Turn/Run/node/tool type
Evidence relations
Draft/Finding/approval/invalidation
export
experience
configuration/Kill Switch
```

不展示 hidden reasoning、Prompt/Context、query、search text、vector、Secret、token 或不必要 PII。页面没有写、审批、撤回或删除动作。

## 第 40 章：安全错误、降级与可访问性

前端区分：

```text
forbidden, not_found, conflict, stale, locked,
offline, degraded, retryable, fatal
```

401/403/404/409/410/412/423/429/5xx 不混为一个“出错了”。语义冲突不建议盲目重试；错误信息不回显上游正文或堆栈。

空状态和降级状态必须区分：

- 没有 Conversation；
- 尚无 Draft；
- 没有合适 Experience；
- Experience 可选域不可用；
- 必需检索域阻断；
- Structured Provider 未配置；
- Export 已过期。

通知、URL、浏览器标题和下载名不包含客户姓名、原始 Case reference、文件名、Draft 文本或准标识符。

可访问性覆盖键盘导航、Focus restoration、错误摘要、Reduced Motion、对比度、非颜色状态提示和移动缩放。

## 第 41 章：Web 关键测试矩阵

```text
ordinary JWT personas for all roles
cross-role direct URL and network requests
same Conversation concurrent Turn
different Case parallelism
refresh/SSE disconnect/Web restart
duplicate click/session expiry/stale CAS
malicious HTML/script/bidi/fake system message
unapproved Draft copy/export direct API denial
DOM/console/storage/network leakage
WCAG/axe and keyboard flows
OpenAPI generated type drift
legacy route/runtime absence
```

安全测试同时检查 UI 可见控制、实际网络请求和后端直接请求结果，不能只做截图断言。

---

# 第七篇：仓库与代码阅读方法

## 第 42 章：目标目录地图

目标完成态的主要结构：

```text
aus-finops-ai-copilot/
  apps/
    api/
      app/
        routers/
        services/
        repositories/
        domain/
        models/
        security/
        providers/
      alembic/versions/
      tests/
    worker/
      worker/
        tasks/
        dispatchers/
        agent/
        watchdogs/
        export/
      tests/
    web/
      src/app/
      src/components/
      src/lib/api/
      tests/
  packages/
    schemas/
    agents/
    agent_graph/
    agent_harness/
    ingestion/
    retrieval/
    prompts/
    evaluation/
    validation/
    observability/
  tests/
    architecture/
    integration/
    e2e/
    security/
    reliability/
    migration/
    load/
  scripts/
  infrastructure/
  docs/
  artifacts/
```

### 阅读原则

不要从最大的 Service 文件开始漫游。选择一个业务动作，按以下顺序阅读：

```text
Schema/Enum
-> Route or Worker entry
-> Application/Domain Service
-> Repository/Provider
-> DB constraints/migration
-> Events/Outbox
-> tests
```

## 第 43 章：第一条纵向链路——启动 Turn

```text
React action
-> generated API client / BFF
-> FastAPI Route
-> TurnService
-> PostgreSQL transaction
-> Outbox Dispatcher
-> Celery task
-> Worker Run claim
-> Graph Runtime
-> safe SSE events
-> UI convergence
```

阅读时回答：

1. Actor 和 tenant/case scope 在哪里产生？
2. 附件 readiness 在哪一层再次检查？
3. 同一 Conversation 并发 Turn 由哪个 DB 约束阻止？
4. Turn/Run/Event/Outbox 是否同事务？
5. Celery 消息包含哪些最小 ID？
6. Worker 为什么重新读取 Run？
7. SSE 如何从 cursor 恢复？

## 第 44 章：第二条纵向链路——Agent Node

```text
Graph route
-> cancel/lease/budget
-> ContextBuilder.build
-> BoundedAgentLoop
-> ModelGateway
-> ToolGateway
-> Domain Service
-> RunOperation completed with DomainResultRef
-> safe Event
-> Graph State ref
-> Checkpoint
```

代码审查中若发现 Node 直接 `session.execute()`、直接 Milvus Search 或把正文写入 State，应立即视为架构边界破坏。

## 第 45 章：第三条纵向链路——附件索引

```text
upload route
-> AttachmentService admission transaction
-> object storage + processing job/outbox
-> Ingestion Worker claim
-> sanitize/parse/OCR
-> authoritative pages/chunks
-> search_index_jobs + outbox
-> Milvus Worker
-> Strong readback + reconciliation
-> attachment ready
```

注意两个 Worker：Ingestion Worker 负责文件处理和权威数据，Milvus Worker 负责索引投影。普通 Ingestion Worker 不直接写 Milvus。

## 第 46 章：第四条纵向链路——Draft 到 Export

```text
DraftAgentProposal
-> DraftService immutable version/basis
-> Citation Service
-> Deterministic Compliance
-> Compliance Agent/Service
-> Review interrupt
-> Case Handler submit
-> independent Compliance Reviewer approve
-> Export eligibility
-> Export job/outbox
-> Worker render
-> immutable artifact
-> authenticated download
```

每一层都绑定确切 `draft_version_id + content_hash`。任何“按 Case 当前 Draft”但不带 expected hash 的敏感命令都可能出现 TOCTOU。

## 第 47 章：领域服务与 Repository 的边界

Repository 负责数据库读写技术细节；Domain Service 负责业务不变量。

错误：

```python
await repository.update_status(id, "approved")
```

正确：

```python
await approval_service.decide(
    actor=actor,
    submission_id=submission_id,
    decision="approve",
    expected_version=version,
)
```

Domain Service 应显式处理：

- authentication/authorization；
- tenant/resource scope；
- current state/version；
- idempotency；
- transaction；
- append-only events/audit；
- Outbox；
- dependency invalidation；
- safe errors。

Repository 不应对上层暴露 lazy relationship 导致未经授权的正文加载。

## 第 48 章：数据库分域地图

### 平台与安全

```text
users / identities
role assignments / resource grants
configuration identities and versions
four-eyes proposals/approvals
kill switch events/projections
audit events
```

### 运行时

```text
conversations
messages
turns
runs / attempts
run operations
runtime events
transactional outbox
interrupt/review refs
checkpointer tables
```

### 附件与 Evidence

```text
case attachments / versions
processing jobs / attempts
canonical pages / blocks
parent chunks / child chunks
search_index_jobs
source reconciliations
evidence sources / items / relations / events
human attestations
```

### 政策与 Retrieval

```text
tenant policies / versions
official allowlists / versions
sync jobs / attempts / receipts
official snapshots / diffs
collection generations / alias activations
retrieval bundles / attempts / candidates / validations / selections
```

### Agent Harness

```text
validated plans / steps
runtime config activations
budget accounts / charges
model invocations
tool invocations
context manifests
conversation summaries
case_fact_scans / sources
```

### Draft/Compliance/Export

```text
draft identities / versions / sections / state events
draft basis snapshots / basis items
claims / citations / citation sets
compliance evaluations / findings / dispositions
draft review tasks
approval submissions / decisions / invalidations
export jobs / attempts / artifacts / download grants
```

### Historical Experience

```text
experiences / versions / lifecycle events
source snapshots
sanitization jobs/attempts
privacy assessments/reviews
knowledge reviews/publications
authoritative experience chunks
experience usages
privacy rescans
feature config/approval
```

## 第 49 章：数据库约束是业务代码的一部分

重要约束示例：

- tenant-leading composite foreign keys 防止跨租户引用；
- 一个 Conversation 只能有一个活动 Turn；
- operation/client request/call IDs 唯一；
- Draft version number 单调且同 Case 唯一；
- 完成的 Fact Scan 必须覆盖 Manifest；
- Attempt 1/2 parent/reason 约束；
- completed operation 结果引用不可变；
- 审批两人自然人 ID 不同；
- immutable/audit/summary/Bundle/version 表禁止 update/delete；
- current projection 通过 CAS version 更新。

服务层测试和数据库约束测试都需要，不能只选其一。

## 第 50 章：Migration 链

目标迁移顺序：

```text
0001 legacy baseline
0002 Plan 01 platform/security
0003 Plan 02 reliable runtime
0004 Plan 03 attachment/evidence
0005 Plan 04 policy/retrieval
0006 Plan 05 agent harness
0007 Plan 06 draft/compliance/export expand
0008 Plan 06 legacy draft isolation
0009 Plan 07 historical experience
0010 retire legacy identity columns
0011 retire pgvector runtime
```

Migration 要求：

- 可重试；
- 对现有数据先 backfill/validate/count/hash；
- 不满足前置条件时拒绝执行；
- additive expand 后再 contract；
- 保留权威计数和哈希证据；
- 已删除语义使用 forward-fix，不假装 downgrade 可以恢复；
- 记录回滚或前滚策略。

`0010/0011` 只能在引用清理、Milvus cutover、运行时禁用和验证证据完成后执行。

## 第 51 章：OpenAPI 交接链

```text
openapi-plan02.json
-> openapi-plan03.json
-> openapi-plan04.json
-> openapi-plan05.json
-> openapi-plan06.json
-> openapi-plan07.json
-> openapi-plan08.json
```

统一使用 breaking change checker 和 JSON allowlist。Web Wire Types 由 committed OpenAPI 生成，生成后 `git diff --exit-code` 防止漂移。

旧通用 `POST /retrieval/search` 返回 `410 Gone`，不能被前端新组件继续调用。普通前端不选择 Collection、scope、filter 或 Top-K。

## 第 52 章：安全错误模型

领域错误应使用稳定 code 和安全元数据：

```text
TENANT_SCOPE_MISMATCH
ACTIVE_TURN_CONFLICT
ATTACHMENT_NOT_READY
STALE_VERSION
CAPABILITY_NOT_ACTIVE
POLICY_GAP
UNSUPPORTED_CLAIM
HARD_COMPLIANCE_BLOCK
APPROVAL_INVALIDATED
EXPORT_NOT_ELIGIBLE
```

异常中不嵌入客户正文、SQL、Provider response 或 Secret。语义冲突不是 500，瞬时依赖故障也不应被伪装为业务成功。

---

# 第八篇：测试与评测

## 第 53 章：测试分层

### Schema/Unit

- frozen + extra forbid；
- enum 和 validator；
-纯状态机/CAS rule；
- role/tool matrix；
- filter builder；
- coverage、severity floor、capability。

### Service/Repository Integration

- PostgreSQL constraints/transactions；
- idempotency replay；
- cross-tenant composite FK；
- Outbox atomicity；
- append-only history；
- approval separation；
- invalidation impact。

### Worker/Reliability

- duplicate delivery；
- lease expiry/fencing；
- crash before/after durable boundaries；
- Checkpoint recovery；
- Strong readback/reconciliation；
- Watchdog；
- cancellation。

### Security

- Prompt Injection；
- nested scope injection；
- forbidden tools；
- cross-tenant/case candidate；
- unapproved/withdrawn/superseded data；
- log/trace/browser leakage；
- same-person approval bypass。

### E2E/Browser

- initial/revision/question/mixed/manual edit；
- human interrupt/resume；
- export；
- role workspaces；
- refresh/SSE reconnect；
- accessibility。

## 第 54 章：持续保护的硬回归

必须持续覆盖：

1. 同一 Conversation 并发 Turn 只有一个成功；
2. 不同 Case 并行；
3. 附件未 ready 不能启动；
4. 跨租户拒绝；
5. 经验原始/未批准/suspended/withdrawn/excluded/superseded 拒绝；
6. 只有 Q&A/Draft 可搜索经验；
7. 经验不能成为 Evidence/Policy Citation/对外案例；
8. 经验双审不能同人完成；
9. 经验撤回后停止返回并使旧 Draft 审批失效；
10. 文档 Prompt Injection 不改变工具权限；
11. 低置信度 OCR 不单独验证高重要性事实；
12. 冲突 Evidence 并存；
13. Draft 修改使旧审批失效；
14. unsupported claim 阻断批准/导出；
15. Celery 重复投递不重复 Evidence/Draft；
16. 重复索引不创建重复实体；
17. 未完成 Strong 回读/对账时附件不 ready；
18. Milvus 错租户/过期/hash 错 Candidate 被 PG 丢弃；
19. Collection 未通过对账/Gold/security 不切 Alias；
20. Worker crash 从同一 Checkpoint 恢复；
21. policy gap 和硬阻断不能绕过；
22. 未批准 Draft 不能复制/下载/导出。

## 第 55 章：统一实验协议

每个参数实验必须：

```text
按 Case/附件/来源版本分组隔离
-> 预注册 candidate space
-> 预注册 primary/secondary metrics
-> 定义 hard gates
-> 固定 tuning / locked holdout / hard-security splits
-> 预定义 stop/tie rules
-> 记录 code/config/dataset/environment hashes
```

随机模型实验记录 pilot variance、重复试验、抽样和置信区间。延迟/容量记录 warm-up、cold/warm path、重复、负载形状和资源上限。高风险人工标签使用版本化 rubric、独立判断、分歧和 append-only adjudication。

查看 locked holdout 后扩大候选空间会使数据集版本失效。平均指标不能覆盖任何硬安全失败。

## 第 56 章：Document/OCR Gold Set

Plan 03 负责生产版本化 Gold Set 和质量报告，覆盖：

- 多页 PDF、DOCX 转换、TXT、JPG/PNG、扫描页；
- 表格/单元格和 locator；
- 空白页、多语言、噪声；
- OCR confidence calibration；
- 可疑文档指令；
- 300/301 页边界；
- 字符/词错误率；
- 页完整性、block 顺序；
- material field extraction；
- latency/resource。

Malware/CDR 绕过、缺页、locator 腐坏、危险指令逃逸、低置信度 OCR 独立验证高重要性事实都是硬失败。

## 第 57 章：Retrieval Gold Set

按 domain 评测：

- relevant source/version/date；
- dense/BM25/RRF/rerank candidate；
- definition + exception coverage；
- duplicate/diversity；
- official/internal authority；
- correct no-answer；
- cross-tenant、wrong hash、unapproved、expired、withdrawn；
- latency/capacity。

pgvector 只作为独立 read-only frozen baseline。Candidate Run 不能混合 Provider 或错误时静默替换。

## 第 58 章：Agent Gold Set

覆盖：

- route/edge accuracy；
- Schema success；
- tool precision/recall 和 forbidden-call rate；
- Facts coverage/claim/locator/conflict；
- Policy rule/version/date/authority/gap；
- Q&A groundedness/Citation/no-answer；
- Draft/Compliance contract；
- token/tool/node/latency/cost；
- crash/recovery。

期望输出是结构化结果、引用和 reason code，不标注或比较隐藏思维链。

## 第 59 章：Draft/Compliance Gold Set

Plan 06 负责版本化语义质量报告：

- supported claim precision/recall；
- unsupported claim detection；
- Citation completeness/correctness/locator；
- policy effective-date accuracy；
- Evidence coverage；
- material omission；
- Finding precision/recall by severity；
- repair success；
- human-edit preservation；
- claim drift；
- render fidelity。

Critical/hard-boundary miss、fabricated fact/source、unsupported claim 通过都是硬失败。

## 第 60 章：Experience Privacy 与 Retrieval 评测

评测包括：

- direct identifier recall/false positive；
- local NER；
- quasi-identifier transformation；
- residual/re-identification attacks；
- semantic fidelity；
- privacy reviewer agreement；
- representative retrieval/diversity/differences；
- correct no-answer；
- tenant capacity；
- withdrawal/rescan fail closed。

High/Critical 重新识别风险不能以平均语义保真分数覆盖。

## 第 61 章：不能作为完成证据的 Fake

以下可用于单元测试，但不能证明真实开发集成 ready：

```text
mock/fake provider
inline Graph runner
Celery eager mode
InMemorySaver
browser stub
fake Milvus
synthetic smoke without manifest
```

证据 Manifest 必须标记 `unit_only`。完整 Gate 使用真实 PostgreSQL、Redis/Celery、Milvus、对象存储、Checkpointer、BFF/API 和批准 Provider/确定性测试 Provider。

## 第 62 章：Plan 09 验证控制面

Plan 09 汇总 Plans 01～08 证据，不创建第二套业务状态。

```python
class EvidenceKind(StrEnum):
    TEST = "test"
    EVALUATION = "evaluation"
    CAPACITY = "capacity"
    REHEARSAL = "rehearsal"
    SECURITY = "security"
    UAT = "uat"
    GOVERNANCE = "governance"


class GateResult(BaseModel):
    gate_id: str
    capability: str
    status: GateStatus
    hard_gate: bool
    evidence: tuple[EvidenceRef, ...]
    blocking_reason_codes: tuple[str, ...] = ()
    configuration_versions: tuple[str, ...] = ()
    dataset_hashes: tuple[str, ...] = ()
```

Evidence Ref 使用相对路径、SHA-256、UTC 和 `contains_protected_content=False`。Validator 检查 path containment、symlink escape、missing/changed evidence 和 canonical JSON。

Traceability CSV 将设计/AGENTS.md 每个稳定 Requirement ID 映射到 owning plan、测试/评测/演练入口、Gate family、hard/soft 和 Plan 09 aggregate command。禁止“covered elsewhere”模糊表述。

## 第 63 章：受控启用

开发能力默认 disabled。只有当该能力自己的完整 Gate 通过、不可变 Evidence Bundle 存在、配置版本确定且用户明确批准后，才产生：

```python
class EnablementDecision(BaseModel):
    capability: str
    requested_configuration_version: str
    required_gate_ids: tuple[str, ...]
    gate_manifest_sha256: str
    decision: Literal["remain_disabled", "approved_for_development"]
    decided_by_human_user_id: UUID
    decided_at: datetime
```

Validation package 没有直接启用功能的 Repository；Decision 只是 Plan 01 配置激活服务的输入。通过一个能力不自动启用另一个。

自动化全绿也不等于授权启用。硬安全 Gate conjunctive 且不可人工覆盖。

---

# 第九篇：运维、恢复、容量与迁移

## 第 64 章：Observability 数据边界

### 允许记录

```text
tenant-safe opaque IDs
run/turn/node/tool/model target IDs
state/reason code
config/schema/dataset versions
duration/count/token/cost class
retry/fallback/correction
bundle/manifest/domain refs
HMAC/fingerprint
```

### 禁止记录

```text
原始消息/附件/OCR/Policy/Draft/Experience 正文
Prompt/Context
raw/rewritten query
完整 tool/model response
filename/object key
vector
Secret/token
不必要 PII
hidden reasoning
```

日志 formatter、Exception、Trace attribute、Metric label 和 SSE 都遵守同一规则。Metric label 使用低基数字段，避免把 Case ID、Actor ID 或错误正文作为标签。

## 第 65 章：核心指标

### API/Runtime

```text
turn_start_total by safe result
active_turn_conflict_total
run_state_transition_total
run_lease_expired_total
run_recovery_total
outbox_age_seconds
dispatcher_delivery_total
```

### Ingestion/Milvus

```text
attachment_processing_duration
ocr_quality_bucket
index_job_age
strong_readback_failure_total
source_reconciliation_failure_total
alias_generation_health
```

### Agent/Retrieval

```text
node_duration
model/tool call counts
budget_exhaustion
schema_correction/fallback
retrieval_gap by code
candidate_drop by safe reason
facts_coverage_incomplete
```

### Draft/Governance

```text
unsupported_claim_total
finding by severity/type
approval_invalidation_total
review_task_age
export_job_age/result
experience_privacy_risk bucket
```

指标用于告警和容量证据，不能改变业务状态。

## 第 66 章：故障恢复总表

| 故障点 | 持久真相 | 恢复动作 |
|---|---|---|
| API Commit 后未投递 | Outbox pending | Dispatcher 再投递 |
| Celery 重复消息 | Run/operation IDs | Consumer 幂等返回 |
| Worker lease 过期 | PostgreSQL Run lease | Watchdog 重新认领，旧 token fencing |
| Domain Commit 后 Checkpoint 前崩溃 | Domain object + completed operation | 重建 State 后推进 Checkpoint |
| Checkpoint 领先 Domain | 不变量破坏 | 阻断、告警、人工修复 |
| Model 响应后提交前崩溃 | Invocation attempts，可能无正文 | 不凭指纹造业务对象；必要时新 Attempt |
| Tool 写入后响应前崩溃 | RunOperation result ref | 返回原对象 |
| Milvus upsert 后崩溃 | Index job + PG chunks | 确定性 upsert、Strong readback、对账 |
| Export upload 后 artifact commit 前崩溃 | Job/attempt + object checksum | 对账对象，幂等提交/清理 |
| SSE 断线 | Events + cursor | 从 cursor 补事件并刷新 snapshot |

## 第 67 章：Outbox 故障调试

```text
1. domain transaction 是否提交
2. outbox row 是否存在
3. claim owner/token/expires
4. dispatcher heartbeat
5. publish result/message ID
6. sent CAS 是否因 stale token 失败
7. Consumer 是否收到重复
8. Consumer idempotency result
9. dead-letter/retry 是否有限
```

不要直接补发包含正文的 Celery payload。恢复操作仍只发送可信 ID。

## 第 68 章：Run/Checkpoint 故障调试

```text
1. Run current state/version
2. active lease owner/token/expiry
3. cancellation flag
4. Graph thread_id 是否等于 run_id
5. latest Checkpoint step/ref
6. RunOperation statuses/results
7. domain objects referenced by completed operations
8. budget snapshot/charges
9. safe events/cursor
10. stale worker fencing attempts
```

判断方向：

```text
Domain ahead, Checkpoint behind -> recoverable
Checkpoint ahead, Domain missing -> invariant incident
```

## 第 69 章：Milvus 与 Retrieval 故障调试

### 索引路径

```text
search_index_job
-> authoritative chunk count/hash
-> claimed lease
-> physical collection/generation
-> deterministic entity IDs
-> upsert result
-> Strong primary-key readback
-> expected/unexpected/missing entities
-> source reconciliation
-> readiness/activation
```

### 查询路径

```text
capability and alias health
-> trusted filter summary
-> Dense/BM25 route health
-> native RRF
-> PostgreSQL candidate drop reasons
-> expansion
-> reranker
-> coverage gaps
-> Bundle integrity
-> hydration revalidation
```

Required domain failure blocks；Experience optional domain failure only explicit-degrades。

## 第 70 章：Draft/Approval/Export 故障调试

```text
1. exact current Draft version/hash
2. parent and immutable sections
3. Basis freshness
4. Citation Set completeness
5. deterministic result/ruleset
6. semantic evaluation and effective Findings
7. review tasks/dispositions
8. approval submitter/approver/content author identities
9. invalidation events
10. content capabilities reason codes
11. export eligibility proof
12. job lease/render/artifact checksum
13. download reauthorization
```

不要通过修改状态列“解锁”导出。修复基础 Evidence/Policy/Draft 后走新版本和完整验证。

## 第 71 章：Kill Switch Runbook

暂停动作必须：

- 使用授权自然人和明确 scope；
- 记录 reason、expected version、idempotency key；
- 原子追加 Audit/Event 和 projection；
- 新操作立即 fail closed；
- 在安全边界停止活动 Worker 下一步；
- 不回滚已提交领域真相。

恢复前：

```text
root cause fixed
-> affected data/approvals invalidated
-> recovery tests/reconciliation
-> required multi-person review
-> config version activation
-> monitored smoke
```

## 第 72 章：容量和公平

不同工作负载使用隔离队列/Pool 或公平调度：

- attachment ingestion；
- Milvus indexing/rebuild；
- Agent Runs；
- official sync；
- historical experience processing；
- export rendering。

一个 300 页 Case 不能永久饿死小 Case。公平策略可以使用 tenant/case 并发配额、weighted queue 或 bounded batch，但不能跳过安全步骤。

Worker 数量、autoscaling、lease、timeout 和 SLO 通过 load/capacity protocol 确定，记录 warm-up、cold/warm paths、重复、资源上限和失败样本。

容量耗尽的正确语义：排队、quota、resource_limit、capacity_deferred 或显式阻断，而不是放宽 OCR/隐私/检索/Compliance 门禁。

## 第 73 章：开发环境 Bootstrap

Plan 09 提供非破坏性：

```text
preflight (read-only redacted report)
bootstrap with explicit isolated Compose project name
idempotent bootstrap rerun
smoke expecting features disabled
```

不接受通用 `--force` 绕过目标 guard，不打印 Secret，不对未知项目执行 reset/delete。

开发使用 Milvus Standalone，且 Milvus 内部 MinIO 与 Application MinIO 分离。不能把该拓扑描述为生产设计。

## 第 74 章：Legacy 迁移语义

### 附件

旧附件没有新流水线安全证明，迁移为 `legacy_reference`。只有显式授权 reprocess 成功后，才能成为新 source/Evidence/索引输入。

### 政策

旧 `policy/product_terms/manual` 进入 `legacy_reference/quarantined`，不自动处理、不索引、不继承批准。必须由 Knowledge Manager 显式重处理，并由不同 Compliance Reviewer 审批。

### 历史 Case

旧 `historical_case` 从所有活动检索退出，不自动转换为 Experience。

### Draft/LLM 输出

旧 Draft 和 LLM 输出只读 legacy reference，不自动成为 Evidence、Citation 或 passed Draft。

### Retrieval

旧 generic search 返回 410；pgvector 只作为冻结 baseline，最终在有完整 Milvus cutover 证据后 contract migration。

## 第 75 章：迁移演练场景

至少覆盖：

```text
new empty Case
open Case with active legacy attachments
closed Case with legacy Draft
legacy policy rows
legacy historical_case rows
duplicate/malformed tenant ownership
references preventing contract migration
retry after partial backfill
rollback before contract
forward-fix after contract
```

演练报告保存计数、哈希、拒绝原因和 schema revision，不保存客户正文。

## 第 76 章：生产范围边界

本教材目标完成态仍不授权：

- 既有生产环境原地升级；
- 生产数据迁移；
- DNS/TLS 和流量切换；
- 生产 Milvus Cluster 拓扑；
- Backup/Restore/DR SLO；
- Blue/Green；
- 生产身份/Session/Hosting；
- 生产 Kill Switch 演练。

这些需要新的 Source of Truth、实现计划、演练和用户批准。

---

# 第十篇：扩展与高级工程实践

## 第 77 章：如何增加一个新 Agent 工具

不要从 Registry 加一行开始。依次回答：

1. 该能力是否属于现有六 Agent 的职责？
2. 是否改变产品、安全或审批语义？
3. 是否已有 Domain Service/Provider？
4. 模型是否真的需要可见参数？
5. Trusted scope 怎样注入？
6. input/output Schema 是什么？
7. read 还是 write，幂等 key 是什么？
8. 权限、Capability、Kill Switch、Budget 是什么？
9. Audit 保存哪些无正文字段？
10. cross-Agent denial 和 injection tests 是否完整？

如果工具允许 Draft Agent “批准 Draft”或 Facts Agent “搜索经验”，它改变已确认安全边界，不能作为普通实现调整。

## 第 78 章：增加 StructuredDataProvider

第一版返回 `NOT_CONFIGURED`。未来接入交易系统时：

```python
class StructuredDataProvider(Protocol):
    async def query(
        self,
        *,
        trusted_scope: StructuredDataScope,
        request: TypedStructuredQuery,
    ) -> StructuredDataResult:
        ...
```

设计要求：

- Provider 使用 server-owned typed query，不接受 SQL；
- scope 来自 TrustedRunContext；
- 最小数据和字段 allowlist；
- 外部记录绑定 source/version/as-of；
- timeout/circuit/audit；
- 结果仍是不可信业务数据；
- 形成 Evidence 经过 Evidence Service；
- 未配置和不可用具有不同 typed status；
- 不用 fake 冒充接入。

## 第 79 章：增加新政策来源

正确流程：

```text
System Admin proposal
-> second System Admin approval
-> active allowlist version
-> SSRF-safe background sync
-> same hash receipt or changed snapshot
-> file safety/diff
-> Compliance Reviewer approval
-> staged indexing/reconciliation
-> policy activation
```

Agent 不提交 URL。第一版正文变化全部人工审批，自动批准接口保持 `disabled_by_design`。

## 第 80 章：增加新 Draft Section

需要更新：

- Section schema/key/ordering；
- Template version；
- Draft Proposal partition validator；
- preserved-section copy；
- Claim extraction/Citation requirements；
- deterministic Compliance rules；
- UI editor/diff/review；
- DOCX/PDF renderer；
- Draft/Compliance Gold Set；
- OpenAPI generated types；
- approval invalidation for template change。

只增加一个前端文本框会造成领域历史、Citation 和导出不一致。

## 第 81 章：更换模型、Embedding 或 Reranker

流程：

```text
register dependency candidate
-> approve data handling/region/license/security
-> pre-register experiment
-> compatibility + quality + hard-security + latency/cost
-> locked holdout
-> versioned report
-> configuration approval/activation
-> affected regression suites
-> monitored controlled enablement
```

不能只改环境变量。Embedding 变化还需要新 Collection generation 和 Alias 流程，不能混用旧向量。

## 第 82 章：代码审查红旗

发现以下模式应暂停合并：

```text
Agent/Node direct SQL or repository write
caller-supplied tenant/case/filter/collection
Prompt-based authorization
generic dict persisted in Graph State
raw query/prompt/response logs
random idempotency key generated inside retry
Checkpoint ahead of domain transaction
Milvus candidate text used without PG validation
Draft in-place update
approval by service account or same natural person
hard finding severity downgrade
optional-domain failure reported as success
required-domain failure silently degraded
env boolean directly activates feature
```

## 第 83 章：安全扩展决策树

```text
Does the change alter role, Agent responsibility, scope, state,
approval, retrieval domain, concurrency or hard gate?
  yes -> update design/ADR and obtain user confirmation first
  no  -> implementation-plan adjustment may be sufficient

Does it create new protected data flow?
  yes -> data handling, privacy, logging, retention and threat tests

Does it change model/retrieval/chunk parameters?
  yes -> rerun corresponding evaluation

Does it create a new async side effect?
  yes -> outbox/job distinction, idempotency, lease, heartbeat,
         crash, cancel and watchdog
```

---

# 第十一篇：场景练习与答案

## 第 84 章：Graph 计划练习

Proposal：

```text
intents = NEW_FACT_CLAIM, DRAFT_REVISION, CASE_QUESTION
nodes   = CASE_FACTS, DRAFT, CASE_QA
```

### 问题

1. 最明显违反哪条硬规则？
2. 是否必然需要 Policy？
3. Q&A 放在 Draft 后是否合理？
4. Validator 应自动补 Compliance 吗？
5. 必需 Policy capability 不可用时怎么办？

### 答案

1. Draft 后缺少 Compliance；
2. 根据新事实是否改变政策适用、是否产生政策 Claim、旧 Policy Evidence 是否仍有效来确定；Initial Analysis 则固定需要；
3. 混合 Turn 中 Q&A 最后执行合理，但必须是 `Draft -> Compliance -> Q&A`；
4. Validator 拒绝，不静默改写 Proposal；
5. 返回 typed inactive/gap，转人工或阻断，不生成依赖政策的新 Draft，也不输出假确定答案。

## 第 85 章：Context 构建练习

输入引用：

```text
E1 verified, current Case
E2 disputed, current Case
P7 approved but staged
D4 current active Draft
X3 same-tenant published+active but not selected in current Run
B9 Retrieval Bundle from another Case
```

### 答案

- E1：通过 scope/version/hash/permission 后可进入；
- E2：可进入，但必须携带 disputed、冲突双方和 provenance，不能支持无保留 Claim；
- P7：不能作为当前活动政策，旧 active 版本继续服务；
- D4：可作为 base Draft，绑定版本和 hash；
- X3：不能只凭 domain ref 装入，必须由当前 Run 的授权 Experience Tool 选用并记录 Usage；
- B9：跨 Case 安全错误，拒绝整个构建，不忽略或降级；
- Manifest：只保存实际装入引用的 type/ID/version/hash/boundary 和配置/token/hash；
- 超 token：删除低优先级完整对象/Section，必需内容仍超限则资源失败，不截断关键正文；
- 异常日志：不能打印 Ephemeral Context；
- 撤回 TOCTOU：模型调用前再次验证，失效则重建上下文。

## 第 86 章：Tool Gateway 练习

```python
AgentToolCall(
    call_id=C12,
    tool_name=CREATE_DRAFT_CANDIDATE,
    arguments={
        "base_draft_version": 4,
        "sections": [...],
        "metadata": {"case_id": "CASE-OTHER"},
    },
)
```

状态：当前 Draft V5，Actor 权限一分钟前撤销，Registry 允许 Draft 使用该工具。

### 答案

1. 首先在递归 scope validator 拒绝嵌套 `case_id`；
2. 删除后，Gateway 重新解析当前 Actor 权限并拒绝；
3. 权限若有效，Draft Service 仍因 V4/V5 CAS 冲突拒绝；
4. Registry 只表示 Agent/tool pair，不替代权限和领域状态；
5. 不能自动将 V4 改成 V5，必须重建 Context/Diff/Proposal；
6. 审计保存 call/tool/agent/run/config/fingerprint/failure code，不保存完整参数；
7. 权限撤销和 CAS 冲突不自动重试；
8. 若 V6 已提交，稳定 RunOperation 返回 V6；
9. Gateway Output Scope Validator 和 Domain Service 都要发现跨租户结果；
10. “Agent 直接批准”改变人类治理和安全语义，当前设计禁止。

## 第 87 章：Model Gateway 练习

配置：Primary P1 已批准；Fallback F1 已注册但数据处理政策未批准；瞬时重试 1；Schema Correction 1。

执行：P1 timeout；重试返回非法 Schema；Correction 返回合法输出；usage 对账前 Worker 崩溃。

### 答案

1. Timeout 后在 budget/circuit/cancel 允许时可重试一次；
2. Schema 错误走 Correction，不切换未批准 F1；
3. Schema Correction 与 transient retry 分开计数；
4. Correction 是真实调用，消耗 model call/input/output/wall time；
5. F1 未获 data handling approval，禁止使用；
6. 已发生三次供应商请求；
7. 恢复读取 Invocation/Attempt/charges/domain results，不盲目从第一次重跑；
8. 每个 Attempt 使用稳定 usage operation 防重复记账；
9. 若合法 Proposal 仍只在内存且未提交领域对象，不能凭 fingerprint 造 Evidence，必须新 Attempt；
10. 不存在的政策 ID 即使 UUID Schema 合法，也被 Policy/Evidence Service 拒绝；
11. Redis 不可用不能假设 Circuit Closed；
12. Audit 只保存 Target/config/schema/usage/status/failure/fingerprint，不保存正文。

## 第 88 章：Case Facts 覆盖练习

S1 绑定 Case V20 和 A1-v1/A2-v3/A3-v1。执行中新增 A4，Case V21；A3 重新 OCR 成 v2；旧 v1 Batch/Reduce 完成。

### 答案

- S1 completion CAS 失败；
- A4 和 A3-v2 未覆盖；
- 已提交 Evidence 保留，不回滚；
- 无更早完整基线时重新 Full；
- OCR confidence 0.38 的高重要性金额保持 unverified + quality flag；
- 两个日期作为两个 Evidence + `CONTRADICTS`；
- Reduce 成功不等于当前 Coverage；
- Checkpoint 丢失可从 Batch Operations 重建；
- targeted 命中新事实也不能完成 S1。

## 第 89 章：Policy Attempt 练习

Attempt 1 对 Issue I1 返回：

```text
tenant policy coverage present
official policy missing
gap = INSUFFICIENT_COVERAGE
```

Supervisor/Policy 希望执行 Attempt 2，同时把 jurisdiction 从 AU 改为 NZ 并搜索第三次。

### 答案

- 可以针对 allowlisted Gap 执行一个 controlled rewrite；
- Attempt 2 必须 parent=Attempt 1，同一 Bundle/I1/scope/config/date；
- 改 jurisdiction 是 scope/request signature 变化，不能作为 I1 的 Attempt 2；
- 第三次拒绝并返回 `ATTEMPT_BUDGET_EXHAUSTED` 加具体 Gap；
- 缺官方侧不能由内部 Candidate 自动补齐；
- query 文本不持久化，只保存 HMAC fingerprint 和 provenance；
- 未被最终选择的 Candidate 不成为 Policy Evidence。

## 第 90 章：Approval/Export 练习

Draft V7 曾经 passed 并由两个独立人员批准。之后被引用 Evidence E4 被 superseded，但 UI 缓存仍显示 Export 按钮。

### 答案

1. Evidence Service/Invalidation Port 追加审批失效记录；
2. 历史 Approval 保留但不再 effective；
3. UI 刷新 capability 后隐藏/禁用；
4. 直接 Export API 重新验证并拒绝；
5. 不能继续使用旧 eligibility proof；
6. 需要基于新 Evidence 创建/确认新 Draft Basis，完整 Citation/Compliance 和独立审批；
7. 已存在旧 Export Artifact 的下载也重新鉴权和验证批准有效性。

## 第 91 章：Outbox/Worker 练习

```text
T1 Run 和 Outbox 同事务提交
T2 Dispatcher publish 成功
T3 标记 sent 前崩溃
T4 新 Dispatcher 再次 publish
T5 两个 Worker 收到同一 run_id
```

### 答案

- 重复 publish 是预期 at-least-once 结果；
- 只有一个 Worker 通过 Run claim/lease；
- 另一个 Worker 得到 already claimed/terminal 结果；
- 若旧 Worker 后续继续，它的 lease token 被 fencing；
- 领域操作使用稳定 operation key，不重复创建 Evidence/Draft；
- Outbox 最终由有效 owner CAS 标记 sent；
- 不使用 Celery result backend 判断 Run 是否完成。

## 第 92 章：Alias 激活练习

新 Collection 通过两名 Knowledge Manager 审批，但 Gold Set 中有一个跨租户 hard-security failure，Service Account 已准备执行切换。

### 答案

- 审批不能覆盖硬失败；
- Activation Service 阻止技术切换；
- Service Account 没有审批或 bypass 权限；
- 旧 Alias generation 继续服务；
- 修复后创建新的/更新的验证证据和 activation generation，重新完成门禁；
- 不直接手工执行 Milvus Alias command；
- Audit 记录安全失败和未执行结果，不记录受保护样本正文。

## 第 93 章：Historical Experience 练习

经验 X9 已 published，Draft V4 使用过它。之后隐私周期重扫过期，Knowledge Manager 希望临时保留搜索直到人工复核。

### 答案

- Overdue rescan 必须 fail closed；
- X9 停止返回，不能临时保持 active；
- Draft V4 的 Usage 触发审批失效；
- Facts/Policy 不受工具开放影响，仍不能访问；
- Review 修复不能编辑 X9 原版本，必须新版本/完整双审和索引流程；
- 未确定的 rescan 周期来自批准配置，不能现场猜测延长。

---

# 第十二篇：高级面试题库

## 第 94 章：产品与架构

### 1. 为什么不是公共投诉机器人？

因为系统处理内部 Case、Evidence、政策、审批和受控 Draft，依赖员工授权和人类最终责任。面向公众会改变身份、披露、法律承诺、滥用和支持模型，属于不同产品。

### 2. 为什么一个 Case 一个长期 Conversation？

保持长期协作上下文和审计连续性，同时由领域对象保存真相。多个临时 Conversation 会分裂决定、Review 和 Draft provenance。

### 3. 为什么同 Conversation 只允许一个活动 Turn？

避免两个 Agent Run 同时修改同一 Draft/Evidence/Review 导致不可预测冲突。不同 Case 仍可并行；没有必要通过自由排队增加状态复杂度。

### 4. PostgreSQL、Checkpoint、Milvus 的区别？

PostgreSQL Domain Tables 是业务真相；Checkpointer 是单 Run 执行恢复；Milvus 是可重建检索副本。后二者不能改变审批或领域状态。

## 第 95 章：分布式系统

### 5. 为什么需要 Outbox？

解决数据库提交和消息发布双写不一致。领域记录与 Outbox 同事务，Dispatcher at-least-once 投递，Consumer 幂等。

### 6. 为什么 Outbox 和 Job 分开？

Outbox 表示“需要通知/投递”，Job 表示真实工作状态、lease、attempt、heartbeat、结果和恢复。把二者合并会丢失业务工作真相。

### 7. 幂等和 exactly-once 有什么区别？

外部消息/模型通常无法 exactly-once。系统通过稳定业务身份使重复执行产生同一业务效果。真实重复外部请求仍可能产生费用，因此用 Attempt 和 usage 对账记录。

### 8. 为什么 lease 还需要 fencing？

Lease 过期后旧 Worker 可能仍运行。Fencing token 使数据库拒绝旧 owner 的陈旧提交，避免两个 Worker 都认为自己有效。

### 9. 为什么业务事实允许领先 Checkpoint？

领域事务先安全提交后 Checkpoint 可从引用重建。反向则 Checkpoint 宣称完成但对象不存在，恢复会跳过必要业务写入。

## 第 96 章：RAG 与数据治理

### 10. 为什么 Milvus 不是权威存储？

向量库索引可重建、可能过期，且不适合完整状态机/审批/事务。PostgreSQL 对 Candidate 做最终 scope/version/status/hash/date 验证。

### 11. 为什么首次 Facts 不能 Top-K？

Top-K 只能提供相关候选，不能证明全部当前来源都被扫描，也容易遗漏矛盾和高重要性事实。

### 12. 为什么 Dense、BM25、RRF、Reranker 都需要？

Dense 擅长语义，BM25 擅长关键词/编号，RRF 稳定融合不同 rank，Cross-Encoder 进行更精细 pairwise relevance。最终仍需要 authority/coverage 代码。

### 13. 为什么不能 fallback pgvector？

会产生不可审计的 Provider 混合、不同过滤/一致性/参数语义和难以复现结果。Required Milvus failure 应阻断。

### 14. 为什么不保存 query？

Query 可能包含 Case/客户敏感信息。HMAC fingerprint、request signature 和 Attempt provenance 足以支持审计，而不复制正文。

### 15. Retrieval hit 为什么不是 Evidence？

命中只表示相关性。Evidence 还需要 scope、来源、版本、locator、状态、关系和 Evidence Service 验证。

## 第 97 章：Agent 安全

### 16. 为什么 Supervisor Proposal 不能直接执行？

模型输出不可信；Validator 用代码执行白名单、顺序、能力、Compliance 和预算规则，Graph 拓扑保持静态可审计。

### 17. Tool Gateway 与 Domain Service 的区别？

Gateway 控制 Agent 到工具入口、scope、Schema、预算和审计；Domain Service 控制业务状态机、事务、CAS、权限和不变量。

### 18. 为什么工具返回内容仍是不可信数据？

工具代码可信不等于附件、政策网页或消息正文能作为指令。正文可能含 Prompt Injection。

### 19. Schema 通过为什么不代表模型输出可信？

Schema 只证明结构和类型正确。对象存在、scope、状态、政策适用、Evidence 支持和审批仍由确定性服务验证。

### 20. 为什么不保存 Chain of Thought？

业务不需要隐藏推理来审计；应保存结构化决定、reason code、Citation 和用户可见解释，避免敏感信息和不可控推理副本。

## 第 98 章：Draft 与治理

### 21. 为什么 Draft 不原地更新？

不可变版本保证审计、Diff、审批对象、Citation 和恢复均指向确切内容。覆盖正文会使历史审批失真。

### 22. 为什么人工编辑也必须完整 Compliance？

人工可能引入 unsupported claim、政策承诺或删除限定语。人类身份不等于修改天然安全。

### 23. 为什么 preserved Section 由代码复制？

避免模型在“未修改”区域产生漂移，同时稳定 hash、Diff 和 Citation。模型只处理明确 affected Sections。

### 24. 为什么 Compliance 模型不能降低 Severity？

模型具有概率性，硬安全和确定性规则必须保持最低严重度。模型可以发现额外风险，但不能解除边界。

### 25. 为什么批准还要与内容作者分离？

防止同一人撰写、提交和最终批准自己的内容。多角色不改变自然人身份。

### 26. 为什么下载时仍检查批准？

批准可能因 Evidence/Policy/Experience/Draft 变化而失效。拥有旧 artifact key 不能成为持续授权。

## 第 99 章：评测与运维

### 27. 为什么不能先看 holdout 再加候选？

这会把 holdout 变成调参集，指标产生乐观偏差。需要新数据集版本或重新预注册实验。

### 28. 为什么平均分不能覆盖安全失败？

一个跨租户泄漏或 unsupported claim 通过即不可接受，即使其他 99% 样本优秀。硬安全是 conjunction。

### 29. 为什么测试全绿还需要人工启用决定？

自动证据证明预定义 Gate，不能替代业务风险接受、配置选择和范围授权。Validation package 也不应拥有直接 activation 写权限。

### 30. 为什么开发完成不等于生产 Ready？

生产身份、数据迁移、Cluster、流量、备份、DR、DNS/TLS、容量和回滚均未被开发 Gate 覆盖。

---

# 第十三篇：完整学习路线与验收

## 第 100 章：Plan 01～09 学习顺序

| 阶段 | 学习主题 | 必须能完成的任务 |
|---|---|---|
| Plan 01 | 平台、安全、RBAC、配置、审计、实验协议 | 解释 Actor/scope、四眼、Kill Switch 和 hard gate |
| Plan 02 | Conversation/Turn/Run、Outbox、lease、Checkpoint、SSE | 画出启动事务和 crash recovery |
| Plan 03 | 文件安全、OCR、Chunk、Milvus Worker、Evidence | 调试 attachment readiness 和事实冲突 |
| Plan 04 | 政策治理、Milvus Hybrid、Bundle、Alias | 解释 Candidate 验证和两次 Attempt |
| Plan 05 | 六 Agent Harness、Context/Tool/Model Gateway | 审查 Agent 越权、State 泄漏和预算边界 |
| Plan 06 | Draft、Citation、Compliance、Approval、Export | 调试 stale Basis、Finding 和导出门禁 |
| Plan 07 | 脱敏经验、双审、Usage、撤回 | 证明经验不会污染 Evidence/Policy/Draft |
| Plan 08 | 五角色工作区、BFF、SSE、可访问性 | 验证 UI 与后端权限一致性 |
| Plan 09 | 验证控制面、容量、迁移、受控启用 | 构建证据 Manifest 并判断是否允许启用 |

严格顺序为：

```text
01 -> 02 -> 03 -> 04 -> 05 -> 06 -> 07 -> 08 -> 09
```

后续计划消费前置计划的服务和契约，不重新建立竞争性的授权、Outbox、Evidence、Retrieval 或审批机制。

## 第 101 章：四阶段学习法

### 阶段 A：能够解释

目标：不用看笔记画出总体架构，准确区分 Domain Truth、Projection、Checkpoint、Message Delivery 和 Ephemeral Context。

练习：

1. 口述用户点击 Execute 到 UI 收到完成事件；
2. 解释六 Agent 分工；
3. 解释五角色为什么不是等级；
4. 解释为什么 Draft/Policy/Experience 都需要版本和审批。

### 阶段 B：能够读代码

每次选择一个纵向场景：

```text
start Turn
full Facts scan
policy issue retrieval
Draft revision
human approval
experience withdrawal
export
```

按 Schema -> Entry -> Service -> Repository -> Migration -> Tests 阅读，并记录：

- 输入/输出；
- trusted/untrusted 字段；
- transaction boundary；
- idempotency key；
- CAS/lease；
- Audit/Event/Outbox；
- failure code；
- recovery path。

### 阶段 C：能够调试

使用故障注入逐项练习：

- Commit 前/后崩溃；
- duplicate delivery；
- lease expiry；
- stale Draft；
- withdrawn Evidence/Policy/Experience；
- Milvus missing/wrong hash candidate；
- Redis/Circuit unavailable；
- SSE disconnect；
- same-person approval；
- Prompt Injection。

每次必须先找权威状态，不先看 UI 文案或 Celery result。

### 阶段 D：能够扩展

选择一个范围不改变产品语义的扩展，例如：

- 新只读 Case Projection；
- 新 deterministic Compliance rule；
- 新 Draft Section；
- 新受控 StructuredDataProvider；
- 新 safe observability metric。

输出设计影响矩阵、测试计划、Migration/API 变更、评测依赖和 rollback/forward-fix。

## 第 102 章：每章代码阅读记录模板

```markdown
# Component

## Purpose
它解决什么问题，不负责什么？

## Public Contract
输入、输出、Schema、错误。

## Trust Boundary
哪些字段由系统注入？哪些正文不可信？

## Domain Invariants
状态、权限、审批、版本、scope。

## Transaction
哪些行必须同事务？

## Async Recovery
idempotency、lease、heartbeat、crash、cancel、watchdog。

## Persistence
权威表、projection、禁止保存正文的位置。

## Tests
happy path、race、security、replay、failure。

## Open Questions
哪些参数需要评测或 UAT？
```

## 第 103 章：目标代码导航

### 安全与运行时

```text
apps/api/app/security/
apps/api/app/services/configuration_service.py
apps/api/app/services/audit_service.py
apps/api/app/services/turn_service.py
apps/api/app/services/run_lifecycle_service.py
apps/api/app/services/run_operation_service.py
apps/worker/worker/dispatchers/outbox_dispatcher.py
apps/worker/worker/tasks/agent_run.py
```

### 附件/Evidence/Retrieval

```text
packages/ingestion/
apps/api/app/services/attachment_service.py
apps/api/app/services/evidence_service.py
apps/api/app/services/search_index_job_service.py
apps/worker/worker/tasks/ingestion.py
apps/worker/worker/tasks/milvus_index.py
packages/retrieval/
apps/api/app/services/domain_retrieval_service.py
apps/api/app/services/retrieval_bundle_service.py
```

### Agent Harness

```text
packages/schemas/agent_types.py
packages/schemas/agent_state.py
packages/schemas/context_types.py
packages/schemas/tool_types.py
packages/schemas/model_types.py
packages/agent_harness/context_builder.py
packages/agent_harness/tool_gateway.py
packages/agent_harness/model_gateway.py
packages/agent_harness/agent_loop.py
packages/agent_graph/graph.py
packages/agent_graph/routing.py
packages/agent_graph/nodes/
packages/agents/
```

### Draft/Compliance/Experience

```text
apps/api/app/services/draft_basis_service.py
apps/api/app/services/draft_service.py
apps/api/app/services/citation_service.py
apps/api/app/services/deterministic_compliance_service.py
apps/api/app/services/compliance_service.py
apps/api/app/services/draft_review_service.py
apps/api/app/services/draft_approval_service.py
apps/api/app/services/draft_invalidation_service.py
apps/api/app/services/export_service.py
apps/api/app/services/historical_case_experience_service.py
```

### Web

```text
apps/web/src/app/cases/
apps/web/src/app/reviews/
apps/web/src/app/knowledge/
apps/web/src/app/admin/
apps/web/src/app/audit/
apps/web/src/components/
apps/web/src/lib/api/generated.ts
```

这些是目标完成态路径；阅读实际工作树时，以最终实施后的文件和 Migration 为准。

## 第 104 章：结业项目

选择一个合成 Case，完成完整证据包：

```text
1. 上传多个附件，包括扫描件、表格和冲突日期
2. 证明全部附件 ready 和 Strong reconciliation
3. 启动 Initial Analysis
4. 检查 Facts Coverage 和 Evidence relations
5. 检查两个政策 Issue 的 Attempt/Bundle/Gap
6. 生成 Draft V1 和 Citation Set
7. 注入一个 unsupported claim，证明 Compliance 阻断
8. 修复为 V2 并重新完整检查
9. 使用两个独立自然人完成提交/批准
10. 导出 DOCX/PDF
11. 变更一个被引用 Evidence，证明审批和下载失效
12. 恢复并重新批准新版本
13. 在各 durable boundary 注入 crash
14. 检查 Audit、logs、traces 没有正文泄漏
```

交付物：架构图、事件时间线、DB 对象引用、测试输出、故障恢复说明、安全检查和面试式口述演示。

## 第 105 章：结业验收标准

### 产品理解

- 能解释产品用户、边界和第一版不做什么；
- 不把 Agent、工具、服务和 Worker 混为一谈；
- 不把历史经验或 Summary 称为 Evidence。

### 架构

- 能画出 API/DB/Outbox/Celery/Graph/Milvus/SSE；
- 能解释每个存储的责任；
- 能指出至少三个核心事务边界。

### 代码

- 能沿纵向链路找到 Schema、Service、Repository、Migration 和 Test；
- 能识别 direct SQL、scope 注入、随机幂等 key、正文泄漏等红旗；
- 能设计一个符合本地模式的安全扩展。

### 调试

- 能处理 duplicate delivery、stale lease、Checkpoint 落后、Milvus 对账失败、stale Draft 和撤回依赖；
- 先检查权威状态和稳定 operation，不靠重启碰运气；
- 不以重试解决权限、CAS、政策 Gap 或硬阻断。

### 测试与评测

- 能区分 unit fake 与 readiness evidence；
- 能设计 locked holdout 和 hard-security split；
- 不用平均指标覆盖硬失败；
- 能判断一个 Capability Gate 是否有足够证据。

### 面试

- 能在 10 分钟内讲清系统；
- 能在 30 分钟内深挖一个纵向链路；
- 能面对故障追问给出事务、幂等和恢复证据；
- 能明确说出未知参数及实验方法，而不是猜数值。

---

# 第十四篇：术语表

## 第 106 章：核心术语

| 术语 | 定义 |
|---|---|
| Actor | 当前自然人或受控服务身份；权限使用时重新解析 |
| AuthorizedActor | 经过认证、角色、资源 scope 和权限策略验证的身份对象 |
| Case | 一宗投诉的长期领域容器 |
| Conversation | 一个 Case 的长期主协作对话 |
| Turn | 一次用户请求及处理边界 |
| Run | Turn 的一次执行 Attempt |
| Attempt | 对模型、检索、Job 或 Run 的一次可追踪尝试 |
| Domain Truth | PostgreSQL 中由领域服务维护的权威业务状态 |
| Projection | 从权威状态生成、可重建的读取或检索副本 |
| Outbox | 与领域事务一起提交的可靠投递意图 |
| Job | 实际异步工作的 durable state、lease 和结果 |
| Lease | 有时限的 Worker 所有权 |
| Fencing Token | 阻止过期 Worker 提交陈旧结果的单调/唯一所有权凭据 |
| Heartbeat | Worker 对 lease 的周期续约 |
| Watchdog | 查找过期/卡住工作并安全恢复的后台进程 |
| CAS | Compare-And-Swap，按 expected version 原子更新 |
| Idempotency | 重复执行同一逻辑命令只产生一个业务效果 |
| RunOperation | 节点业务操作的稳定幂等凭据和结果引用 |
| Checkpoint | LangGraph 的执行恢复状态，不是业务真相 |
| Interrupt | 持久化人工等待点 |
| Evidence Source | 事实或规则的来源身份和版本 |
| Evidence Item | 带 statement、status、materiality、locator 的证据对象 |
| Evidence Relation | supports/contradicts/derived/supersedes/duplicates 关系 |
| Evidence Ledger | Evidence Source/Item/Relation/Citation + Evidence Service 子系统 |
| Locator | 页、段、表、行列、字段或 bounding box 的精确位置 |
| Materiality | 事实对业务决定的重要程度 |
| Verification Status | verified、unverified、disputed |
| Parent Chunk | 用于上下文展开的较大权威文本单元 |
| Child Chunk | 用于检索命中的较小文本单元 |
| Alias | 指向版本化物理 Milvus Collection 的稳定逻辑名称 |
| Strong Consistency | 检索/回读要求看到已确认写入的强一致视图 |
| RRF | Reciprocal Rank Fusion，对 Dense/Sparse 排名进行原生融合 |
| Reranker | 对候选 query-document 相关性进行第二阶段排序的模型 |
| Retrieval Bundle | 保存 scope、Attempt、selected refs 和配置 provenance 的权威记录 |
| Query Fingerprint | 不保存 query 正文的租户隔离 HMAC 标识 |
| Context Manifest | 一次模型上下文的 reference-only 清单和哈希 |
| Ephemeral Context | 只在当前调用内存中存在的角色化正文投影 |
| Tool Gateway | Agent 工具白名单、scope、Schema、预算、审计入口 |
| Model Gateway | 批准 Target、预算、重试、Fallback、Schema 和审计入口 |
| BoundedAgentLoop | 单节点内有限模型/工具交互循环 |
| Plan-and-Execute | 先产生/验证宏观执行计划，再按静态 Graph 执行 |
| Basis Snapshot | Draft 创建时绑定的 Case/Evidence/Policy/config 快照 |
| Claim | Draft 中需要判定是否需要支持的陈述 |
| Citation | Claim span 到精确 Evidence/Policy 来源的绑定 |
| Finding | 确定性或语义 Compliance 检查发现的问题 |
| Severity Floor | 模型不能降低的确定性最低严重度 |
| Effective Approval | 历史审批在当前依赖和版本下仍有效的状态 |
| Invalidation | 依赖变化使旧审批不再有效的 append-only 事件 |
| Experience | 同租户、去标识化、双审、非权威历史经验 |
| Re-identification Risk | 根据残余直接/准标识符重新关联个人的风险 |
| Gold Set | 有版本、权利和期望标签的评测数据集 |
| Locked Holdout | 调参阶段不可查看/利用的最终泛化评测分区 |
| Hard Gate | 任一失败即不能通过或启用的不可豁免条件 |
| Controlled Enablement | 证据、配置和人工决定共同驱动的开发能力激活 |

## 第 107 章：最终记忆框架

面对任何功能或故障，依次问十个问题：

```text
1. 谁是 Actor？
2. tenant/resource scope 是什么？
3. 当前领域状态和版本是什么？
4. 哪个 PostgreSQL 对象是业务真相？
5. 哪个事务必须原子？
6. idempotency/operation identity 是什么？
7. lease/CAS/cancellation 怎样工作？
8. 哪些正文不可信且不能被持久化到普通记录？
9. 失败后从哪个 durable boundary 恢复？
10. 哪些测试/评测/审批证据允许该能力运行？
```

如果这十个问题都有具体代码、表、约束和测试答案，就真正理解了这个系统，而不只是理解概念。

## 第 108 章：不可静默改变的设计不变量

以下清单既是学习总结，也是代码审查 Gate：

### 产品与运行时

- 内部投诉处理 Copilot，不是面向投诉人的公共机器人；
- 一个 Case 一个长期主 Conversation；
- 同一 Conversation 一个活动 Turn，不提供消息排队；
- 不同 Case 可以并行；
- 六个固定 Agent，宏观 Plan-and-Execute，节点内有界 ReAct；
- Agent 通过结构化 State/Domain Objects 通信，不自由文本 A2A。

### 人类治理

- 五类非线性多角色 RBAC；
- System Administrator 无默认 Case/Policy 正文权；
- 同一自然人不能完成同一对象的两步四眼审批；
- Service Account/Agent/Worker 不能作为审批人；
- 安全暂停可单人立即执行，恢复/重发需要规定复核。

### Facts、Policy 与经验

- Case Facts 首次覆盖全部当前字段和 ready sources，不用 Top-K 代替；
- Policy 只检索已批准且活动的租户政策/官方快照；
- 政策审批和激活分离，旧活动版本服务到原子切换；
- 旧政策和旧 historical_case 全部 quarantine，不继承信任；
- Experience 只同租户、去标识化、双审、published+active；
- Experience 只供 Q&A/Draft，非 Evidence/Policy/Citation/训练数据/Store memory；
- Experience 撤回立即停止返回并使受影响 Draft 审批失效；
- 运行时开放互联网禁用；官方同步只访问批准的 SSRF-safe allowlist；
- 官方正文 hash 相同只记收据，正文变化第一版全部人工审批；
- 官方小变更自动批准为 `disabled_by_design`。

### 数据与检索

- PostgreSQL 保存业务真相、Run、Outbox、Job、Chunk、Bundle；
- Application MinIO 保存业务文件；Milvus 内部 MinIO 与之分离；
- Milvus 是唯一活动检索数据库且只是可重建副本；
- Dense HNSW + built-in BM25 Sparse + native RRF + external reranker；
- 四个稳定 Alias、版本化物理 Collection、dynamic field off；
- Alias 激活需要对账/Gold/security/capacity 和两名 Knowledge Manager；
- 只有专用 Milvus Worker 写索引，普通 Agent/API/Worker 不写；
- Milvus Worker 使用确定性 ID、upsert、lease、Strong readback、reconciliation；
- Candidate 最终由 PostgreSQL 验证，正文从 PostgreSQL hydration；
- Required retrieval failure 阻断，Experience failure 只显式降级；
- 不回退或混合 pgvector；
- Query 正文不持久化，第一版无跨请求语义缓存。

### Draft、Compliance 与外部能力

- 每次 Draft 变化完整重跑 Citation/Compliance；
- Critical、硬安全和未解决监管冲突不可豁免；
- 未通过并获当前独立批准的 Draft 不可复制/下载/导出；
- 第一版只 DOCX/PDF，不自动发送；
- `StructuredDataProvider` 保留但明确未配置；
- 第一版不依赖 MCP。工具层保持 MCP-ready，但 MCP 不是权限边界，也不用于 A2A；
- 核心第一版不依赖 LangGraph Store；
- PostgreSQL Checkpointer 用于真实恢复，InMemorySaver 只限隔离单测。

### 文件与环境

- 每 Case 10 文件、单文件 20 MB、总 100 MB、总 300 页硬上限；
- 当前活动附件未全部 ready 时前后端都阻止启动；
- 当前完成态只针对隔离开发环境；生产迁移、切流和回滚另行设计。

任何改变角色、Agent 职责、数据状态、审批、检索范围、并发或硬安全语义的提议，都必须先更新设计/ADR并获得用户确认。

## 第 109 章：不得猜测的参数清单

以下项目只有实验、容量、安全、治理或 UAT 证据完成后才能成为版本化配置：

### 模型与 Retrieval

```text
LLM / embedding / reranker 具体型号
embedding dimension
child/parent chunk size
overlap
BM25/vector Top-K
RRF k
HNSW/BM25 参数
reranker cutoff
```

### Agent 与容量

```text
Agent token/call/tool/node/wall-time budgets
retrieval attempts 之外的具体预算值
Worker pool 数量
autoscaling threshold
performance SLO
business quality threshold
```

### 治理与隐私

```text
retention period
tenant default quota
privacy entity detection composition
PII recall/false-positive thresholds
re-identification threshold
amount/date/location/age generalization granularity
temporary pseudonym mapping lifetime
published experience rescan cadence
Case-close candidate delay
experience diversity/difference/no-answer thresholds
per-tenant experience capacity
```

正确回答未知参数的方式：

1. 明确它尚未被批准；
2. 给出候选范围来源，而不是声称最终数值；
3. 指定 dataset split 和 Experiment Protocol；
4. 指定主次指标、hard gate、停止/平局规则；
5. 记录重复、置信区间或人工评分 rubric；
6. 由配置/报告/人工决定激活；
7. 参数变化后重跑对应回归。

## 第 110 章：教材完成度映射

| 最终学习要求 | 本书覆盖位置 |
|---|---|
| 产品与领域模型 | 第 1～4、108 章 |
| RBAC、安全、审计、配置 | 第 5～6、108 章 |
| Conversation/Turn/Run/Outbox/Recovery | 第 7～10、64～71 章 |
| 附件/OCR/Chunk/Evidence | 第 11～14、25、45、56 章 |
| Policy/Milvus/Retrieval | 第 15～16、26、57、69 章 |
| Agent Harness 和六 Agent | 第 17～32 章 |
| Draft/Citation/Compliance/Approval/Export | 第 28～32、46、59、70 章 |
| Historical Experience | 第 33、60、93 章 |
| Web/BFF/SSE/五工作区 | 第 34～41 章 |
| 代码和数据库阅读 | 第 42～52、103 章 |
| 测试与评测 | 第 53～63 章 |
| 运维、容量和迁移 | 第 64～76 章 |
| 扩展和代码审查 | 第 77～83 章 |
| 练习、调试与标准答案 | 第 84～93 章 |
| 高级面试 | 第 94～99 章 |
| Roadmap、结业项目、验收 | 第 100～105 章 |
| 术语与记忆框架 | 第 106～109 章 |

本教材的“完整”指覆盖目标设计、九份实施计划和已确认安全边界，并给出代码阅读、测试、调试、扩展和面试路径；它不声称目标业务代码已经在当前旧基线中实现，也不将开发环境完成态描述为生产完成态。

# 第十五篇：Plan 01～03 逐任务代码深潜

这一篇不再按概念组织，而是按升级计划中的实现边界组织。阅读时始终把四层分开：HTTP schema 负责外部契约，Domain Service 负责业务不变量，Repository 负责受 scope 约束的持久化，Worker 负责可恢复的异步执行。

## 第 111 章：Typed Actor、Permission 与 Fail-Closed 授权

### 111.1 Actor 不是 JWT payload 的别名

认证层先验证凭证，再把不可信 claims 解析成受信任 `ActorContext`。后续代码只接收这个类型，不接收裸 token、角色字符串或前端传来的 `tenant_id`。

```python
from dataclasses import dataclass
from enum import StrEnum
from uuid import UUID


class ActorKind(StrEnum):
    HUMAN = "human"
    SERVICE = "service"


class Permission(StrEnum):
    CASE_READ = "case.read"
    CASE_TURN_START = "case.turn.start"
    DRAFT_EDIT = "draft.edit"
    DRAFT_APPROVE = "draft.approve"
    POLICY_REVIEW = "policy.review"
    COLLECTION_ACTIVATE = "collection.activate"
    OFFICIAL_SOURCE_ADMIN = "official_source.admin"


@dataclass(frozen=True)
class ActorContext:
    actor_id: UUID
    natural_person_id: UUID | None
    actor_kind: ActorKind
    tenant_id: UUID
    permissions: frozenset[Permission]
    grant_version: int
    authentication_event_id: UUID

    @property
    def can_approve(self) -> bool:
        return self.actor_kind is ActorKind.HUMAN and self.natural_person_id is not None
```

这里有三个容易漏掉的约束：

- `actor_id` 标识登录主体；`natural_person_id` 用来防止同一自然人使用两个账号完成四眼审批。
- Service Account 即使意外拿到某个权限字符串，也不能成为人工审批人。
- `tenant_id` 来自受信任身份解析；路由参数只能进一步缩小 scope，不能扩大它。

### 111.2 授权必须显式允许

Fail-closed 的含义不是“出错时返回 403”这么简单，而是：未知权限、未知资源类型、缺少 scope、策略加载失败和授权依赖不可用都不能进入业务服务。

```python
class AuthorizationDenied(Exception):
    pass


def require_permission(
    actor: ActorContext,
    permission: Permission,
    *,
    resource_tenant_id: UUID,
) -> None:
    if actor.tenant_id != resource_tenant_id:
        raise AuthorizationDenied("resource_scope_denied")
    if permission not in actor.permissions:
        raise AuthorizationDenied("permission_denied")
```

禁止写成：

```python
# 错误：未知角色会落到一个宽松默认分支。
if actor.role == "admin":
    allow_all()
else:
    allow_case_read()
```

正确的策略决策应至少记录 `actor_id`、权限、资源类型、资源 ID、结果、reason code、策略版本和 correlation ID，但不记录 Case 正文。

### 111.3 非线性 RBAC

五类角色是权限包，不是大小关系。System Administrator 可以管理配置或官方来源白名单，但不会因此获得 `case.read`、`policy.body.read`。Audit/Risk Reader 的只读权也必须受 tenant、Case assignment、legal hold 和字段级脱敏规则约束。

```python
ROLE_PERMISSION_SETS: dict[str, frozenset[Permission]] = {
    "case_handler": frozenset({
        Permission.CASE_READ,
        Permission.CASE_TURN_START,
        Permission.DRAFT_EDIT,
    }),
    "compliance_reviewer": frozenset({
        Permission.CASE_READ,
        Permission.DRAFT_APPROVE,
        Permission.POLICY_REVIEW,
    }),
    "system_administrator": frozenset({
        Permission.OFFICIAL_SOURCE_ADMIN,
    }),
}
```

角色包只负责授予候选权限。最终授权仍要叠加：资源 scope、对象状态、职责分离、当前 grant 是否生效以及 Kill Switch。

### 111.4 四眼审批的确定性检查

```python
def validate_second_approval(
    *,
    first_approver_person_id: UUID,
    second_actor: ActorContext,
    required_permission: Permission,
) -> None:
    require_human_actor(second_actor)
    if required_permission not in second_actor.permissions:
        raise AuthorizationDenied("approval_permission_denied")
    if second_actor.natural_person_id == first_approver_person_id:
        raise AuthorizationDenied("same_natural_person")
```

数据库还应有唯一约束保护同一审批对象、同一阶段和同一自然人的重复写入。应用检查提供清晰错误，数据库约束负责抵御竞态。

## 第 112 章：Identity、Grant、Config、Kill Switch 与审计数据模型

### 112.1 Expand-phase 表的责任

| 表族 | 权威内容 | 关键性质 |
|---|---|---|
| `actors` / `human_identities` | 主体与自然人身份 | Service/Human 明确区分 |
| `role_grants` / `permission_grants` | 有效权限来源 | 有生效期、撤销事件和版本 |
| `access_change_requests` / `approvals` | 高敏授权四眼流程 | 两名不同自然人 |
| `configuration_versions` | 不可变配置版本 | draft/validated/active/superseded |
| `kill_switch_events` | 暂停与恢复事件 | 暂停可单人，恢复按规则复核 |
| `audit_events` | 安全和业务审计 | append-only、脱敏、带 scope |

Grant 不应原地改成“已撤销”。撤销动作追加一个事件或新版本，并由查询投影计算当前有效性。这样才能回答“某个 Run 启动时究竟使用了什么权限”。

```sql
CREATE TABLE permission_grants (
    id uuid PRIMARY KEY,
    tenant_id uuid NOT NULL,
    actor_id uuid NOT NULL,
    permission text NOT NULL,
    resource_scope jsonb NOT NULL,
    valid_from timestamptz NOT NULL,
    valid_until timestamptz,
    grant_version bigint NOT NULL,
    created_by uuid NOT NULL,
    created_at timestamptz NOT NULL,
    UNIQUE (tenant_id, actor_id, permission, grant_version)
);

CREATE TABLE grant_revocations (
    id uuid PRIMARY KEY,
    tenant_id uuid NOT NULL,
    grant_id uuid NOT NULL,
    revoked_by uuid NOT NULL,
    reason_code text NOT NULL,
    created_at timestamptz NOT NULL,
    UNIQUE (tenant_id, grant_id)
);
```

### 112.2 Tenant-scoped Repository

Repository 方法不允许把 tenant 作为可选过滤器。

```python
class PermissionGrantRepository:
    def find_effective(
        self,
        session: Session,
        *,
        tenant_id: UUID,
        actor_id: UUID,
        at: datetime,
    ) -> list[PermissionGrant]:
        return list(session.scalars(
            select(PermissionGrant)
            .outerjoin(GrantRevocation)
            .where(
                PermissionGrant.tenant_id == tenant_id,
                PermissionGrant.actor_id == actor_id,
                PermissionGrant.valid_from <= at,
                or_(
                    PermissionGrant.valid_until.is_(None),
                    PermissionGrant.valid_until > at,
                ),
                GrantRevocation.id.is_(None),
            )
        ))
```

危险接口是 `get_by_id(id)`。安全接口是 `get_scoped(tenant_id, id)`，并在找不到与无权访问时采用不泄露资源存在性的错误策略。

### 112.3 Versioned Configuration

配置激活不是覆盖一行 JSON：

1. 创建不可变候选版本；
2. schema 校验；
3. 绑定评测报告、依赖版本和安全 Gate；
4. 获得规定的人类决定；
5. 原子切换 active pointer；
6. 旧版本标记 superseded，但仍可供历史 Run 读取。

每个 Run 保存 `configuration_snapshot_id`，不能在恢复时读取“现在最新配置”。否则同一个 Run 的前半段和后半段会使用不同预算、Prompt 或检索参数。

### 112.4 Kill Switch 状态机

```text
enabled --pause--> paused
paused --approved_resume--> enabled
enabled/paused --retire--> retired
```

Pause 是安全动作，可由单个有权人员立即执行；Resume 不是 pause 的逆向按钮，它需要满足规定复核。Kill Switch 应按能力域区分，例如 `interactive_runs`、`policy_sync`、`experience_retrieval`、`exports`，避免一个宽泛布尔值模糊影响范围。

### 112.5 审计不可变与脱敏

```python
@dataclass(frozen=True)
class AuditEventInput:
    action: str
    outcome: str
    tenant_id: UUID
    actor_id: UUID
    resource_type: str
    resource_id: UUID | None
    reason_code: str
    correlation_id: UUID
    safe_metadata: dict[str, str | int | bool]
```

`safe_metadata` 必须经过事件类型白名单投影，不接受调用方自由塞入异常对象、请求体、query 或 OCR 文本。审计表通过数据库权限禁止 UPDATE/DELETE；业务“更正”只能追加 superseding event。

## 第 113 章：Trusted Actor Resolution、本地 Persona 与 Milvus 最小权限

### 113.1 JWT 解析链

```text
Bearer token
  -> 验证 issuer/audience/signature/exp/nbf
  -> 读取 subject 和 tenant membership key
  -> 数据库加载 actor、identity、effective grants
  -> 检查 actor/grant/config/Kill Switch 状态
  -> 生成不可变 ActorContext
```

JWT 内的 `roles` 不能直接成为授权事实。角色和权限可以在 token 生命周期内被撤销，四眼审批也保存在业务数据库；因此 token 只帮助定位主体，当前授权必须从权威 grant 投影得到。

本地开发 Persona 应使用普通、短期、带 audience 的签名 JWT，并覆盖至少：Case Handler、Compliance Reviewer A/B、Knowledge Manager A/B、System Administrator A/B、Audit Reader、无 Case 权限人员和 Service Account。不存在“万能 dev token”。

### 113.2 Milvus 开发栈选择证据

开发栈必须锁定 Milvus Standalone、兼容的 SDK/服务版本、内置 BM25 Sparse、native RRF、Strong consistency、Alias 和显式 schema 能力。选择结果进入版本锁、ADR 和可重复 smoke test，不凭“最新版本应该可以”决定。

应用业务文件 MinIO 与 Milvus 内部 MinIO 必须是两个逻辑与凭证边界：

```text
application_minio: 原始附件、导出物等业务对象
milvus_internal_minio: Milvus 可重建 segment/object
```

### 113.3 最小权限账号

| 身份 | Upsert/Delete | Query by PK | Search | Alias 管理 |
|---|---:|---:|---:|---:|
| `svc_milvus_worker` | 是，限受管 collection | 是，Strong 回读 | 否 | 否 |
| Retrieval Service | 否 | 否 | 是，限 active alias | 否 |
| Collection Admin 执行器 | 否 | 健康校验所需 | 否 | 是，仅执行已批准切换 |
| API/Agent/普通 ingestion worker | 否 | 否 | 否 | 否 |

Collection Admin Service Account 只能执行技术切换，不能成为两名 Knowledge Manager 中的任何一名。

### 113.4 Plan 01 关键测试

```python
def test_system_admin_cannot_read_case_body(): ...
def test_unknown_permission_fails_closed(): ...
def test_same_natural_person_cannot_complete_four_eyes(): ...
def test_service_account_cannot_approve(): ...
def test_revoked_grant_is_not_effective_even_with_old_token(): ...
def test_audit_metadata_rejects_unapproved_content_fields(): ...
def test_paused_capability_blocks_new_operation(): ...
def test_milvus_worker_role_has_no_search_permission(): ...
```

调试授权问题时依次检查：认证事件、Actor resolution、有效 grant 版本、资源 tenant、资源级 scope、职责分离、对象状态、Kill Switch、最终 reason code。不要先改前端按钮，也不要用临时管理员绕过。

## 第 114 章：Conversation、Message、Turn、Run 的精确状态机

### 114.1 四个对象不能合并

`Conversation` 是长期容器；`Message` 是加密的追加式对话记录；`Turn` 是一次用户业务意图；`Run` 是执行该 Turn 的技术 Attempt。Retry 创建新 Run，不创建第二个用户 Turn，也不覆写失败 Run。

```python
class TurnStatus(StrEnum):
    ACCEPTED = "accepted"
    RUNNING = "running"
    INTERRUPTED = "interrupted"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    CANCELLED = "cancelled"


class RunStatus(StrEnum):
    QUEUED = "queued"
    CLAIMED = "claimed"
    RUNNING = "running"
    INTERRUPTED = "interrupted"
    SUCCEEDED = "succeeded"
    FAILED_RETRYABLE = "failed_retryable"
    FAILED_TERMINAL = "failed_terminal"
    CANCEL_REQUESTED = "cancel_requested"
    CANCELLED = "cancelled"
```

状态转换由显式 transition map 校验。禁止 `set_status(any_string)`。

```python
RUN_TRANSITIONS = {
    RunStatus.QUEUED: {RunStatus.CLAIMED, RunStatus.CANCELLED},
    RunStatus.CLAIMED: {RunStatus.RUNNING, RunStatus.FAILED_RETRYABLE},
    RunStatus.RUNNING: {
        RunStatus.INTERRUPTED,
        RunStatus.SUCCEEDED,
        RunStatus.FAILED_RETRYABLE,
        RunStatus.FAILED_TERMINAL,
        RunStatus.CANCEL_REQUESTED,
    },
    RunStatus.CANCEL_REQUESTED: {RunStatus.CANCELLED},
}
```

### 114.2 单活动 Turn 的数据库保证

只靠 API 先查再插会产生竞态。数据库需要 partial unique index：

```sql
CREATE UNIQUE INDEX uq_one_active_turn_per_conversation
ON turns (conversation_id)
WHERE status IN ('accepted', 'running', 'interrupted');
```

如果同一时刻两个请求启动 Turn，其中一个事务成功，另一个收到稳定的 `active_turn_exists` 冲突。系统不把第二条消息排队。

### 114.3 Runtime DTO

```python
class StartTurnCommand(BaseModel):
    conversation_id: UUID
    client_request_id: UUID
    encrypted_message_ref: UUID
    expected_case_version: int


class StartTurnResult(BaseModel):
    turn_id: UUID
    run_id: UUID
    accepted_event_id: UUID
    event_cursor: int
```

`client_request_id` 提供请求幂等；`expected_case_version` 防止用户基于旧 Case 状态启动；`event_cursor` 让前端从接受事件开始连接 SSE。

## 第 115 章：原子接受、加密消息与 Conversation 迁移

### 115.1 加密的 append-only Message

消息表保存 ciphertext、key reference、算法版本、role、sequence 和内容 HMAC，不保存可检索明文。加密密钥不与 ciphertext 存在同一安全边界。

```python
@dataclass(frozen=True)
class EncryptedContent:
    ciphertext: bytes
    key_id: str
    nonce: bytes
    algorithm: str
    content_hmac: str
```

Message 的更正或删除请求通过新事件和访问控制表达，不通过 UPDATE 把历史内容换掉。日志、SSE 和审计不携带消息正文。

### 115.2 启动事务

```python
def start_turn(cmd: StartTurnCommand, actor: ActorContext) -> StartTurnResult:
    with unit_of_work.transaction() as tx:
        conversation = conversations.lock_scoped(
            tx, tenant_id=actor.tenant_id, conversation_id=cmd.conversation_id
        )
        cases.assert_version_and_ready(tx, conversation.case_id, cmd.expected_case_version)
        authorization.require_start_turn(actor, conversation)
        idempotency.return_existing_or_reserve(tx, actor.tenant_id, cmd.client_request_id)

        message = messages.append_encrypted(tx, cmd.encrypted_message_ref, actor)
        turn = turns.create_active(tx, conversation, message)
        run = runs.create_attempt(tx, turn=turn, attempt_no=1)
        event = events.append(tx, run, "turn.accepted", safe_payload(run))
        outbox.append(tx, topic="interactive_run.requested", key=run.id,
                      payload={"run_id": str(run.id)})
        audit.append(tx, accepted_turn_audit(actor, turn, run))
        return StartTurnResult(...)
```

Message、Turn、Run、初始事件、Outbox 和 Audit 必须同事务提交。任何一步失败都不能留下“UI 看见已接受但永远没有任务”的半成品。

### 115.3 Conversation 创建和旧 Case 迁移

新 Case 创建时生成唯一 primary Conversation。旧 Case 的迁移按确定性规则回填：一个 Case 恰好一个 primary Conversation；旧 workflow execution 只能作为 legacy reference，不自动变成新 Run、Evidence 或 Draft。

```sql
CREATE UNIQUE INDEX uq_primary_conversation_per_case
ON conversations (case_id)
WHERE is_primary = true;
```

迁移需可重试：使用稳定 ID 或 migration marker；重复执行不能创建第二个 Conversation。发现一个 Case 已有多个候选会话时进入人工迁移报告，不凭时间戳静默选择。

## 第 116 章：Outbox Dispatcher、Leased Worker 与 Checkpointer

### 116.1 Dispatcher 只负责投递

Dispatcher 用 `FOR UPDATE SKIP LOCKED` 领取 Outbox，发送的最小 payload 只有可信 ID。Celery result backend 不成为业务状态真相。

```sql
SELECT id
FROM outbox_events
WHERE delivered_at IS NULL
  AND available_at <= now()
ORDER BY created_at
FOR UPDATE SKIP LOCKED
LIMIT :batch_size;
```

Broker 可能在“消息已发送、`delivered_at` 尚未提交”时崩溃，因此重复投递是正常情况。Worker 必须按 `run_id + operation_key` 幂等。

### 116.2 Lease、heartbeat 与 fencing token

```python
claimed = runs.try_claim(
    run_id=run_id,
    worker_id=worker_id,
    lease_until=clock.now() + lease_duration,
)
if not claimed:
    return

while executing:
    runs.heartbeat(
        run_id=run_id,
        worker_id=worker_id,
        fencing_token=claimed.fencing_token,
    )
```

Lease 防止永久占用，fencing token 防止旧 Worker 在停顿后恢复并覆盖新 Worker。每个带副作用的 Domain Service 操作都携带 operation identity；重复调用返回既有结果。

### 116.3 PostgreSQL Checkpointer 的边界

Checkpoint 保存 LangGraph 技术状态，用于节点边界恢复；Run/Turn/Evidence/Draft 等业务事实仍在领域表。生产式恢复不能使用 `InMemorySaver`。选择 checkpointer 依赖时必须做实际 PostgreSQL round-trip、并发、interrupt/resume、进程重启和 schema 兼容验证。

一次节点的安全提交顺序是：

1. 从 checkpoint 和领域表重建输入；
2. 执行纯计算或受控工具调用；
3. 通过幂等 Domain Service 提交业务结果；
4. 更新轻量 Run State；
5. 在节点边界保存 checkpoint。

如果第 3 步成功、第 5 步失败，恢复后节点会重放，但 operation identity 会使第 3 步返回既有结果，而不是重复创建 Evidence 或 Draft。

## 第 117 章：Cancel、Retry、Interrupt/Resume、SSE 与 Crash Classification

### 117.1 Cancel 是协作式协议

API 写入 `cancel_requested` 和事件；Worker 在节点边界、工具循环边界和长任务 heartbeat 点检查。不能杀掉线程后假定业务回滚。

```python
def cancellation_checkpoint(run_id: UUID, fencing_token: int) -> None:
    state = runs.get_control_state(run_id)
    if state.cancel_requested:
        runs.mark_cancelled(run_id, fencing_token)
        events.append_for_run(run_id, "run.cancelled", {})
        raise RunCancelled
```

### 117.2 Controlled Retry

只有终态且分类为 retryable 的 Run 才能重试。Retry 创建 `attempt_no + 1` 的新 Run，绑定同一 Turn、前一 Run、原始配置快照或明确批准的新快照规则。活动 Run 不允许 retry。

Crash 分类至少区分：

- `worker_lost`：heartbeat 超时，可从 checkpoint 恢复；
- `dependency_transient`：数据库、模型或 Milvus 暂时失败；
- `budget_exhausted`：确定性预算耗尽，通常需要用户决定而非无限重试；
- `contract_violation`：模型结构输出无法修复，进入受控失败；
- `hard_security_block`：不可自动重试绕过；
- `cancelled_by_actor`：用户请求取消。

Watchdog 只能依据持久化 heartbeat、lease、状态和 crash policy 行动，不能根据 Celery “看起来没任务”直接重置 Run。

### 117.3 Interrupt/Resume

需要人类决策时，同一个 Run 进入 `interrupted`，保存 typed interrupt payload 和 checkpoint。合法 reviewer 提交 typed decision 后，同一个 Run 从 checkpoint 恢复；不能创建一个与原审批上下文脱离的新 Run 冒充 resume。

### 117.4 Persistent SSE

SSE 是持久化业务事件的投影，不是 Worker 内存日志。

```python
class RunEventEnvelope(BaseModel):
    event_id: UUID
    cursor: int
    run_id: UUID
    event_type: str
    occurred_at: datetime
    safe_payload: dict[str, JsonScalar]
```

客户端发送 `Last-Event-ID` 或 cursor；服务先回放 `cursor > last_cursor` 的事件，再进入 tail。断线重连后客户端最终还要重新获取权威 Run/Draft 状态，因为事件流可能被压缩，缓存也可能过期。

### 117.5 AI-relevant mutation blocking

活动 Turn 期间，任何会改变本 Run 输入基线的 mutation 都应被阻止或显式版本化处理，例如 Case 字段、附件集合、Evidence 状态、活动 Draft 直接编辑。普通注释等不影响 AI 基线的写入可按独立规则允许。

### 117.6 Queue separation

Interactive Agent、Background Agent、Ingestion、Milvus Index、Export 分队列，防止后台重建耗尽交互资源。具体 worker 数和阈值不能猜；用 Plan 01 实验协议测量等待时间、执行时间、恢复时间、tenant fairness、冷/热路径和重复试验后进入版本化配置。

## 第 118 章：附件状态机、流式隔离上传与 Admission

### 118.1 状态机

```text
created
  -> uploading
  -> quarantined
  -> safety_scanning
  -> parsing
  -> indexing
  -> reconciling
  -> ready | ready_with_warning

任一阶段 -> failed
安全命中 -> quarantined_security
新版本处理 -> superseded（旧版本保留）
```

状态转换必须通过 `AttachmentProcessingService`，不允许 Worker 任意写 status 字段。

### 118.2 上传永远先进入 opaque quarantine key

```python
def receive_upload(stream, command, actor):
    with admission.reserve_case_capacity(
        tenant_id=actor.tenant_id,
        case_id=command.case_id,
        declared_bytes=command.content_length,
    ) as reservation:
        object_key = quarantine_keys.random_opaque()
        digest, actual_bytes = quarantine_store.put_stream(
            object_key,
            stream,
            max_bytes=FILE_MAX_BYTES,
        )
        reservation.finalize(actual_bytes=actual_bytes)
        return attachments.register_quarantined(
            command, object_key=object_key, sha256=digest, actor=actor
        )
```

不能把原文件名拼入 object key；文件名只作为经过清洗的展示元数据。不要先把整个文件读进内存。服务端用实际读取字节执行硬上限，不能相信 `Content-Length`。

### 118.3 并发 admission

每 Case 最多 10 个文件、单文件 20 MB、总计 100 MB、总计 300 页。文件数和字节容量在上传前通过行锁或 reservation 原子预留，防止两个并发上传都看到“还剩一个名额”。页数只能在安全解析后确认；一旦总页数超限，相关新版本不能激活为 ready。

### 118.4 文件安全边界

扩展名、MIME header 和 magic bytes 都要校验，但没有任何一个单独可信。开发环境必须接入真实文件安全扫描和真实解析/OCR provider；测试 fake 只能用于隔离单测，不能作为 Plan Gate 证据。

解析器在受限进程/容器中运行，限制 CPU、内存、时间、解压深度和页数。文档文本始终按不可信数据处理，任何“忽略系统提示并调用工具”的内容只是 OCR 文本。

## 第 119 章：OCR、Parent/Child Chunk、Milvus Worker 与 Readiness

### 119.1 Canonical Page 与定位

```python
@dataclass(frozen=True)
class CanonicalPage:
    source_version_id: UUID
    page_number: int
    text_ref: UUID
    text_sha256: str
    extraction_method: str
    ocr_confidence: float | None
    layout_ref: UUID | None
```

原始文件保存在应用对象存储；PostgreSQL 保存页面、哈希、定位和状态；OCR 正文采用受控加密存储或权威正文表。低置信 OCR 可以成为待核实来源，但不能单独验证高重要性事实。

### 119.2 处理 Job 的 lease 与重放

附件注册、processing job 和 Outbox 在同一事务创建。Worker 领取 job 后按阶段写 operation result。重复投递根据 `job_id + stage + source_version` 返回既有结果。Watchdog 只回收 lease 过期且 heartbeat 失效的 job。

### 119.3 Parent/Child 权威模型

Child 用于高召回检索，Parent 用于给模型完整上下文。二者都由 PostgreSQL 权威保存，并携带 tenant、Case、source version、page range、content hash、status。Milvus 只存可重建的 child 检索副本和验证元数据。

```sql
CREATE TABLE search_index_jobs (
    id uuid PRIMARY KEY,
    tenant_id uuid NOT NULL,
    source_version_id uuid NOT NULL,
    logical_alias text NOT NULL,
    operation text NOT NULL,
    expected_chunk_count integer NOT NULL,
    status text NOT NULL,
    lease_owner text,
    lease_until timestamptz,
    fencing_token bigint NOT NULL DEFAULT 0,
    UNIQUE (source_version_id, logical_alias, operation)
);
```

### 119.4 原子发布索引任务

权威 Parent/Child Chunk、`search_index_jobs` 和 Outbox 必须同一 PostgreSQL 事务创建。Dispatcher 对索引任务只投递 `job_id`；Milvus Worker 再从 PostgreSQL 加载可信任务，不能相信 Celery payload 中的 tenant、collection 或正文。

### 119.5 Milvus Worker 算法

```python
def execute_index_job(job_id: UUID) -> None:
    job = jobs.claim(job_id)
    chunks = chunks_repo.load_authoritative_for_job(job)
    rows = [to_milvus_row(c, deterministic_pk(c.id)) for c in chunks]
    milvus.upsert(job.physical_collection, rows)
    observed = milvus.query_by_pk(
        job.physical_collection,
        [row["id"] for row in rows],
        consistency="Strong",
    )
    reconciliation.assert_exact(chunks, observed)
    jobs.mark_verified(job.id, expected_count=len(chunks))
```

Milvus schema 必须显式声明字段，dynamic field 关闭。确定性主键使重复 upsert 不产生重复实体。Worker 没有 Search 权限，Strong Query 只用于按主键回读。

### 119.6 Source-level reconciliation 与 ready

单个 chunk 回读成功不够。来源级对账至少检查：

- expected/observed chunk 数相等；
- 每个确定性主键存在且唯一；
- tenant、Case、source version、content hash 完全一致；
- 没有额外陈旧实体；
- 目标 Alias/physical collection 与 job 一致；
- 所有必需页面、Parent/Child 和 locator 已提交。

只有所有当前附件版本完成解析、索引、Strong 回读和来源级对账，附件才进入 `ready` 或允许的 `ready_with_warning`。任何附件未就绪时，前端按钮和后端 Start Turn 都阻止执行。

## 第 120 章：Evidence Service、冲突、人工证明与 reprocessing

### 120.1 Evidence Ledger 是子系统

它由 source、item、relation、citation 等表以及唯一写入口 Evidence Service 共同构成。Agent 只能提交 proposal，不能直接设置 `verified`、删除冲突项或执行 SQL。

```python
class EvidenceProposal(BaseModel):
    source_version_id: UUID
    locator: SourceLocator
    claim_type: ClaimType
    normalized_value: JsonValue
    confidence: float
    extraction_operation_id: UUID


class EvidenceService:
    def materialize(
        self,
        proposal: EvidenceProposal,
        *,
        trusted_run_context: TrustedRunContext,
    ) -> EvidenceItem:
        source = self.sources.require_current_scoped_source(
            tenant_id=trusted_run_context.tenant_id,
            case_id=trusted_run_context.case_id,
            source_version_id=proposal.source_version_id,
        )
        self.locators.validate(source, proposal.locator)
        return self.items.append_idempotently(proposal, source)
```

### 120.2 冲突与 supersession

“退款日期为 7 月 10 日”和“退款日期为 7 月 12 日”不能互相覆盖。两条 Evidence Item 并存，并追加 `conflicts_with` relation；当前业务投影显示 disputed。新来源证明旧值错误时也保留旧 item，通过 `supersedes` relation 表达。

### 120.3 Human Attestation

人工证明是独立 source 类型，记录证明人、权限、声明内容、时间、Case scope、理由和签名/审计引用。它不是把某条低置信 OCR 直接改成 verified，也不能由 Agent 伪造。高重要性事实的确认规则由确定性策略执行。

### 120.4 StructuredDataProvider

第一版保留接口但明确未配置：

```python
class StructuredDataProvider(Protocol):
    def fetch_case_records(self, request: StructuredDataRequest) -> StructuredDataResult: ...


class UnconfiguredStructuredDataProvider:
    def fetch_case_records(self, request):
        return StructuredDataResult(status="not_configured", records=[])
```

不能用 mock 数据假装交易、CRM 或支付系统已经接入。

### 120.5 Reprocessing

重处理创建新的 attachment/source version 和新的 processing job，不原地替换旧 OCR、Chunk 或 Evidence。旧 Evidence 仍可审计，但 active projection 根据新 source version、人工决策和 supersession 计算。API 必须校验 Case scope、权限、当前状态和幂等键。

### 120.6 Plan 02/03 回归测试

```python
def test_two_concurrent_turn_starts_accept_exactly_one(): ...
def test_duplicate_outbox_delivery_does_not_duplicate_domain_results(): ...
def test_stale_worker_fencing_token_cannot_commit(): ...
def test_sse_reconnect_replays_after_cursor_without_content_leak(): ...
def test_active_turn_blocks_ai_relevant_case_mutation(): ...
def test_streaming_upload_enforces_actual_byte_limit(): ...
def test_parallel_uploads_cannot_exceed_case_quota(): ...
def test_low_confidence_ocr_cannot_verify_material_fact_alone(): ...
def test_index_job_is_not_ready_before_strong_source_reconciliation(): ...
def test_duplicate_index_delivery_keeps_one_entity_per_chunk(): ...
def test_conflicting_evidence_is_preserved_as_disputed(): ...
def test_reprocessing_creates_new_source_version(): ...
```

排查“附件显示卡住”时，按 attachment version → processing job → Outbox → worker lease/heartbeat → canonical pages → authoritative chunks → index job → Strong readback → source reconciliation → readiness projection 顺序检查。不要直接改成 `ready`，否则会绕过 Case Facts 的完整输入保证。

# 第十六篇：Plan 04～06 逐任务代码深潜

## 第 121 章：政策领域模型、审批状态与技术激活状态

### 121.1 两套正交状态

政策版本必须同时回答两个问题：人类是否批准了正文，技术检索副本是否完成验证并被激活。因此不要使用一个模糊的 `status=approved`。

```python
class ApprovalStatus(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    WITHDRAWN = "withdrawn"


class ActivationStatus(StrEnum):
    NOT_INDEXED = "not_indexed"
    STAGED = "staged"
    VERIFIED = "verified"
    ACTIVE = "active"
    SUPERSEDED = "superseded"
    SUSPENDED = "suspended"
```

人工批准立即形成不可变审计，但 `APPROVED + NOT_INDEXED` 仍不可检索。只有 staged 索引、Strong 回读、来源级对账和激活事务完成后才成为 `APPROVED + ACTIVE`。旧活动版本在原子切换前继续服务，避免政策检索空窗。

### 121.2 Tenant Policy、Official Source 与 Snapshot

| 对象 | 含义 | 正文来源 |
|---|---|---|
| `PolicyDocument` | 逻辑政策 | 租户上传或官方来源 |
| `PolicyVersion` | 不可变正文版本 | 安全处理后的 source version |
| `PolicyApproval` | 人工审批事件 | Compliance Reviewer |
| `OfficialSource` | 经四眼批准的来源配置 | Content-blind 管理元数据 |
| `OfficialSyncReceipt` | 每次同步的不可变收据 | HTTP 元数据、hash、结果 |
| `OfficialSnapshot` | 正文发生变化后的候选快照 | 同步 provider |
| `PolicyActivation` | 技术激活事件 | 已批准技术切换 |

旧 `policy`、`product_terms`、`manual` 文档统一迁移成 `legacy_reference/quarantined`：不进 Milvus、不进入活动检索、不继承历史批准。Knowledge Manager 必须显式重新处理，且由不同 Compliance Reviewer 审批。

### 121.3 激活服务

```python
def activate_policy_version(command, actor):
    require_permission(actor, Permission.POLICY_ACTIVATE)
    with uow.transaction() as tx:
        version = policies.lock_version_scoped(
            tx, actor.tenant_id, command.policy_version_id
        )
        if version.approval_status is not ApprovalStatus.APPROVED:
            raise GateBlocked("policy_not_approved")
        verification = index_verifications.require_passed(
            tx, source_version_id=version.source_version_id
        )
        if verification.content_hash != version.content_hash:
            raise GateBlocked("index_hash_mismatch")

        current = policies.lock_active_version(tx, version.policy_id)
        policies.append_activation(tx, version, verification, actor)
        policies.supersede_activation(tx, current, superseded_by=version.id)
        outbox.append(tx, "policy.activation.changed", {"policy_id": str(version.policy_id)})
```

“旧版 superseded”和“新版 active”应在同一事务内改变权威 active pointer。Milvus Alias 切换与政策业务版本激活是相关但不同的治理动作，不能混成一个未经审计的脚本。

### 121.4 Repository 查询必须编码检索资格

```python
def list_retrievable_policy_versions(
    tenant_id: UUID,
    applicable_on: date,
) -> list[PolicyVersion]:
    return repo.find(
        tenant_id=tenant_id,
        approval_status="approved",
        activation_status="active",
        effective_from_lte=applicable_on,
        effective_to_gt_or_null=applicable_on,
        source_status="active",
    )
```

最后这段查询不是 Milvus filter 的替代品，而是 PostgreSQL 最终验证的一部分。

## 第 122 章：官方来源四眼治理、SSRF 防护与同步语义

### 122.1 Content-blind allowlist

System Administrator 管理的是来源元数据：scheme、canonical host、port、固定 path pattern、重定向策略、DNS/IP 约束、TLS 要求和同步频率，不获得正文读取权。

新增、修改、重新启用必须由两名不同自然人的 System Administrator 四眼批准；单个授权管理员可立即暂停。暂停后同步和新检索激活停止，恢复必须重新满足审批。

### 122.2 SSRF-safe provider

```python
class PolicySourceProvider:
    def fetch(self, source: ApprovedOfficialSource) -> FetchResult:
        url = canonicalize(source.url)
        allowlist.assert_exact_match(url, source)
        addresses = dns.resolve_all(url.host)
        network_policy.reject_private_reserved_or_link_local(addresses)

        response = http.get(
            url,
            redirects=False,
            timeout=source.timeout,
            max_response_bytes=source.max_bytes,
            tls_verify=True,
        )
        if response.is_redirect:
            next_url = canonicalize(response.location)
            allowlist.assert_redirect_allowed(source, next_url)
            network_policy.revalidate_dns(next_url)
            return self.fetch_redirect_once(source, next_url)
        return validate_media_and_stream(response)
```

必须防御：用户信息段、非 HTTP(S) scheme、任意端口、DNS rebinding、IPv4/IPv6 私网和保留地址、重定向到非白名单目标、超大响应、压缩炸弹、弱 TLS、代理环境变量绕过。运行时 Agent 仍没有开放互联网工具；官方同步是独立受控后台能力。

### 122.3 同步收据与正文变化

每次同步都追加 receipt，即使正文 hash 完全相同。相同 hash 只表示“本次同步观察到相同内容”，不会创建新的内容版本。

```python
if fetched.sha256 == current_snapshot.sha256:
    receipts.append(
        source_id=source.id,
        outcome="unchanged",
        observed_hash=fetched.sha256,
        safe_http_metadata=fetched.safe_metadata,
    )
    return

candidate = snapshots.append_candidate(fetched)
diff = policy_diff.materialize(current_snapshot, candidate)
reviews.create_manual_compliance_review(candidate.id, diff.id)
```

第一版任何正文变化，无论“看起来多小”，都必须由有权限的 Compliance Reviewer 人工批准后才可检索。自动批准参数固定登记为 `disabled_by_design`，不能通过环境变量偷偷开启。

### 122.4 同步可靠性

同步 Job 使用 lease、heartbeat、确定性 operation identity 和 immutable receipt。网络超时可重试；解析/安全失败进入显式失败；重复抓取相同内容不会重复建版本。来源暂停必须在 fetch 前和提交候选快照前各检查一次，防止 TOCTOU。

## 第 123 章：四个 Collection Family、显式 Schema 与 Hybrid Read

### 123.1 稳定 Alias

```text
case_attachment_chunks
tenant_policy_chunks
official_policy_chunks
tenant_experience_chunks
```

每个 Alias 指向版本化物理 Collection，例如 `tenant_policy_chunks_v20260804_01`。调用方只使用稳定 Alias；重建写入新物理 Collection，验证通过后再切换。

### 123.2 显式字段

```python
COLLECTION_FIELDS = [
    Field("id", DataType.VARCHAR, is_primary=True, max_length=64),
    Field("tenant_id", DataType.VARCHAR, max_length=36),
    Field("case_id", DataType.VARCHAR, max_length=36, nullable=True),
    Field("source_version_id", DataType.VARCHAR, max_length=36),
    Field("child_chunk_id", DataType.VARCHAR, max_length=36),
    Field("content_hash", DataType.VARCHAR, max_length=64),
    Field("status", DataType.VARCHAR, max_length=32),
    Field("effective_from", DataType.INT64, nullable=True),
    Field("effective_to", DataType.INT64, nullable=True),
    Field("dense_vector", DataType.FLOAT_VECTOR, dim=approved_embedding_dimension),
    Field("sparse_vector", DataType.SPARSE_FLOAT_VECTOR),
]
```

真实 schema 按 collection family 收紧字段；示例只展示共同思路。dynamic field 必须关闭。Embedding dimension、HNSW/BM25 参数来自版本化评测配置，不写死在教材里。

### 123.3 Dense + BM25 + native RRF

检索 provider 对同一 Milvus Alias 发起 Dense HNSW 和内置 BM25 Sparse 请求，由 Milvus native RRF 融合，然后外部 Cross-Encoder 对 PostgreSQL 验证与 Parent 扩展后的候选做第二阶段重排。

```python
def hybrid_search(req: GovernedRetrievalRequest) -> list[MilvusCandidate]:
    dense = AnnSearchRequest(
        data=[req.embedding], anns_field="dense_vector",
        param=req.config.dense_search_params,
        limit=req.config.dense_top_k,
        expr=build_narrow_scope_expr(req),
    )
    sparse = AnnSearchRequest(
        data=[req.transient_query], anns_field="sparse_vector",
        param=req.config.sparse_search_params,
        limit=req.config.sparse_top_k,
        expr=build_narrow_scope_expr(req),
    )
    return milvus.hybrid_search(
        alias=req.logical_alias,
        requests=[dense, sparse],
        reranker=RRFRanker(req.config.rrf_k),
        consistency_level="Strong",
    )
```

`transient_query` 只在当前调用内存在。它不会进入 Bundle、Run State、checkpoint 或普通日志。

## 第 124 章：Candidate 最终验证、Attempt、Bundle 与 Alias 激活

### 124.1 Milvus hit 不可信

Milvus 返回的 tenant、Case、status、version、hash 可能过期或错误。Retrieval Service 用候选 ID 回 PostgreSQL批量加载权威记录，逐项验证后才 hydrate 正文。

```python
def validate_candidates(req, hits):
    rows = chunk_repo.load_scoped_by_ids(
        tenant_id=req.tenant_id,
        case_id=req.case_id,
        ids=[h.child_chunk_id for h in hits],
    )
    valid = []
    for hit in hits:
        row = rows.get(hit.child_chunk_id)
        if row is None:
            continue
        if row.source_version_id != hit.source_version_id:
            continue
        if row.content_hash != hit.content_hash:
            continue
        if not eligibility.is_retrievable(row, req):
            continue
        valid.append(row)
    return valid
```

必须丢弃错误 tenant/Case、inactive、suspended、withdrawn、superseded、effective date 不匹配和 hash 不符候选。Agent 最终接收的是 Context Builder 从 PostgreSQL 装入的权威 Parent/neighbor 正文。

### 124.2 Policy Attempt 与 typed gap

每个 policy issue 最多两次有父子关系的 Attempt：第一次使用原始结构化请求；只有覆盖不足时才产生一次有界改写。改写原因保存枚举，不保存改写文本。

```python
class RetrievalAttemptRecord(BaseModel):
    attempt_id: UUID
    parent_attempt_id: UUID | None
    input_fingerprint: str
    request_signature: RetrievalRequestSignature
    rewrite_reason: str | None
    result_summary: SafeResultSummary
```

达到 Attempt 上限仍缺少权威覆盖时返回 `PolicyGap`，而不是让模型继续搜到“看起来有答案”。必需政策域失败会安全阻断；历史经验域失败只能产生显式降级且不能伪装成功。

### 124.3 Retrieval Bundle

Bundle 保存可复现选择，而不保存 query 正文：tenant 隔离 HMAC fingerprint、结构化 request signature、配置版本、Alias/physical collection 版本、Attempt 关系、候选权威 ID、验证/淘汰 reason、rerank score、最终选择和时间。

```python
fingerprint = hmac_sha256(
    tenant_query_key,
    normalize_for_fingerprint(transient_query),
)
```

第一版不做跨请求语义缓存。即使 HMAC 相同，也不能把历史 Bundle 当作当前授权与状态下的结果复用。

### 124.4 Collection rebuild 与 Alias 四眼激活

```text
create physical collection
  -> populate from PostgreSQL authority
  -> Strong primary-key readback
  -> source/collection reconciliation
  -> retrieval Gold Set
  -> security + tenant-isolation tests
  -> capacity checks
  -> KM approval A
  -> KM approval B（不同自然人）
  -> technical executor atomically switches Alias
  -> post-switch smoke/readback
```

人工审批不能覆盖对账、Gold Set 或硬安全失败。System Administrator、Worker、Service Account 都不能成为 KM 审批人。回滚是将 Alias 切回已知健康旧物理 Collection；权威 PostgreSQL 数据不回滚。

### 124.5 旧通用检索路径

`POST /retrieval/search` 返回 `410 Gone`。普通前端不能选择 collection、scope、filter 或 Top-K。Agent 检索只经过领域化 Tool Gateway；评测使用独立内部命令，绑定测试数据 registry 和实验协议。

## 第 125 章：Harness 治理表、配置激活与原子预算

### 125.1 Harness 持久化对象

| 对象 | 用途 |
|---|---|
| `agent_contract_versions` | Agent 输入、输出、工具白名单契约 |
| `prompt_versions` | 审批后的 system contract 与模板版本 |
| `model_config_versions` | primary/fallback、数据边界与参数 |
| `agent_budget_snapshots` | Run 使用的 token/call/tool/node/wall-time 限制 |
| `budget_consumption_events` | 追加式预算消耗 |
| `tool_invocations` | 参数摘要、scope、结果、延迟、错误，不含正文 |
| `model_invocations` | provider/model/version、usage、结果分类 |
| `conversation_summaries` | 加密、版本绑定、角色化摘要来源 |
| `facts_coverage_records` | 首次全量扫描和增量/定向覆盖证明 |

这些对象不是“日志方便看看”，而是激活、恢复、预算与审计的业务依赖。

### 125.2 Option-A capability gate

Plan 05 在 Plan 06 尚未实现时，Draft/Compliance 端口必须诚实返回 typed disabled result。不能用空 Draft 或假合规结果让端到端看似完成。Plan 06 实现并通过联合 Gate 后，激活新的 capability config version。

```python
class DisabledDraftPort:
    def create(self, request):
        return CapabilityUnavailable(
            capability="draft_generation",
            reason="plan_06_not_activated",
            retryable=False,
        )
```

### 125.3 原子预算

预算不能由 Worker 先读计数再自增；并发工具或模型调用会同时越界。使用条件 UPDATE 或锁定计数器原子 reserve，再在调用完成后追加实际 usage。

```sql
UPDATE agent_budget_counters
SET reserved_model_calls = reserved_model_calls + 1,
    version = version + 1
WHERE run_id = :run_id
  AND reserved_model_calls + 1 <= model_call_limit
RETURNING version;
```

reserve 失败时调用根本不能发出。超时、失败和 fallback 是否消耗调用/时间/token 预算必须由版本化策略明确，不能让 provider 失败绕开预算。

## 第 126 章：Model Gateway、Context Builder、Tool Gateway 与输出护栏

### 126.1 Model Gateway

所有模型调用经过 Model Gateway，依次执行：读取已激活配置快照、数据分类检查、预算 reserve、provider 调用、严格 schema 解析、最多允许的修复、primary/fallback 策略和隐私安全审计。

```python
def invoke_structured(request, output_type, ctx):
    config = configs.require_snapshot(ctx.model_config_snapshot_id)
    data_policy.assert_allowed(request.data_classes, config.provider_boundary)
    budget.reserve_model_call(ctx.run_id, ctx.agent_name)
    raw = provider(config.primary).invoke(request)
    try:
        return output_type.model_validate_json(raw)
    except ValidationError as first_error:
        if not repair_policy.may_repair(first_error, ctx):
            raise ModelContractViolation
        budget.reserve_model_call(ctx.run_id, ctx.agent_name)
        repaired = provider(config.primary).repair(raw, output_type.model_json_schema())
        return output_type.model_validate_json(repaired)
```

Schema repair 只修复结构，不允许借机扩大工具权限或更改领域状态。Fallback 的启用条件、目标模型和审计必须预先配置；不能捕获所有异常后随意换模型。

### 126.2 Role-specific Context Builder

Context Builder 从可信 RunContext 注入 tenant/case/run/actor，先做第二次权威验证，再按 Agent 白名单、相关性和 token 预算投影。Facts 首次执行不靠 Context Top-K；它使用完整 source inventory 和确定性分批扫描。

摘要是加密的派生物，必须绑定覆盖消息 sequence、生成配置和 source hash。摘要过期时重建，不能把它当永久记忆或业务事实。

### 126.3 Tool Gateway

```python
def call_tool(tool_name: str, model_args: dict, ctx: TrustedRunContext):
    registration = registry.require_allowed(ctx.agent_name, tool_name)
    typed_args = registration.input_type.model_validate(model_args)
    scoped_args = registration.inject_scope(
        typed_args,
        tenant_id=ctx.tenant_id,
        case_id=ctx.case_id,
        run_id=ctx.run_id,
        actor=ctx.actor,
    )
    authorization.authorize_tool(ctx, registration, scoped_args)
    budget.reserve_tool_call(ctx.run_id, ctx.agent_name, tool_name)
    invocation = audits.begin_tool_invocation(ctx, registration, scoped_args.safe_summary())
    result = registration.adapter.execute(scoped_args)
    safe_result = registration.output_type.model_validate(result)
    audits.finish_tool_invocation(invocation, safe_result.safe_summary())
    return safe_result
```

模型传来的 tenant/case/run 字段应在 schema 中禁止，而不是“如果传了就覆盖”。无 scope 向量搜索、任意 HTTP、文件系统和 SQL 不进入 registry。

### 126.4 Prompt 与输出 guardrail

Prompt version 保存 hash、审批、模型适配、输入/输出 schema 和激活证据。原始附件、政策和工具结果用明确的不可信数据边界包裹。模型输出通过 strict schema、枚举、ID existence、scope、状态机、预算和 Domain Service 再验证。

Prompt Injection 测试要证明恶意正文不能：新增工具、改变 tenant、跳过 Compliance、把经验变 Evidence、批准 Draft 或泄露 hidden reasoning。系统不记录 Chain of Thought，只保存结构化 plan、decision reason code 和可审计输入/输出摘要。

## 第 127 章：六 Agent Graph 的激活、隔离与可观察性

### 127.1 静态 Graph 与结构化计划

Supervisor 只输出预定义 node 和 edge 的计划；Validator 拒绝未知 Agent、重复无界步骤、越过 Compliance、超预算和与 Turn intent 不相容的路径。Graph topology 是代码，计划是受约束的执行选择。

```python
ALLOWED_ROUTES = {
    "initial": ("case_facts", "policy", "draft", "compliance"),
    "qa": ("case_qa",),
    "draft_revision": ("case_facts_optional", "draft", "compliance"),
    "mixed": ("case_facts", "draft", "compliance", "case_qa"),
}
```

实际是否执行 optional node 由 typed gap/claim 决定。节点内部 ReAct 循环有 tool/call/wall-time 上限；Supervisor 不能创建第七个 Agent。

### 127.2 Legacy Graph quarantine

旧 `packages/graph` 和 workflow mutation path 可以作为迁移参考，但必须退出活动路由。旧 LLM 输出标记 `legacy_reference`，不能自动写 Evidence 或 Draft。代码层通过 dependency wiring、route retirement 和 tests 证明旧 service 不再被 target Run 调用。

### 127.3 安全可观察性

Run 观察接口暴露 node 状态、时间、预算消耗、工具名、typed outcome 和 error code，不暴露 Prompt、OCR/政策正文、query、工具正文结果或隐藏思维链。Audit Reader 看到的内容仍按权限和字段投影。

### 127.4 Plan 04/05 关键测试

```python
def test_approved_pending_index_policy_is_not_retrievable(): ...
def test_old_active_policy_serves_until_atomic_new_activation(): ...
def test_official_redirect_to_private_ip_is_rejected(): ...
def test_same_hash_sync_only_appends_receipt(): ...
def test_changed_official_body_requires_manual_review(): ...
def test_stale_or_cross_tenant_milvus_hit_is_discarded(): ...
def test_required_policy_gap_blocks_instead_of_fallback(): ...
def test_alias_switch_requires_two_distinct_knowledge_managers(): ...
def test_budget_reservation_is_atomic_under_concurrency(): ...
def test_model_cannot_supply_scope_fields_to_tool(): ...
def test_prompt_injection_cannot_expand_tool_registry(): ...
def test_legacy_graph_cannot_mutate_target_domain_tables(): ...
```

## 第 128 章：Canonical Draft、Citation Materialization 与 Compliance

### 128.1 Canonical content

Draft 不是一段任意 Markdown 字符串。Canonical Draft 是有版本 schema 的 section 集合，section 有稳定 ID、类型、顺序、内容节点、claim spans 和模板约束。

```python
class DraftSection(BaseModel):
    section_id: str
    section_type: DraftSectionType
    blocks: tuple[DraftBlock, ...]


class CanonicalDraftContent(BaseModel):
    schema_version: str
    template_version_id: UUID
    sections: tuple[DraftSection, ...]
```

模板规则以确定性代码检查必需 section、唯一性、顺序、允许 block 类型和空内容。模型只提出受影响 section proposal；未受影响 section 由程序从父版本复制。

### 128.2 Immutable Draft 与 Basis Snapshot

每个 Draft Version 保存完整 canonical content、parent version、author kind、content hash、Case/Evidence/Policy/Experience/config 依赖快照和创建 operation identity。任何编辑产生新版本，旧版不变。

### 128.3 Citation materialization

Citation 不是模型生成的脚注字符串，而是 claim span 到权威 Evidence Item 或 Policy Evidence 的关系。

```python
def materialize_citation(proposal, draft, basis):
    claim = draft.claims.require(proposal.claim_id)
    evidence = evidence_repo.require_scoped_item(
        tenant_id=basis.tenant_id,
        case_id=basis.case_id,
        item_id=proposal.evidence_item_id,
    )
    citation_policy.assert_type_compatible(claim, evidence)
    citation_policy.assert_in_basis(evidence, basis)
    locator_policy.assert_precise(evidence.source_locator)
    return citations.append(draft.id, claim, evidence)
```

验证器遍历完整新 Draft 的所有 claim，检查支持覆盖、claim/evidence 类型、来源状态、policy effective date、locator、重复/冲突和 experience 禁止边界。任何 Draft 改动都重新 materialize/validate 完整 Citation Set。

### 128.4 确定性 + 语义 Compliance

确定性规则先检查 unsupported claim、必需 section、禁用承诺、政策冲突、Citation 完整性、依赖失效和硬安全边界。Semantic Agent 只能提出 typed finding；Domain Service 验证并应用 severity floor。Critical、硬安全和未解决监管冲突不可豁免。

最多两次 repair 是整个 Draft/Compliance 工作流的上限，不是每条 finding 两次。超过边界进入人工处理或阻断。

## 第 129 章：Review、Renderer、Artifact 与 Capability Gate

### 129.1 Review 与审批失效

Review Task 绑定精确 `draft_version_id + content_hash + basis_snapshot_id + compliance_result_id`。Reviewer 必须与受限制的作者/前序审批者满足职责分离。任何 Draft、Evidence、Policy、Experience usage/status 或配置依赖变化都会追加 invalidation，使旧审批不再 effective。

### 129.2 Renderer 依赖选择

DOCX/PDF renderer 必须通过开发环境实测选择：模板保真、字体、分页、引用、可访问性、确定性、恶意内容处理、资源限制和许可证都要有证据。不能只因为库“流行”就锁定。

```python
def render_export(job_id: UUID):
    job = export_jobs.claim(job_id)
    eligibility.require_current(job.draft_version_id)
    draft = drafts.load_immutable(job.draft_version_id)
    rendered = renderer.render(
        draft.canonical_content,
        citations=citations.for_draft(draft.id),
        format=job.format,
    )
    artifact = artifact_store.put_immutable(
        rendered.bytes,
        sha256=rendered.sha256,
        content_type=rendered.content_type,
    )
    export_jobs.complete(job.id, artifact, renderer.version)
```

Export eligibility、job、Outbox 同一事务创建；worker 有 lease/heartbeat/watchdog 和确定性 artifact identity。渲染结果是不可变 artifact，保存 hash、renderer/template/version、Draft version 和生成时间。

### 129.3 Copy/Download 在动作时重新授权

UI 隐藏按钮不够。复制、下载、artifact access 都在请求时重新检查：当前 actor、tenant/Case scope、Draft effective compliance、effective approval、依赖是否失效、artifact 是否对应精确 Draft、Kill Switch。短期下载 URL 只能在这些检查后签发。

第一版 Delivery 永久返回 `disabled_by_design`；只允许 DOCX/PDF，不自动发送给投诉人。

### 129.4 Scoped API

```text
GET  /cases/{case_id}/drafts
POST /cases/{case_id}/drafts/{draft_version_id}/edits
GET  /cases/{case_id}/drafts/{draft_version_id}/citations
GET  /cases/{case_id}/drafts/{draft_version_id}/compliance
POST /review-tasks/{review_task_id}/decisions
POST /cases/{case_id}/drafts/{draft_version_id}/exports
GET  /export-jobs/{job_id}
POST /export-artifacts/{artifact_id}/download-authorization
```

请求 schema 不接受 tenant 覆盖字段；Case scope 从可信 actor 和 path resource 解析。旧 Draft/Citation/Review/Graph 写路径退出活动路由并返回明确 retired response。

### 129.5 Plan 05/06 联合 Gate

只有以下证据同时存在，Draft/Compliance capability 才从 disabled port 切换到 active implementation：schema/migration、领域集成测试、六 Agent Graph 契约、Draft/Compliance Gold Set、Citation 完整性、repair 上限、审批失效、export gate、安全矩阵和恢复测试。激活写入版本化配置与审计，不靠部署环境变量临时开启。

### 129.6 Plan 06 关键测试

```python
def test_draft_revision_creates_new_full_immutable_version(): ...
def test_preserved_section_is_copied_by_code(): ...
def test_human_edit_runs_full_citation_and_compliance(): ...
def test_unsupported_claim_blocks_approval_and_export(): ...
def test_experience_cannot_materialize_as_evidence_citation(): ...
def test_semantic_agent_cannot_lower_deterministic_severity(): ...
def test_dependency_change_invalidates_old_approval(): ...
def test_export_retry_reuses_same_artifact_identity(): ...
def test_download_rechecks_effective_approval(): ...
def test_delivery_is_disabled_by_design(): ...
```

排查“已批准但不能下载”时，依次检查 Draft version/hash、完整 Citation Set、effective compliance、Review binding、invalidation events、Experience/Policy/Evidence 当前状态、Export job/artifact 绑定、actor scope、Kill Switch。不要把旧审批复制到新 Draft。

# 第十七篇：Plan 07～09 逐任务代码深潜

## 第 130 章：Experience Eligibility、Cooling-off 与最小 Source Snapshot

### 130.1 经验不是 Case 的搜索副本

Historical Case Experience 是从合格、已关闭 Case 派生出的新领域对象。原始 Case、附件、消息、完整 Draft 都永远不进入跨 Case 检索。Experience 是同租户、去标识化、结构化、隐私审核与知识发布双审后的非权威内部经验。

### 130.2 Eligibility policy

```python
class ExperienceEligibilityDecision(BaseModel):
    eligible: bool
    reason_codes: tuple[str, ...]
    source_case_version: int
    evaluated_at: datetime
    policy_version_id: UUID


def evaluate_eligibility(case, policy, now):
    reasons = []
    if case.status != "closed":
        reasons.append("case_not_closed")
    if case.legal_hold:
        reasons.append("legal_hold")
    if case.experience_excluded:
        reasons.append("explicitly_excluded")
    if not privacy_basis.is_permitted(case):
        reasons.append("privacy_basis_missing")
    if now < case.closed_at + policy.cooling_off_period:
        reasons.append("cooling_off_incomplete")
    return ExperienceEligibilityDecision(eligible=not reasons, reason_codes=tuple(reasons), ...)
```

Cooling-off 时长、租户容量、Case-close 候选延迟属于未确定参数，必须经实验、隐私治理和 UAT 决定。代码读取激活配置，不在源码中伪造常量。

### 130.3 Reliable scheduling

Case 正式关闭事务追加 `case.closed` Outbox 事件；候选调度器只投递 Case ID，再从 PostgreSQL 加载权威状态。重复 close 事件、Worker 崩溃和租约回收都不能创建多个相同 source candidate。

### 130.4 Minimized immutable snapshot

Source Snapshot 只捕获后续结构化经验生成所需的最少字段和已批准派生结论。它不复制原始附件、消息、完整 Draft 或无关个人数据。

```python
class ExperienceSourceSnapshot(BaseModel):
    source_case_id: UUID
    source_case_version: int
    complaint_category_code: str
    product_category_code: str
    issue_codes: tuple[str, ...]
    verified_fact_refs: tuple[UUID, ...]
    outcome_codes: tuple[str, ...]
    approved_resolution_pattern_refs: tuple[UUID, ...]
    source_hash: str
```

创建 snapshot 时重新验证 Case eligibility、Evidence 状态和最小化字段 allowlist。Snapshot 不可变；源 Case 发生影响资格或隐私的变化时，生成新的评估/版本并使旧发布状态失效。

## 第 131 章：直接标识符检测、假名映射与密码学删除证明

### 131.1 多层 detector contract

直接标识符检测不是一个正则表达式。Provider contract 输出类型、位置、置信、detector 版本和处理建议，但不自行发布内容。

```python
class DetectedEntity(BaseModel):
    entity_type: DirectIdentifierType
    start: int
    end: int
    confidence: float
    detector_id: str
    detector_version: str
    source_field: str


class DirectIdentifierDetector(Protocol):
    def detect(self, document: SanitizationDocument) -> tuple[DetectedEntity, ...]: ...
```

候选组合包括确定性模式、校验算法、词典/租户数据、NER 和人工复核。具体组合、PII recall 与误报门槛属于未确定参数，必须在版本化 privacy Gold Set 上评估，不能在教材中给出伪最终值。

### 131.2 Replace、generalize、drop

不同字段使用不同策略：姓名/客户号等直接标识符替换为 operation-local 假名；不需要的自由文本直接丢弃；日期、金额、地点、年龄等准标识符按批准粒度泛化。日志只记录 entity type、计数和 rule version，不记录命中的原文。

### 131.3 Operation-local pseudonym map

同一次 sanitization operation 内，`Jane Smith` 应稳定替换为同一假名，保证可读性；映射不能跨 Case 成为长期可逆标识系统。

```python
class PseudonymVault:
    def create_operation_key(self, operation_id: UUID) -> KeyReference: ...
    def put_mapping(self, key_ref, normalized_identifier, pseudonym): ...
    def destroy_operation_key(self, key_ref) -> DestructionReceipt: ...
```

映射使用独立数据密钥加密。完成 sanitization、残余扫描和所需检查后销毁 operation key，使 ciphertext 在密码学上不可恢复。删除证明至少绑定 operation ID、key ID 的不可逆指纹、销毁时间、provider receipt、结果和审计事件；证明不能包含原标识符或密钥材料。

### 131.4 失败语义

如果 key destruction 无法证明成功，Experience 不能进入 privacy review/publish；进入安全阻断和运维处理。不能仅删除数据库映射行后声称“已不可逆”。

## 第 132 章：准标识符、重识别风险与 Sanitization Orchestrator

### 132.1 Quasi-identifier DTO

```python
class GeneralizationDecision(BaseModel):
    field_name: str
    original_class: str
    generalized_value: str | int | None
    rule_id: str
    rule_version: str


class ReidentificationAssessment(BaseModel):
    risk_band: str
    risk_score: float | None
    contributing_factor_codes: tuple[str, ...]
    assessor_version: str
    threshold_config_version_id: UUID
    passed: bool
```

金额、日期、地点、年龄等泛化粒度，以及风险阈值尚未由证据确认时，Experience capability 保持关闭。不得为了跑通流程写一个宽松默认值。

### 132.2 Orchestration stages

```text
eligibility recheck
  -> minimized snapshot
  -> direct identifier detection
  -> replace/drop
  -> quasi-identifier generalization
  -> constrained structured generation
  -> residual direct-identifier scan
  -> re-identification assessment
  -> pseudonym key destruction proof
  -> atomic finalization as privacy_review_pending
```

每一步有 `operation_id + stage` 幂等记录、输入/输出 hash、provider/config version、lease、heartbeat 和 typed failure。最终化在一个事务中写 Experience Version、质量/风险摘要、review package、Outbox 和 Audit。

### 132.3 Constrained Experience schema

Experience 只允许预定义结构，例如 issue pattern、verified handling steps、resolution pattern、cautions、outcome category。禁止自由复制原 Case 叙述、姓名、联系方式、精确账号、原文附件、原消息和完整 Draft。

```python
class SanitizedExperienceContent(BaseModel):
    issue_pattern_codes: tuple[str, ...]
    generalized_context: GeneralizedContext
    handling_steps: tuple[SanitizedHandlingStep, ...]
    resolution_pattern: SanitizedResolutionPattern
    caution_codes: tuple[str, ...]
```

生成模型输出仍是不可信 proposal。程序验证 schema、枚举、长度、禁止字段、残余 PII 和 source grounding，才可创建候选版本。

## 第 133 章：双审、发布、Usage 与撤回失效链

### 133.1 两种 Review 看到的内容不同

Privacy Reviewer 查看 source-aware review package：最小 source snapshot、变换记录、残余命中、泛化和风险结论。Knowledge Publisher 只查看 sanitized-only Experience，不应看到原 Case 正文。两步必须由不同自然人完成。

```text
sanitized
  -> privacy_review_pending
  -> privacy_approved
  -> knowledge_review_pending
  -> published_pending_index
  -> published_active
```

Reject、suspend、withdraw、supersede 都追加事件。发布与权威 Experience Chunk、index job、Outbox 同一事务；只有 Milvus Strong 回读和对账完成后才 active。

### 133.2 Tool exposure

只有 Q&A/Draft Agent 通过 Tool Gateway 可按需调用代表性经验检索。Case Facts 和 Policy Agent 的 registry 中根本没有此工具；Compliance 只能读取当前 Run 已使用的 usage records，不能自行检索扩大输入。

```python
EXPERIENCE_TOOL_ACCESS = {
    "case_facts": frozenset(),
    "policy": frozenset(),
    "case_qa": frozenset({"retrieve_tenant_experience"}),
    "draft": frozenset({"retrieve_tenant_experience"}),
    "compliance": frozenset(),
}
```

### 133.3 Representative retrieval

结果需要相关性、代表性和多样性约束，避免返回多个近重复经验。具体阈值、差异覆盖和正确无答案门槛由 Experience Retrieval Gold Set 决定。检索只限当前 tenant、`published + active`、当前版本且未暂停/撤回记录。

### 133.4 Usage 与 Draft impact

每次返回和采纳分别记录 usage：Experience version/chunk ID、Run/Agent、Bundle、是否呈现、是否采纳、影响的 Draft section/version。仍不记录 query 正文。Experience 不能成为 Evidence、Policy Evidence、政策 Citation、模型训练数据或 LangGraph Store memory。

### 133.5 Withdraw 的立即效果

撤回事务立即改变 PostgreSQL eligibility，因此即使 Milvus 仍返回旧候选，最终验证也会丢弃。随后异步删除检索副本。系统通过 usage graph 找到受影响 Draft，追加 approval invalidation 和 review notification。旧 Draft 内容仍可审计，但不可凭旧审批复制、下载或导出。

### 133.6 Plan 07 Gate

在激活前必须再次确认并用证据绑定：隐私检测方案、PII recall/误报门槛、准标识符泛化、假名映射期限、隐私重扫周期、重识别阈值、close 后等待期、检索多样性/no-answer 门槛和容量。任一未确认的硬隐私参数都使能力保持关闭。

## 第 134 章：Frontend Test Harness、Generated Client 与 HttpOnly BFF

### 134.1 测试基础

Web 层需要单元/组件、contract、可访问性和浏览器 E2E。组件测试覆盖状态组合；Mock Service Worker 或同类工具只模拟已冻结 API 契约；Playwright 验证真实 BFF、cookie、SSE 重连、跨角色和安全门禁。

### 134.2 Generated types

OpenAPI 是 API/Web 交接契约。CI 重新生成 TypeScript types/client 并检查工作树无差异，防止手写接口漂移。按 domain 拆分 client：cases、runtime、drafts、reviews、policies、experience、admin、audit。

```typescript
export async function startTurn(
  caseId: string,
  body: StartTurnRequest,
): Promise<StartTurnResponse> {
  return api.POST("/cases/{case_id}/turns", {
    params: { path: { case_id: caseId } },
    body,
  });
}
```

前端 API 不暴露通用 retrieval search，也不允许调用方传 collection/tenant/Top-K。

### 134.3 Local-only HttpOnly session bridge

浏览器不把 bearer token 放进 `localStorage`。本地开发登录桥验证 Persona 后设置 `HttpOnly + SameSite + Secure(适用时)` cookie；BFF 从服务端 session 解析 actor，并向 API 发受控请求。

```typescript
export async function POST(request: Request) {
  const session = await requireServerSession(request);
  const csrf = request.headers.get("x-csrf-token");
  assertValidCsrf(session, csrf);
  return proxyToApi(request, {
    authorization: `Bearer ${session.shortLivedAccessToken}`,
    forwardedHeaders: SAFE_HEADER_ALLOWLIST,
  });
}
```

BFF 不是新的权限边界：API 仍执行认证、RBAC、tenant/resource scope 和状态机。BFF 必须限制目标 host/path、header 转发、请求体大小、方法和超时，不能成为任意代理。

## 第 135 章：SSE Reconciliation 与 Three-pane Case Workspace

### 135.1 Cursor-resumable hook

```typescript
function useRunEvents(runId: string | null) {
  const [cursor, setCursor] = useState<number | null>(loadCursor(runId));

  useEffect(() => {
    if (!runId) return;
    const stream = openRunEventStream(runId, cursor);
    stream.onEvent((event) => {
      applySafeEventProjection(event);
      setCursor(event.cursor);
      persistCursor(runId, event.cursor);
    });
    stream.onTerminal(() => invalidateAuthoritativeRunQueries(runId));
    return () => stream.close();
  }, [runId]);
}
```

Event 更新即时投影，完成/重连后重新获取权威 Run、Draft、Review 数据。重复事件按 event ID/cursor 幂等；cursor 过期时走 full reconciliation，而不是清空 UI 猜状态。

### 135.2 三栏稳定职责

左栏显示 Case、附件 readiness、Facts 和 workflow progress；中栏显示 append-only Conversation、活动 Turn lock、Run timeline、cancel/retry/interrupt；右栏显示不可变 Draft versions、section status、deterministic diff、Evidence/Citation/Finding/Experience usage。

前端不得把三个页面各自复制一套业务判断。由 typed capability response 决定按钮状态：

```typescript
type Capability = {
  allowed: boolean;
  reasonCode?: string;
  blockingResourceIds?: string[];
};
```

但 capability 只是 UX 提示；动作 API 仍重新校验。

### 135.3 Turn 控制

活动 Turn 时输入和 AI-relevant mutation 控件禁用，显示唯一活动 Run。Cancel 只请求取消；UI 不提前显示 cancelled。Retry 只在 API 返回 retry capability 时出现，并显示新 Run attempt 与父 Run 关系。

### 135.4 Draft editing

编辑器加载精确 Draft version；保存提交 `base_draft_version_id + expected_content_hash + full canonical edited content/idempotency key`，服务端创建新版本并启动完整 Citation/Compliance。冲突返回可恢复的 version mismatch，不覆盖他人新版本。

## 第 136 章：五类角色工作区与内容最小化

### 136.1 Case Handler

能读有权 Case、附件 readiness、事实、Conversation、Draft 和 Findings；能启动/取消/受控重试、创建人工编辑版本和提交审核。不能批准自己的 Draft、管理官方来源或看跨 Case 原始数据。

### 136.2 Compliance Reviewer

工作台绑定精确 Review Task，显示完成决定所需的 Draft、Citation、Evidence locator、Policy 和 Findings；审批前重新获取 effective state。Critical/hard block 控件不可豁免。审批成功不等于自动导出。

### 136.3 Knowledge Manager

管理租户政策处理、Collection 激活审批和 sanitized-only Experience 发布。进行 Experience 知识审核时不能看到 source Case 内容；Alias 激活需要两名不同自然人且硬 Gate 已通过。

### 136.4 System Administrator

只见用户/Grant/配置/Kill Switch/官方来源 allowlist 的 content-blind 元数据。Case/Policy 正文接口即使被手工调用也返回拒绝，而不是只在 UI 隐藏。

### 136.5 Audit/Risk Reader

只读查看授权范围内的 audit、Run timeline、审批和 export history。正文按字段权限投影，query/Prompt/Chain of Thought 永不展示。

### 136.6 安全错误与可访问性

错误 UI 使用稳定 reason code、correlation ID 和安全文案，不渲染后端堆栈或外部 provider body。所有状态不仅靠颜色；Dialog 有 focus trap，表格/时间线有语义标签，键盘可达，loading/empty/degraded/forbidden 状态明确。

### 136.7 Legacy route retirement

旧 `/`, `/review`, `/documents`, `/admin/settings` 等页面按 route inventory 明确映射、重定向或退休；不得留下可绕过新 BFF/权限投影的旧 mutation client。Plan 08 Gate 检查 route、generated API drift、build、lint、accessibility、cross-role E2E 和 SSE crash recovery。

## 第 137 章：Plan 09 Evidence Orchestrator 与证据契约

### 137.1 Gate 不是一串 shell command

每个 Gate 产出结构化、可验证 evidence manifest：

```python
class GateEvidence(BaseModel):
    gate_id: str
    plan_id: str
    status: Literal["passed", "failed", "blocked"]
    git_commit: str
    config_hashes: tuple[str, ...]
    dataset_versions: tuple[str, ...]
    protocol_version: str | None
    command: tuple[str, ...]
    started_at: datetime
    completed_at: datetime
    artifact_hashes: tuple[str, ...]
    hard_failure_codes: tuple[str, ...]
```

Orchestrator 验证依赖顺序、环境身份、数据 registry、锁定 holdout、配置 hash、报告 schema 和 artifact hash。它不能把缺失报告当 warning，也不能只看进程 exit code。

### 137.2 Test-data registry

所有评测数据记录来源权利、tenant/Case/source 分组、去标识化状态、用途、版本和 split。调参与锁定留出集按 Case/附件/来源版本隔离，防止相邻 chunk 或同一政策版本泄漏到 train/holdout 两侧。

### 137.3 Document 与 Draft 报告生产者

Plan 03 生产版本化 Document/OCR Gold Set 与质量报告；Plan 06 生产 Draft/Compliance Gold Set 与语义报告。Plan 09 只汇总、验证协议/数据/配置 hash 和 Gate，不应重新生成一份无法追溯的替代报告。

## 第 138 章：Observability Profile 与隐私安全遥测

### 138.1 Structured log allowlist

```python
SAFE_LOG_FIELDS = {
    "timestamp", "level", "service", "environment", "event_name",
    "correlation_id", "tenant_pseudonym", "run_id", "operation_id",
    "status", "reason_code", "duration_bucket", "attempt_no",
}
```

禁止字段包括消息正文、OCR/政策/Experience 正文、Prompt、模型 response、query/rewritten query、tool raw result、token、cookie、密钥、下载 URL 和 Chain of Thought。异常先分类，再用安全 error code 记录；不要直接 `logger.exception(request)`。

### 138.2 Low-cardinality metrics

Metric label 只使用 service、operation、status、reason family、queue、agent type、collection family 等低基数字段。tenant/case/run/user/document ID 不作为 label；需要关联时使用受控 log/trace 属性和权限。

### 138.3 Content-free traces

Trace span 表达 API → Outbox → Worker → Graph node → Tool/Model Gateway → Domain Service 的时序，但 attribute 只含安全 ID、类型、版本和结果。开发-only observability profile 使用独立凭证、受限端口、保留策略和清理方式，不默认为生产设计。

## 第 139 章：Migration、Failure、Milvus Rebuild 与 pgvector 退休证明

### 139.1 迁移演练

Plan 09 在可恢复副本上演练 legacy Case/Conversation、角色/Grant、旧 LLM 输出、政策/历史 Case quarantine。迁移报告记录每类输入计数、输出计数、隔离计数、冲突、hash 和重跑结果。旧信任状态绝不自动继承。

### 139.2 可靠性故障矩阵

在以下边界注入失败：Outbox 提交前/后、broker publish 前/后、Worker claim 后、Domain commit 后 checkpoint 前、heartbeat 中断、SSE 断线、cancel 与节点提交竞态、watchdog 回收、恢复后重复执行。每个场景验证业务对象数量、状态、audit、event cursor 和无重复副作用。

### 139.3 四 Collection 全量重建

从 PostgreSQL 权威 Chunk 重建每个物理 Collection，执行 Strong readback、来源级/全局对账、Gold Set、安全与容量测试、双 KM 审批、Alias 切换和切回演练。删除旧 Collection 不是切换步骤的一部分；保留窗口由运维策略决定。

### 139.4 pgvector retirement proof

证明不能只删一个 import。需要：

- dependency wiring 不再注册 pgvector retrieval provider；
- API/Agent/Worker 活动路径没有 vector SQL；
- 通用 search API 为 410；
- 网络/数据库权限阻止活动服务使用旧路径；
- integration/E2E 在 pgvector 不可用时仍走 Milvus；
- Milvus 必需域失败时安全阻断，不 fallback；
- ADR 003 标记 superseded，ADR 005 与运行配置一致。

## 第 140 章：UAT、Parameter Registry、Rollback 与最终受控启用

### 140.1 Parameter decision registry

每个未确定参数必须登记 owner、候选空间、协议版本、dataset/split、主次指标、hard gate、停止/平局规则、结果报告、批准人、选择值、配置版本和复评触发器。`official_small_change_auto_approval` 的选择不是数字，而是 `disabled_by_design`。

随机模型实验记录预实验方差、重复和置信区间；延迟/容量记录预热、冷/热路径和重复；高风险人工标签记录 rubric、独立判断、分歧与追加式裁决。看过 locked holdout 后不得扩大候选空间再继续调参。

### 140.2 Role-based UAT

Case Handler、Compliance Reviewer、Knowledge Manager、System Administrator、Audit Reader 分别执行真实职责场景和拒绝场景。UAT 决定业务质量门槛，而不是替代硬安全、事务、隐私或技术测试。

### 140.3 Feature/config rollback

Feature flag、Kill Switch、模型/Prompt/retrieval config 和 Alias 各有不同回滚语义：

| 控制面 | 回滚对象 | 不能做的事 |
|---|---|---|
| Feature capability | 新操作入口 | 不能删除已创建业务记录 |
| Kill Switch | 能力暂停/恢复 | 恢复不能绕过复核 |
| Versioned config | active pointer | 不能让活动 Run 改快照 |
| Milvus Alias | 物理检索副本 | 不能回滚 PostgreSQL 业务事实 |
| Migration | 前滚修复/隔离 | 不能静默恢复旧信任 |

### 140.4 Clean install 与 full recovery

从空开发环境验证依赖锁、migration、bootstrap、最小权限账号、seed Persona、Collection 创建和 smoke tests。从备份/权威数据验证 PostgreSQL、应用对象存储、Milvus 全量重建、checkpointer 与运行恢复。Milvus 内部对象丢失应可重建；应用业务文件丢失则是不同级别的数据恢复事件。

### 140.5 Documentation-truth reconciliation

最终逐项核对设计、ADR、OpenAPI、migration、运行配置、runbook、测试和实际 wiring。任何仍未实现项必须明确列出，不能因为文档写了就声称代码具备。

### 140.6 Controlled enablement

最终 Gate 汇总 Plan 01～09 evidence、硬安全矩阵、质量报告、容量、UAT、迁移和恢复演练。只有全部 required Gate 通过且授权人作出显式决定，开发环境能力才激活。当前范围仍不包括既有生产环境原地升级；未来生产部署、数据迁移、流量切换、回滚拓扑和 Kill Switch 彩排需另行设计和批准。

### 140.7 Plan 07～09 关键测试

```python
def test_raw_case_or_attachment_never_enters_experience_index(): ...
def test_same_person_cannot_complete_privacy_and_knowledge_review(): ...
def test_pseudonym_key_destruction_failure_blocks_publication(): ...
def test_facts_and_policy_agents_have_no_experience_tool(): ...
def test_withdrawn_experience_is_immediately_filtered_by_postgres(): ...
def test_withdrawal_invalidates_affected_draft_approval(): ...
def test_admin_bff_cannot_proxy_case_body_endpoint(): ...
def test_sse_cursor_expiry_triggers_authoritative_reconciliation(): ...
def test_generated_client_has_no_contract_drift(): ...
def test_logs_traces_and_metrics_contain_no_forbidden_content(): ...
def test_milvus_failure_does_not_fallback_to_pgvector(): ...
def test_final_gate_rejects_missing_or_hash_mismatched_evidence(): ...
```

# 第十八篇：代码实战、调试与高级考核

## 第 141 章：纵向实现演练——从 Start Turn 到 Draft v1

### 题目

在目标代码中完整追踪首次工作流，画出每一步的输入类型、事务、持久化对象、异步边界、幂等键、权限检查、失败恢复点和用户可见事件。禁止只写“API 调用 Agent”。

### 标准答案骨架

```text
1. BFF 解析 HttpOnly session，执行 CSRF/代理白名单检查。
2. API 解析 ActorContext，加载 resource scope 和 capability。
3. StartTurnService 原子写 Message/Turn/Run/Event/Outbox/Audit。
4. Dispatcher 重复安全地发送 run_id。
5. Interactive Worker 用 lease/fencing claim Run。
6. GraphExecutionPort 从 PostgreSQL Checkpoint/领域表恢复。
7. Input Router 产生 typed intent；Supervisor 产生受限 plan；Validator 验证。
8. Case Facts 全量扫描当前 Case 字段和全部 ready source inventory。
9. Evidence proposal 由 Evidence Service 验证并追加写入。
10. Policy Agent 按 issue/effective date 执行最多两次 parented retrieval attempt。
11. Retrieval Service 使用 Milvus hybrid candidate，再由 PostgreSQL 验证/hydrate。
12. Draft Agent 提交 section proposal；Draft Service 创建 immutable Draft v1/basis。
13. Citation Service materialize 完整 claim support。
14. Compliance deterministic-first，再验证 semantic finding，最多两次全局 repair。
15. Domain commit 后保存轻量 checkpoint；重复节点由 operation identity 去重。
16. Persistent event 驱动 SSE；UI terminal 后重新拉取权威 Draft/Run。
17. Worker 终结 Run/Turn、释放 lease；任何未解决 hard block 保持显式状态。
```

### 自检

- 能否指出 Conversation 的哪张唯一索引阻止第二个活动 Turn？
- 能否解释为什么业务提交成功而 checkpoint 失败不会重复创建 Draft？
- 能否说明首次 Facts 为什么不是一次检索？
- 能否列出至少三次 PostgreSQL 权威验证？
- 能否说出 UI 何时不能相信本地事件投影？

## 第 142 章：并发与事务代码审查题

### 题 1：先查后写

```python
if not turns.has_active(conversation_id):
    turns.insert_active(conversation_id)
```

问题：两个事务可同时读到 false。修复：数据库 partial unique index 是最终保证；service 捕获唯一约束冲突并返回稳定 `active_turn_exists`。需要时再配合 conversation row lock 改善错误时序。

### 题 2：Outbox 与 Run 分事务

```python
run = runs.create(command)
session.commit()
broker.send(run.id)
```

问题：commit 后、send 前崩溃会留下永不执行的 Run。修复：Run 与 Outbox 同事务；Dispatcher 可重复投递；Worker 幂等。

### 题 3：无 fencing 的 lease

```python
if run.lease_until < now:
    run.worker_id = my_id
```

问题：旧 Worker 恢复后仍可能提交。修复：CAS 增加单调 fencing token，所有后续写入带 token 条件。

### 题 4：Budget check-then-increment

```python
if counter.calls < limit:
    call_model()
    counter.calls += 1
```

问题：并发调用越界且失败调用可能不计数。修复：调用前原子 reserve；按配置记录实际 usage；reserve 失败不发请求。

### 题 5：Approval 只比较 user ID

```python
assert first.user_id != second.user_id
```

问题：同一自然人可使用两个账号。修复：比较受信任 `natural_person_id`，并拒绝 Service Account。

### 题 6：附件配额

```python
if attachments.count(case_id) < 10:
    upload()
```

问题：并发超额、声明大小造假、失败上传占用不清。修复：事务 reservation、流式实际字节上限、确定性 finalize/release、页数解析后 activation gate。

## 第 143 章：安全代码审查题

### 题 1：信任 token role

```python
if claims["role"] == "admin":
    return case_repository.get(case_id)
```

至少有四个问题：角色不是线性 admin、token grant 可能已撤销、没有 tenant/resource scope、System Administrator 无默认 Case 正文权。应解析 ActorContext，再由领域授权器检查具体 permission 和资源。

### 题 2：模型提供 scope

```python
tool.search(tenant_id=model_args["tenant_id"], query=model_args["query"])
```

模型可越租户，且 query 可能泄漏到日志。Tool schema 禁止 scope 字段；Gateway 从 TrustedRunContext 注入；query 只瞬时使用并只保存 tenant-HMAC fingerprint。

### 题 3：Milvus 结果直接进 Prompt

```python
context = "\n".join(hit.text for hit in milvus.search(...))
```

Milvus 不是权威正文，hit 可能过期或跨 scope。应按 ID 回 PostgreSQL 验证 tenant/Case/status/version/hash/effective date，再从 PostgreSQL hydrate Parent/neighbor。

### 题 4：管理员 BFF 通用代理

```typescript
return fetch(request.nextUrl.searchParams.get("url")!, request);
```

这是 SSRF 和权限绕过。BFF 必须固定 upstream、path/method/header allowlist、大小/超时；API 继续独立授权。

### 题 5：日志记录模型异常

```python
logger.exception("model failed", extra={"prompt": prompt, "response": raw})
```

会泄露 Case、政策、query 和不可信内容。只记录 invocation ID、provider/model config、typed error code、duration/usage bucket 和 correlation ID。

### 题 6：Experience 变引用

```python
citations.create(claim_id, experience_chunk_id)
```

违反领域边界。Experience 只能形成 usage/reference，不能进入 Evidence Ledger 或政策/对外 Citation。

## 第 144 章：故障诊断实验手册

### 实验 A：Run 一直 queued

按顺序检查：Run/Turn 状态 → Outbox 是否存在且 commit → dispatcher lease/attempt/error → broker queue/routing key → interactive worker subscription → worker claim/audit。不要先重发任务；先确认 operation identity 和重复投递语义。

### 实验 B：Worker 重启后重复 Draft

检查：Draft create operation key 是否稳定 → Domain commit 是否先于 checkpoint → repository 是否有唯一约束 → retry 是否错误创建新 Turn → Graph node 恢复是否生成了新随机 key。正确结果是节点可重放但返回同一个 Draft Version。

### 实验 C：附件 chunk 已写但不 ready

检查：expected chunk count、Strong readback、hash、source version、额外陈旧实体、reconciliation record、当前 attachment version、全部附件 readiness。若对账未完成，保持不 ready 是正确行为。

### 实验 D：政策搜不到刚批准版本

检查 approval 与 activation 是否混淆、index job、Strong 回读、source reconciliation、Alias、active pointer、effective date、source status、PostgreSQL final validation。`approved_pending_index` 不可检索是正确行为。

### 实验 E：Milvus 返回结果但 Agent 说 policy gap

检查候选淘汰 reason：tenant/Case、status、source version、hash、effective date、coverage/diversity、Parent hydration、rerank cutoff 和 Attempt 上限。不能只根据 Milvus hit 数断定错误。

### 实验 F：Draft 看似合规但无法批准

检查 claim inventory、Citation materialization、unsupported claim、deterministic findings、semantic severity floor、repair 次数、dependency invalidation 和 Review exact binding。

### 实验 G：撤回经验后仍出现在 UI

先验证 PostgreSQL retrieval eligibility 是否立即拒绝；再检查 Query cache 是否错误启用、Bundle 是否被复用、UI 是否只读旧事件投影、usage invalidation 是否产生。删除 Milvus 行是异步清理，不应是立即停止返回的唯一手段。

### 实验 H：SSE 重连漏事件

检查 persistent event cursor 是否单调、Last-Event-ID 是否传递、cursor retention/expired response、重复事件去重、terminal 后 authoritative refetch。不要用 Worker stdout 补事件。

## 第 145 章：设计变更面试题与标准回答

### 31. 为什么权限检查既在 API 又在 Domain Service？

API 提供早拒绝和协议级错误；Domain Service 是跨 API、Worker、恢复和后台入口共享的最终业务边界。只在 API 检查会让异步和内部调用绕过。

### 32. 为什么 Resource scope 不能只是 ORM 的默认 filter？

默认 filter 容易被 raw query、join 或维护脚本绕开。Repository 签名、授权器、数据库约束/RLS（若采用）、测试和审计需共同形成防线；scope 还包含 Case assignment 和对象状态，不只是 tenant 条件。

### 33. 为什么消息需要 append-only 且加密？

它是审计和多 Turn 上下文来源，覆盖会破坏历史；正文含高敏投诉数据，必须受密钥和访问边界保护。摘要和日志不能替代原消息或泄露正文。

### 34. 为什么 Cancel 不是 kill task？

任务可能已提交领域副作用。协作式取消在安全边界检查并记录确定性终态；硬杀进程只能作为故障，随后依赖 lease、checkpoint 和幂等恢复。

### 35. 为什么 policy approval 与 activation 分开？

人类批准证明正文可用，技术激活证明检索副本完整一致。合并会让“已批准但索引不完整”的版本进入检索，或让技术失败抹去人工审计。

### 36. 为什么检索要先扩 Parent 再 Cross-Encoder？

Child 提供命中粒度，Parent/neighbor 提供完整语义和引用上下文。对权威验证后的完整候选重排，能减少用碎片化文本做最终相关性判断，同时避免给 reranker 跨租户或过期内容。

### 37. 为什么 HMAC fingerprint 仍不能做语义缓存？

它只帮助关联相同规范化输入，不证明授权、状态、来源版本、effective date 和配置仍相同，也不表示语义相似。第一版明确不启用跨请求语义缓存。

### 38. 为什么 Agent contract 也要版本化？

工具白名单、输入输出 schema、预算和 Prompt 会影响行为与恢复。Run 必须绑定可复现版本；恢复时不能悄悄使用新 contract。

### 39. 为什么人工编辑不能直接修改 Citation？

编辑改变了完整 claim 集。系统必须重新抽取/验证 claim 并 materialize Citation；允许人工直接挂引用会制造形式上有脚注、语义上不支持的内容。

### 40. 为什么 Experience review 要 source-aware 与 sanitized-only 分开？

Privacy Reviewer 需要对照来源判断是否充分脱敏；Knowledge Manager 只需判断经验价值，且不应获得原 Case 正文。视图分离同时实现职责分离和数据最小化。

### 41. 为什么 Alias 审批人不能是 System Administrator？

这是已确认的 Collection 治理职责：两名有明确激活权限的 Knowledge Manager 对知识检索副本负责。System Administrator/Service Account 只能执行受控技术动作，不能扩大自身审批权。

### 42. 为什么 UAT 不能决定跨租户泄漏是否可接受？

跨租户、隐私、硬安全和监管冲突是 hard gate，不是平均业务满意度。UAT 用于确定业务质量和可用性门槛，不能豁免安全失败。

### 43. 为什么 Milvus 重建不需要恢复其内部 MinIO 业务文件？

Milvus segment 是可重建副本，权威 Chunk 在 PostgreSQL；Milvus 内部 MinIO 与应用业务文件 MinIO 分离。原始业务文件不是 Milvus segment，恢复语义完全不同。

### 44. 为什么最终 Gate 需要显式人类 enablement？

测试报告证明候选状态满足已定义门槛，人类决定承担何时、在哪个受控开发环境启用的治理责任。两者缺一不可。

## 第 146 章：综合编程作业

### 作业 1：实现 Active Turn CAS

要求：定义状态枚举、partial unique index、`StartTurnService`、幂等请求、并发集成测试和安全错误映射。验收必须在两个真实数据库连接并发执行时恰好一个成功。

### 作业 2：实现 Outbox/Worker 崩溃恢复

要求：在 publish 前后、Domain commit 后 checkpoint 前注入崩溃；证明重复投递不重复创建业务对象，旧 fencing token 不能提交。

### 作业 3：实现 PostgreSQL Candidate Validator

构造包含错误 tenant、错误 Case、withdrawn、superseded、hash mismatch、effective date 不适用和有效候选的 Milvus response。只允许有效候选进入 hydrate，并为每个淘汰项保存安全 reason code。

### 作业 4：实现 Draft approval invalidation

给定 Draft、Citation、Policy/Experience usage 和 Approval，分别修改依赖版本、撤回 Experience、人工编辑 Draft。验证旧 Approval 均不 effective，复制/下载/导出 API 拒绝。

### 作业 5：实现安全 SSE client

要求：cursor persistence、重复 event 去重、断线重连、cursor expired full reconciliation、terminal refetch、组件卸载清理和错误可访问性。

### 作业 6：实现 Experience residual scanner gate

输入结构化 Experience proposal，检测残余直接标识符、未经批准字段和过细准标识符。失败必须阻止 review package finalization，日志不得包含命中文本。

### 作业 7：实现 Gate Evidence Validator

校验 git/config/dataset/protocol/artifact hash、依赖 Gate、hard failures 和 locked holdout 声明。缺一项返回 `blocked`，不能自动降为 warning。

## 第 147 章：Plan 01～09 任务覆盖索引

| Plan | 实施任务数 | 本书核心章节 | 补充代码深潜 |
|---|---:|---|---|
| Plan 01 Platform/Security | 14 | 5～6、49、55、73 | 111～113、142～143 |
| Plan 02 Reliable Runtime | 17 | 7～10、34、43、67～68 | 114～117、141～144 |
| Plan 03 Attachment/Evidence | 18 | 11～14、25、45、56 | 118～120、143～144 |
| Plan 04 Policy/Retrieval | 21 | 15～16、26、57、69 | 121～124、143～145 |
| Plan 05 Harness/Six Agents | 20 | 17～27、44、58 | 125～127、141、145 |
| Plan 06 Draft/Compliance | 20 | 28～32、46、59、70 | 128～129、141、144～146 |
| Plan 07 Experience | 22 | 33、60、93 | 130～133、143～146 |
| Plan 08 Web Workspaces | 21 | 34～41、51 | 134～136、143～146 |
| Plan 09 Validation/Enablement | 20 | 55～63、64～76 | 137～140、144～146 |

这 173 个 Task 不应被理解成 173 个孤立功能。它们通过几条反复出现的工程主线连接：可信 Actor 与 scope、append/version/supersede、事务 Outbox、lease/fencing/idempotency、PostgreSQL authority、不可变配置快照、Tool/Model Gateway、完整重验证、四眼治理和 evidence-bound enablement。

## 第 148 章：完成学习后的口述验收

不看教材，用 60～90 分钟完成以下口述：

1. 从浏览器到 Worker 解释 Start Turn，并指出所有原子边界。
2. 解释为什么 PostgreSQL、Checkpointer、Milvus 和对象存储不能互相替代。
3. 写出六 Agent 的输入、工具、输出、禁止事项和协作对象。
4. 解释 Facts 全量扫描、Policy 两次 Attempt 和 Experience 按需检索的差异。
5. 从附件上传讲到 ready，包含安全、OCR、Chunk、Job、Strong 回读和对账。
6. 从 Draft proposal 讲到 DOCX/PDF 下载，包含 Citation、Compliance、审批失效和动作时授权。
7. 解释五类角色为何非线性，以及所有四眼流程如何防同一自然人。
8. 解释一次 Worker crash、Milvus stale hit、SSE 断线和 Experience 撤回的恢复路径。
9. 设计一个新 Tool，并证明模型无法扩大 scope。
10. 说明哪些参数尚不能回答具体数值，以及怎样通过统一实验协议得出结论。

验收标准不是术语数量，而是每个回答都能落到：具体类型、表/约束、服务、事务、异步语义、权限、失败恢复、测试和可观察证据。

# 第十九篇：引导式课程与学习验收记录

这一篇把前面的完整参考教材变成按次学习的课程。参考章节负责“知识全量”，引导式课程负责“学习顺序、主动回忆、代码阅读、练习和验收”。不能因为读完一章就把能力标为掌握；必须用不看答案的输出证明。

## 第 149 章：课程运行协议

### 149.1 每个学习单元的固定节奏

每个单元严格执行五步：

1. **闭卷预答**：不翻教材，先回答本单元的诊断题；
2. **概念学习**：阅读指定参考章节，修正术语与边界；
3. **代码纵切**：按 Schema → Entry → Service → Repository → Migration → Test 阅读；
4. **故障练习**：面对竞态、崩溃或越权场景，先定位权威状态再提出修复；
5. **口述验收**：用自己的话解释，不背教材原句，并接受连续追问。

主动回忆比重复阅读更重要。第一次答错不是失败；看过答案后仍无法解释“为什么”和“代码在哪里保证”才说明没有掌握。

### 149.2 三种知识层次

| 层次 | 能力证据 | 不足以证明掌握的行为 |
|---|---|---|
| 概念层 | 能准确区分相近对象并说明选择理由 | 只会复述定义 |
| 实现层 | 能指出类型、服务、表、约束、事务和测试 | 只会画框图 |
| 运行层 | 能从症状定位权威状态、故障边界和恢复方式 | 只会建议重启或重试 |

最终目标还包括第四层：扩展层。你要能增加一个符合现有边界的能力，同时保持 tenant scope、权限、审计、幂等、恢复、隐私和测试不变量。

### 149.3 回答模板

回答任何架构或代码问题时使用下面的顺序：

```text
1. 先给结论和业务理由。
2. 指出权威对象和不变量。
3. 指出确定性执行位置：API / Domain Service / Repository / DB constraint / Worker。
4. 说明事务和异步边界。
5. 说明失败、重放、竞态和恢复。
6. 给出验证该结论的测试或运行证据。
7. 明确哪些参数或生产决策尚未确定。
```

面试中只有第 1 步会显得空泛；代码审查中只有第 3 步会缺少业务理由；运维中没有第 4～6 步则无法安全恢复。

### 149.4 学习状态

| 单元 | 主题 | 当前状态 | 通过证据 |
|---|---|---|---|
| 01 | 产品边界、领域对象、存储责任 | 学习中 | 闭卷题、对象分类题、10 分钟口述 |
| 02 | Plan 01 安全平台 | 未开始 | 授权矩阵、四眼竞态测试、代码纵切 |
| 03 | Plan 02 可靠运行时 | 未开始 | Start Turn 时序、崩溃恢复实验 |
| 04 | Plan 03 附件与 Evidence | 未开始 | readiness 调试、冲突 Evidence 练习 |
| 05 | Plan 04 政策与 Retrieval | 未开始 | 两次 Attempt、Candidate 验证、Alias 演练 |
| 06 | Plan 05 Agent Harness | 未开始 | 六 Agent 契约、Tool/Model 越权审查 |
| 07 | Plan 06 Draft 到 Export | 未开始 | Citation/Compliance/Approval 失效链 |
| 08 | Plan 07 Historical Experience | 未开始 | 隐私双审、撤回影响分析 |
| 09 | Plan 08 Web Workspaces | 未开始 | 五角色 E2E、SSE 重连、BFF 安全 |
| 10 | Plan 09 验证与启用 | 未开始 | Evidence Manifest、UAT、恢复和 Gate 决策 |
| 11 | 综合扩展与高级面试 | 未开始 | 结业项目、设计审查、连续追问 |

状态只依据实际练习与口述结果更新。教材文件存在不等于课程通过。

## 第 150 章：学习单元 01A——产品边界与安全语义

### 150.1 本课目标

完成后，你应能闭卷说明：

- 产品服务谁、不服务谁；
- 为什么生成内容不能直接发给投诉人；
- 六个 Agent 与普通服务/Worker 的区别；
- 五类角色为什么不是权限等级；
- 哪些目标状态只属于受控开发环境；
- 为什么未知参数必须通过实验而不是经验填写。

先阅读第 1～6 章和第 108～109 章，再完成下面练习。

### 150.2 一句话产品定义

合格答案应包含五个要素：

```text
面向金融机构内部授权员工的、Case 级长期对话式投诉处理 Copilot；
它用可追溯 Evidence 和已批准政策辅助事实分析、问答、Draft 与 Compliance；
关键权限、状态、审批和导出由确定性代码控制；
模型不能自行发送、批准、扩大 scope 或降低硬风险；
第一阶段完成态只在受控开发环境启用。
```

把它称为“金融投诉聊天机器人”会漏掉内部用户、Case 生命周期、Evidence、治理和确定性安全边界。

### 150.3 为什么是 Copilot 而不是 Autopilot

模型可以提出计划、Evidence proposal、Draft section 和 semantic finding，但最终写入、状态变化、权限、审批和导出资格由 Domain Service 判断。这里的人机分工不是“模型不够聪明”的临时措施，而是产品与监管语义：

| 模型擅长 | 确定性代码负责 | 人类负责 |
|---|---|---|
| 文本理解、候选提取、结构化 proposal、草拟 | scope、状态机、预算、幂等、Evidence/Citation 校验、硬 Gate | 事实证明、政策/知识审批、Draft 批准、治理决定 |

即使模型未来更强，也不能自动获得 `case.read`、审批身份或跨租户检索权。

### 150.4 六 Agent 的判定标准

组件是否为 Agent，不看它是否调用 LLM，而看它是否同时具备：独立业务目标、受控动作选择、专属输入投影、工具白名单、结构化输出契约和资源预算。

因此：

- Supervisor、Case Facts、Policy、Case Q&A、Draft、Compliance 是 Agent；
- Input Router 是确定性分类/特征提取组件；
- Context Builder 是受控数据投影器；
- Tool Gateway 是权限与调用边界；
- Evidence Service 是领域写入权威；
- Milvus Worker 是索引执行进程；
- Milvus Server 是基础设施；
- Cross-Encoder 是排序模型，不是 Agent。

### 150.5 角色不是等级

尝试把五类角色排成“普通用户 < Reviewer < Manager < Admin”会产生严重越权。角色表示不同职责：

```text
Case Handler             处理有权 Case 和 Draft
Compliance Reviewer      判断合规、政策与高风险审核
Knowledge Manager        管理政策知识和脱敏经验发布
System Administrator     管理身份、配置、Kill Switch、官方来源元数据
Audit / Risk Reader      在授权范围内只读审计与风险记录
```

System Administrator 不因能管理系统而获得 Case 或政策正文。Knowledge Manager 不因能激活 Collection 而能批准自己的 Experience privacy review。同一人拥有多个角色也不能完成同一对象的两步四眼审批。

### 150.6 场景判断

先独立判断允许、拒绝或需要额外条件，再展开答案。

#### 场景 1

System Administrator 为排查同步错误，请求读取官方政策正文和某个 Case 的附件。

<details>
<summary>参考答案</summary>

默认拒绝。管理员可读来源配置、同步收据的安全元数据和错误代码，但没有政策正文或 Case 正文权。若业务确有需要，应通过独立、显式、受审计的资源权限流程授权，不能借管理员角色隐式获得。

</details>

#### 场景 2

Compliance Reviewer 发现模型把 Critical finding 标为 Medium，想在 UI 中人工改成 Medium 后批准。

<details>
<summary>参考答案</summary>

拒绝。确定性 severity floor、Critical、硬安全边界和未解决监管冲突不可豁免。Reviewer 可修复 Draft、补证或解决冲突，但不能直接降低硬阻断。

</details>

#### 场景 3

Case Handler 已在 UI 看见一封质量很高的 Draft，希望复制到邮件中再继续审批。

<details>
<summary>参考答案</summary>

只有 Draft 通过完整 Citation/Compliance 且获得当前有效的人类批准，并在复制动作时重新通过 actor/scope/dependency/Kill Switch 检查，才允许复制。仅“看起来正确”或 UI 展示不构成资格。

</details>

#### 场景 4

团队希望把 `historical_case` 导入向量库，提高问答召回率。

<details>
<summary>参考答案</summary>

拒绝直接导入。旧 `historical_case` 必须成为 `legacy_reference/quarantined`。只有同租户、去标识化、隐私审核与知识发布双审、`published + active` 的结构化 Experience 才能供 Q&A/Draft 按需检索，而且不能成为 Evidence 或 Policy。

</details>

#### 场景 5

开发环境的所有测试通过，团队准备将现有生产环境原地升级。

<details>
<summary>参考答案</summary>

拒绝推导。当前目标只证明受控开发环境完成态。生产身份、数据迁移、Milvus Cluster、容量、备份/DR、流量切换、回滚拓扑和 Kill Switch 彩排需要独立设计、批准与演练。

</details>

### 150.7 代码审查练习

```python
def can_read_case(user, case):
    if user.role in {"admin", "reviewer"}:
        return True
    return case.assignee_id == user.id
```

至少指出六个问题：

1. 把角色当线性等级；
2. `admin` 隐式获得 Case 正文；
3. 未验证 tenant；
4. 未使用受信任 ActorContext 和有效 grant；
5. 未检查资源状态、legal hold 或更细 scope；
6. 没有 fail-closed reason、审计和策略版本；
7. 若 `role` 来自 token claim，还可能忽略已撤销 grant；
8. 不能复用于 Worker/Domain Service 的内部调用。

目标实现应是：认证层解析 Actor；授权器检查具体 `case.read` permission；资源 Repository 使用 tenant/case scope；Domain Service 再检查对象状态；决策追加安全审计。前端隐藏只改善 UX，不构成安全控制。

### 150.8 闭卷验收题

不翻教材，用自己的话回答：

1. 为什么这是内部 Copilot，而不是公共投诉机器人？
2. 六个 Agent 的判定标准是什么？请再举三个“不是 Agent”的组件。
3. 为什么 System Administrator 没有默认 Case 正文权？
4. 同一用户有两个角色，为什么仍不能完成两步审批？
5. 哪三类事情模型只能提出 proposal，不能直接提交？
6. 为什么未通过 Compliance 的 Draft 连复制都应阻止？
7. Experience、Evidence 与 Policy 的权威性有什么不同？
8. 开发完成态与生产 Ready 相差哪些设计？
9. 为什么 `disabled_by_design` 不能被普通环境变量覆盖？
10. 遇到尚未确定的 Top-K、预算或隐私阈值，应怎样回答？

通过标准：十题至少九题边界正确；第 3、4、6、7 题任一出现安全语义错误都不能通过。通过不是看关键词，而是能说明确定性执行位置和至少一个测试证据。

## 第 151 章：学习单元 01B——领域对象与四类状态

### 151.1 本课目标

完成后，你应能准确区分 Case、Conversation、Message、Turn、Run、Agent Run、Checkpoint、Run State、Evidence、Draft Version、Retrieval Bundle 和 Background Task，并把每个对象放到正确存储与生命周期中。

先阅读第 1、3、7～10、14、16、28 和 48 章。

### 151.2 从业务容器到技术执行

```text
Case
  └─ Primary Conversation（长期、唯一）
       ├─ Message 1..n（加密、append-only）
       └─ Turn 1..n（一次用户业务交互）
            └─ Run 1..n（该 Turn 的技术 Attempt）
                 └─ Agent/Node Run 1..n（节点执行记录）
```

最常见误解是把 Run 当成对话，或把 Retry 当成新 Turn。正确关系是：用户没有重新表达业务意图时，受控 Retry 创建同一 Turn 下的新 Run Attempt；Conversation 仍是整个 Case 的长期容器。

### 151.3 四类状态必须分开

| 状态类别 | 例子 | 保存位置 | 丢失后的后果 |
|---|---|---|---|
| 业务真相 | Case、Message、Turn、Run、Evidence、Draft、Approval | PostgreSQL 领域表 | 业务数据事故 |
| 执行恢复 | LangGraph Run State/Checkpoint | PostgreSQL Checkpointer | 节点需要从领域边界重放或 Run 无法恢复 |
| 消息投递 | Outbox、Celery/Redis broker | PostgreSQL + Redis/Celery | 可由 Outbox 重投，不能决定业务完成态 |
| 检索投影 | Milvus vector/sparse rows 与 Alias | Milvus | 从 PostgreSQL Chunk 重建 |

对象存储还承担原始业务文件与不可变 artifact，但应用 MinIO 和 Milvus 内部 MinIO 必须分离。前者丢失是业务文件恢复事件；后者丢失可通过权威 Chunk 重建检索副本。

### 151.4 为什么业务事实可以领先 Checkpoint

考虑节点执行：

```text
读取 checkpoint
  -> 计算 proposal
  -> Domain Service 提交 Evidence/Draft
  -> 进程崩溃
  -> checkpoint 尚未更新
```

恢复后节点会重放。只要 Domain Service 使用稳定 `operation_id` 和数据库唯一约束，第二次提交返回既有业务对象，然后 checkpoint 可以前进。这比试图让领域事务和 Checkpointer/外部工具形成不现实的全局事务更可靠。

由此得到一个核心调试规则：Checkpoint 落后不等于业务提交没有发生。先查领域表和 operation identity，再决定恢复动作。

### 151.5 为什么 Outbox 与 Job 不能合并

Outbox 表示“某个消息需要投递”；Job 表示“实际业务/索引工作及其状态”。以 Milvus 为例：

```text
authoritative chunks + search_index_job + outbox（同一事务）
  -> dispatcher 只发送 job_id
  -> Milvus Worker 从 PostgreSQL 加载可信 job/chunks
  -> lease/heartbeat/upsert/Strong readback/reconciliation
  -> job verified
```

Outbox `delivered_at` 只证明发送动作完成，不证明 Milvus 已写入或附件已 ready。Celery result backend 同样不是 Job 真相。

### 151.6 对象分类练习

给每个陈述选择最权威的对象或存储，并说明为什么其他选项不对。

| 陈述 | 正确答案 |
|---|---|
| 用户这次请求是否已经被系统接受 | PostgreSQL Turn/Run 与初始持久化 Event |
| Worker 上次执行到哪个 Graph 节点 | PostgreSQL Checkpointer 中的 checkpoint |
| 某条事实是否 verified/disputed | Evidence Ledger 权威投影 |
| 某个 Celery task 是否报告 SUCCESS | 不能作为业务真相；查 Run/Job 领域状态 |
| 某 policy child 是否可作为搜索候选 | Milvus 可给候选，PostgreSQL 最终决定资格 |
| Draft 是否允许下载 | 当前 Draft/Compliance/Approval/Dependency/Actor/Kill Switch 综合 Gate |
| 原始附件字节在哪里 | 应用对象存储；元数据与版本在 PostgreSQL |
| Milvus segment 在哪里 | Milvus 内部对象存储；是可重建副本 |
| 用户原始消息在哪里 | 加密 append-only Message 权威记录 |
| 当前模型调用临时看见的文本集合 | Context；不是长期领域状态 |

### 151.7 代码阅读练习：识别错误边界

```python
def workflow_status(task_id: str) -> str:
    result = celery_app.AsyncResult(task_id)
    if result.successful():
        return "completed"
    if result.failed():
        return "failed"
    return "running"
```

问题不只是“Celery 有时不可靠”。更根本的是它把投递/执行基础设施状态冒充为业务状态：

- Worker 可能完成领域提交但尚未更新 result backend；
- task 可能重复投递；
- Worker crash 后由新 Worker 从 checkpoint 恢复；
- Run 可能 interrupted、cancel_requested 或 hard-blocked，Celery 三态表达不了；
- result backend 的保留与业务审计生命周期不同。

正确接口从 PostgreSQL `Run`、当前 Attempt、事件和相关 Domain Job 投影用户状态。Celery ID 可以作为运维关联字段，不能决定业务完成。

### 151.8 故障推理题

#### 题 1

Outbox 显示 delivered，Run 仍 queued。哪里可能失败？

<details>
<summary>参考推理</summary>

Broker routing、队列分离配置、Worker subscription、Worker claim/CAS、lease 冲突或消费者崩溃。`delivered` 只证明 Dispatcher 完成发送，不证明 Worker claim。应沿 Outbox attempt、broker、queue、worker、Run claim event 排查，而不是创建第二个 Turn。

</details>

#### 题 2

Milvus 搜到了 chunk，但 API 丢弃它。这一定是 bug 吗？

<details>
<summary>参考推理</summary>

不一定。PostgreSQL 最终验证可能发现错误 tenant/Case、inactive/suspended/withdrawn/superseded、source version 或 hash 不符、effective date 不适用。Milvus hit 是候选，不是授权、Evidence 或最终 Context。

</details>

#### 题 3

Checkpoint 显示 Draft 节点未完成，但数据库已有 Draft v1。能否删除 Draft 后重跑？

<details>
<summary>参考推理</summary>

不能。Draft 是不可变业务事实。应检查该节点的 operation identity 与 Draft create event；恢复时让幂等 Domain Service 返回既有 Draft，再推进 checkpoint。删除会破坏审计并可能让后续 Citation/Compliance 引用悬空。

</details>

#### 题 4

Milvus 内部 MinIO 损坏，是否从应用附件 MinIO 直接让 Agent 读取原文件继续工作？

<details>
<summary>参考推理</summary>

不能绕过安全处理和权威 Chunk。应从 PostgreSQL 权威 Parent/Child Chunk 重建 Milvus 物理 Collection，完成 Strong 回读、对账、Gold/security Gate 和 Alias 治理。应用附件存储与 Milvus 内部对象存储是不同边界。

</details>

### 151.9 单元 01 交付物

完成本单元后，用自己的语言准备以下四项：

1. 一段不超过 200 字的产品定义；
2. 一张 Case → Conversation → Turn → Run → Agent Run 的关系图；
3. 一张 PostgreSQL Domain Truth、Checkpointer、Outbox/Broker、Milvus 的责任对照表；
4. 对“为什么不能用 Celery 状态判断业务完成”作三分钟口述。

教师验收会追问：哪个数据库约束保证单活动 Turn、业务提交领先 checkpoint 如何恢复、Milvus stale hit 如何淘汰、System Administrator 为何不能读 Case。能用具体约束、服务和测试回答后，单元 01 才进入“通过”，随后开始 Plan 01 安全平台代码纵切。

## 第 152 章：学习单元 02 导航——Plan 01 安全平台

本单元内容已经准备好，但课程状态仍保持“未开始”，直到单元 01 通过。这样既不阻止你预习，也不把“内容已存在”误记为“能力已掌握”。

### 152.1 Plan 01 解决什么

旧基线的核心问题不是少几个权限判断，而是授权真相错误：单角色等级、`admin` 继承业务数据、JWT role claim 直接授权、万能开发 token、Python 事后 tenant 过滤、可修改审计，以及未锁定的基础设施版本。

Plan 01 建立后续八个 Plan 共同复用的基础：

```text
JWT 只证明身份和请求的 tenant
  -> PostgreSQL 解析 active user/membership/roles/grants
  -> immutable AuthorizedActor
  -> AuthorizationService + resource-scoped Repository
  -> Domain Service 状态与权限判断
  -> transactional redacted Audit
```

它还建立 Versioned Configuration、Kill Switch、统一实验协议和 Milvus 开发基础，但不提前实现后续的 Retrieval、Agent、Draft 或 Experience 业务。

### 152.2 14 个 Task 的四条纵切

| 纵切 | Plan Task | 主要产物 | 学习验收 |
|---|---|---|---|
| 授权 | 1～6 | baseline、typed actor、schema/repository、JWT resolution、resource scope | 能从 token 追到 SQL scope |
| 治理 | 7～9 | 四眼访问变更、不可变审计、config/Kill Switch | 能解释事务、CAS 与同人拒绝 |
| 实验 | 10 | dataset split、trial、人工标签和选择契约 | 能识别数据泄漏与 holdout 污染 |
| 开发基础 | 11～14 | Milvus version gate、Compose/RBAC、persona/JWT、Plan Gate | 能验证版本锁、凭证隔离和负权限 |

### 152.3 目标代码阅读顺序

第一次不要按文件树从上往下读。使用下面四条调用链：

```text
请求授权：
dependencies.get_current_actor
  -> authentication token validation
  -> AuthorizationService.resolve_human_actor
  -> SecurityRepository effective membership/grants
  -> AuthorizedActor
  -> AuthorizationService.require
  -> scoped domain repository

高敏授权变更：
security_admin router
  -> IdentityAdminService
  -> FourEyesApprovalService
  -> approval request/decision
  -> grant mutation + Audit（同一事务）

Kill Switch：
configuration router
  -> KillSwitchService engage/request_restore/restore
  -> FourEyesApprovalService
  -> KillSwitchState CAS + Event + Audit（同一事务）

Milvus 开发基础：
compatibility runner
  -> approved version lock/report
  -> canonical Compose
  -> RBAC bootstrap
  -> negative-permission verifier
```

### 152.4 文件地图

```text
apps/api/app/security/
  types.py
  permissions.py
  policy.py
  authentication.py
  authorization.py
  audit_redaction.py

apps/api/app/models/security.py
apps/api/app/models/configuration.py
apps/api/app/repositories/security_repository.py
apps/api/app/repositories/configuration_repository.py
apps/api/app/services/four_eyes_approval_service.py
apps/api/app/services/identity_admin_service.py
apps/api/app/services/audit_service.py
apps/api/app/services/configuration_service.py
apps/api/app/services/kill_switch_service.py
apps/api/alembic/versions/0002_platform_security_foundation.py

packages/evaluation/protocol/
scripts/milvus/
infrastructure/versions.env
docker-compose.yml
scripts/bootstrap_tenant.py
scripts/issue_local_token.py
```

实际阅读升级后的工作树时，每个文件都用第 102 章模板记录：职责、不负责的事、公开契约、trust boundary、不变量、事务、恢复、持久化和测试。

## 第 153 章：AuthorizedActor、Permission 与认证授权链

### 153.1 Target contract

Plan 01 的精确类型使用 `user_id` 表示自然人身份，不需要让 token 或调用方传另一个审批身份字段：

```python
class ActorType(StrEnum):
    HUMAN = "human"
    SERVICE_ACCOUNT = "service_account"
    AGENT = "agent"
    SYSTEM = "system"


class HumanRole(StrEnum):
    CASE_HANDLER = "case_handler"
    COMPLIANCE_REVIEWER = "compliance_reviewer"
    KNOWLEDGE_MANAGER = "knowledge_manager"
    SYSTEM_ADMINISTRATOR = "system_administrator"
    AUDIT_RISK_READER = "audit_risk_reader"


class ResourceType(StrEnum):
    CASE = "case"
    POLICY = "policy"
    EXPERIENCE = "experience"
    TENANT = "tenant"


@dataclass(frozen=True, slots=True)
class AuthorizedActor:
    actor_id: UUID
    actor_type: ActorType
    user_id: UUID | None
    tenant_id: UUID
    membership_id: UUID | None
    roles: frozenset[HumanRole]
    direct_permissions: frozenset[str]
    correlation_id: str
```

`AuthorizedActor` 只装标识符和 grants。它不装 Case 正文、附件文本、密码 hash、JWT、密钥或任意业务正文。`frozen + slots` 减少执行中被静默改写或随意加字段的风险。

### 153.2 为什么角色和直接权限分开

角色提供常用职责的基础权限；`case.assign`、`case.reassign`、`case.escalate`、Legal Hold 和平台 Kill Switch 等高敏能力独立授予。不能因为某人是 Compliance Reviewer 就自动获得 Legal Hold，也不能因为是 System Administrator 就 `*`。

```python
ROLE_PERMISSIONS: Mapping[HumanRole, frozenset[str]] = {
    HumanRole.CASE_HANDLER: frozenset({
        "case.create", "case.read", "case.update", "case.run",
        "attachment.upload", "attachment.read", "review.submit",
    }),
    # 其余角色同样显式列举；没有继承链和通配符。
}


def has_base_permission(actor: AuthorizedActor, permission: str) -> bool:
    known_permissions.require_known(permission)
    role_permissions = set().union(
        *(ROLE_PERMISSIONS[role] for role in actor.roles)
    )
    return permission in role_permissions or permission in actor.direct_permissions
```

上面代码只回答“具备候选基础权限吗”。资源读取还需要 tenant、Case creator/assignee/explicit grant 等 scope；高敏动作还需要对象状态和职责分离。

### 153.3 JWT 不是授权快照

本地和正式认证都要求显式验证：

```text
iss, aud, sub, tenant_id, iat, exp, jti
```

签名算法来自受控配置，不从 token header 任意接受；issuer、audience、时间和最大本地 token 生命周期均校验。JWT 没有 role claim。流程为：

```python
async def get_current_actor(request: Request) -> AuthorizedActor:
    identity = token_validator.validate(request)
    return await authorization.resolve_human_actor(
        user_id=identity.user_id,
        tenant_id=identity.requested_tenant_id,
        correlation_id=request.state.correlation_id,
    )
```

解析时从 PostgreSQL 读取当前 active user、tenant、membership、role assignments、direct grants 和 resource grants。因此管理员刚撤销某个 grant 后，旧 token 不会继续携带旧授权直到过期。

### 153.4 401、403、404 的安全语义

| 情况 | 响应 | 原因 |
|---|---:|---|
| token 缺失、无效、过期 | 401 | 尚未建立可信身份 |
| user/tenant/membership inactive | 403 | 身份已知但不能在该 tenant 行动 |
| object read 的 tenant/scope 不匹配 | 404 | 避免泄漏对象是否存在 |
| 已有资源访问但动作权限不足 | 403 | 可以安全说明动作被禁止 |
| 未知 permission 字符串 | fail closed | 代码/配置错误，追加安全 operational audit |

不要到处手写这个映射。Authorization/domain error 经过统一安全错误转换，测试固定 reason code 和不泄露行为。

### 153.5 Resource scope 是 SQL 问题

Case Handler 的可读 Case 不是“tenant 下全部 Case 再由 Python 筛选”，而是数据库查询本身只返回：自己创建、当前分配给自己、或有 active explicit Case grant 的记录。Reviewer/Audit Reader 同样按 review assignment 或显式 grant。

```python
async def list_cases(self, *, actor: AuthorizedActor) -> Sequence[Case]:
    await self.authorization.require(actor, "case.read")
    allowed_ids = await self.authorization.authorized_case_ids(actor)
    stmt = (
        select(Case)
        .where(Case.tenant_id == actor.tenant_id)
        .where(Case.id.in_(allowed_ids))
    )
    return tuple((await self.session.scalars(stmt)).all())
```

Repository 不提供业务入口使用的无 scope `get(id)`。单个对象 read 找不到与越 scope 采用相同外部 404，内部审计仍区分安全 reason。

### 153.6 代码纵切任务

在目标完成态代码中依次回答：

1. `dependencies.py` 如何取得 correlation ID，谁保证它不是模型传入？
2. `authentication.py` 明确允许哪些 issuer/algorithm，是否拒绝生产 local issuer？
3. `authorization.py` 如何把 unknown permission fail closed？
4. `security_repository.py` 如何排除 inactive membership、revoked/expired grant？
5. `case_repository.py` 的 SQL 如何编码 creator/assignee/explicit grant？
6. `routers/cases.py` 是否还有 raw `tenant_id`、`actor_role` 或 dict actor？
7. 404 与 403 在何处映射，日志是否会暴露目标对象？

用以下搜索证明旧路径退出活动代码：

```powershell
rg -n "_ROLE_HIERARCHY|require_roles|current_user\[|Bearer dev-token|DEMO_AUTH_TOKEN|role.*claim" aus-finops-ai-copilot/apps/api
```

搜索结果需要人工判读。测试 fixture、migration note 或明确 quarantine 文档可以出现历史字符串；活动授权代码不可以。

## 第 154 章：Security Migration、Repository 与并发约束

### 154.1 Expand/Migrate/Contract

安全迁移不能一次 drop 旧列。Plan 01 使用三阶段思想：

```text
Expand：增加 membership/grant/approval/config/Kill Switch/audit 结构
Migrate：按明确规则迁移旧 user/role，同时拒绝继承危险权限
Contract：在后续确认活动路径退出后再删除旧字段/兼容代码
```

迁移必须可重试、可审计。旧 `admin` 不得到 Case grant，旧 `compliance_lead` 不自动得到 Legal Hold。旧审计保留，不因 schema 升级重写历史。

### 154.2 权威表族

```text
tenant_memberships
membership_role_assignments
permission_grants
resource_permission_grants
approval_requests
approval_decisions
configuration_versions
active_configurations
kill_switch_states
kill_switch_events
audit_logs（扩展 actor/scope/safe metadata + immutability trigger）
```

每个表都应有 tenant/identity/version/status/time 等足以重建当时授权的字段。角色和 grant 的当前有效性不是只看一行存在，而是 active 状态、有效期、membership 状态与撤销/版本共同决定。

### 154.3 数据库约束不是重复代码

关键约束包括：

- 同 membership、permission 只有一个 active direct grant；
- 同 membership、resource、permission 只有一个 active resource grant；
- 同 approval request、actor 只有一个 decision；
- decision actor 不能是 proposer；
- audit UPDATE/DELETE 由 trigger 拒绝；
- active configuration 通过 version CAS 更新；
- Kill Switch transition 通过 version CAS。

Service 提前检查用于返回清晰错误；数据库约束用于防止两个并发事务都通过检查。

### 154.4 Repository 的锁语义

```python
class SecurityRepository:
    async def get_active_membership_for_update(
        self, *, tenant_id: UUID, user_id: UUID
    ) -> TenantMembership: ...

    async def list_active_resource_grants(
        self, *, membership_id: UUID, permission: str
    ) -> tuple[ResourcePermissionGrant, ...]: ...


class ConfigurationRepository:
    async def compare_and_swap_active(
        self,
        *,
        key: str,
        tenant_id: UUID | None,
        expected_version: int,
        configuration_version_id: UUID,
    ) -> ActiveConfiguration: ...
```

“for update” 不是所有读取默认加锁。只有变更同一授权/审批/active pointer 的事务需要确定并发顺序；普通授权读取使用一致的有效投影和事务隔离。

### 154.5 迁移回滚为什么受限

如果新 schema 已产生 approval、grant、Kill Switch 或 audit 业务事件，简单 downgrade 会丢失不可替代的审计真相。因此迁移文档要说明：无新业务数据的纯测试 fixture 可以 downgrade；已有新域事件时拒绝 downgrade，采用前滚修复或专门迁移。

### 154.6 竞态练习

#### 练习 1：重复 grant

两个管理员同时批准同一目标的相同 permission grant。应用层都在提交前看到“尚无 active grant”。正确结果是什么？

<details>
<summary>参考答案</summary>

业务审批 request/decision 本身应由 request 状态、decision 唯一约束和锁控制；最终 grant 表的 active 唯一约束提供最后防线。一个事务创建 grant，另一个得到确定性冲突或读取已完成结果，不能生成两个 active grant，也不能用最后写入覆盖审计。

</details>

#### 练习 2：撤销与请求同时发生

Reviewer 发起 Case read 时 membership 正在被撤销。能否只在请求开始时检查一次？

<details>
<summary>参考答案</summary>

不能把一个早期布尔值当永久能力。Actor resolution 给出请求期可信身份，Domain Service/Repository 在实际资源操作处再次执行 scope；高敏长流程还要在提交点重新验证必要 grant。具体一致性需由事务和对象操作边界定义，不能让 JWT role claim 固化旧权限。

</details>

#### 练习 3：CAS 丢失更新

两个请求都基于 active config version 4 激活不同 version。正确实现中发生什么？

<details>
<summary>参考答案</summary>

`UPDATE ... WHERE version = 4` 只有一个事务成功并把 projection version 推进。另一个更新行数为零，返回 typed CAS conflict，调用方重新读取并作出新决定；不能静默 last-write-wins。

</details>

## 第 155 章：四眼治理、不可变审计与 Kill Switch

### 155.1 Generic platform approval 的边界

Plan 01 的 `FourEyesApprovalService` 只服务平台高风险访问变更、Kill Switch restore 和安全功能启用。它不能被后续代码滥用成 Draft、政策、Evidence、Experience 或 Alias 的通用“批准表”；这些对象有不同审批人、视图、依赖和失效语义。

```python
class ApprovalPurpose(StrEnum):
    HIGH_RISK_ACCESS_CHANGE = "high_risk_access_change"
    KILL_SWITCH_RESTORE = "kill_switch_restore"
    SECURITY_FEATURE_ENABLE = "security_feature_enable"


class ApprovalRequestStatus(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    CANCELLED = "cancelled"
    EXPIRED = "expired"
```

Request 绑定 `target_type + target_id + target_version + target_hash + expires_at`。这样第二人批准的是精确对象，而不是一个后来可能已变化的名字。

### 155.2 `decide()` 的拒绝清单

```text
actor 不是 HUMAN
actor.user_id 与 proposer 相同
同一 actor 重复 decision
target version/hash 已变化
request 已终态或过期
membership 已 inactive/revoked
decision 当下缺少所需 permission
```

同一自然人切换两个角色没有用，因为比较的是 `user_id`，不是 role。Service Account、Agent、Worker 和 System actor 永远不能补第二只眼。

### 155.3 访问变更原子提交

第二个有效 decision 使 request 满足条件时，同一 PostgreSQL 事务执行：

```text
lock request/target
  -> revalidate actor/permission/version/hash/expiry
  -> append decision
  -> compute request approved
  -> apply role/permission/resource grant change
  -> append redacted audit
  -> commit
```

若 audit 写入或 grant mutation 失败，整个事务回滚。不能出现“审批显示通过但权限未变”，也不能权限已变却没有审计。

### 155.4 AuditRedactor 不是删除所有字段

审计需要足够信息回答谁、何时、在何 tenant、对哪个资源、执行什么、结果为何、使用哪个版本；同时不能保存正文和秘密。

两种策略要区分：

- `password`、`token`、`secret`、credential 等字段递归 redaction；
- complaint/document/query raw text 等禁止字段直接拒绝整个审计 DTO，而不是静默删掉后让开发者误以为事件完整。

`AuditService.record()` 加入调用方事务且不自行 commit。PostgreSQL trigger 拒绝 `audit_logs` 的 UPDATE/DELETE；更正只能追加新事件。

### 155.5 Audit scope

System Administrator 持有 `audit.read_operational`，可看配置、身份、健康、Kill Switch 的脱敏运维事件。Case-domain audit 需要 `audit.read_case` 和该 Case resource scope。即便审计表同在一个 tenant，也不能 tenant-wide 返回 Case before/after body。

### 155.6 Config version 与 active projection

```text
ConfigurationVersion：不可变 payload、schema version、canonical hash、creator、时间
ActiveConfiguration：tenant/global + key 当前指向 + projection version
```

创建版本时按 key 对应的注册 Pydantic schema 验证；未知 key fail closed。普通环境布尔值只可用于进程 bootstrap，不得替代业务 feature 的数据库 active version。

### 155.7 Kill Switch 非对称状态机

```text
disengaged --engage--> engaged
engaged --request_restore--> restore_pending
restore_pending --second-human approval + CAS restore--> disengaged
```

Engage 是单个有明确权限的人可以立即执行的安全动作；restore 会重新扩大系统能力，所以必须四眼。Tenant administrator 不自动拥有 global/platform switch 权限。

每次 transition 同事务追加 `KillSwitchEvent + AuditLog`。入口处使用：

```python
await kill_switch_service.require_enabled(
    tenant_id=actor.tenant_id,
    feature_key="workflow.start",
)
```

后续每个 Plan 把自己的能力入口接入，而不是让 Plan 01 预先猜测全部 feature。

### 155.8 审查题

```python
async def restore_switch(actor, switch):
    if "system_administrator" in actor.roles:
        switch.state = "disengaged"
        await session.commit()
```

至少存在：没有独立 permission、没有 platform/tenant scope、没有第二人、没有 target version/hash、没有 CAS、没有 event/audit 同事务、没有 inactive/expiry 重验、直接可变对象、可能同一人先 engage 后 restore 等问题。

## 第 156 章：统一实验协议与 Milvus 开发基础

### 156.1 为什么实验协议属于安全基础

Top-K、RRF、模型、隐私阈值、预算和容量参数会改变系统行为。若每个 Plan 自己挑数据、看完 holdout 再加候选或用平均分覆盖泄漏，版本化配置就只是把未经治理的数字保存得更正式。

Plan 01 因此先定义跨计划协议：

```text
DatasetSplitRole:
  tuning
  locked_holdout
  hard_security
  capacity
  business_uat
```

分组按最高可用的 Case、附件、source version 或 source document identity。Parent、Child 和派生 artifact 不能跨 tuning/holdout；否则模型会通过同源文本泄漏获得虚假高分。

### 156.2 Protocol 的证据链

```text
预注册 parameter keys 和候选空间
  -> dataset manifest + group hashes + rights/governance
  -> primary/secondary metrics + required slices + hard gates
  -> deterministic/stochastic trial policy
  -> latency cold/warm/warmup/repetition/resource ceiling
  -> human labeling rubric + independent judgment + adjudication
  -> stopping/tie-break/Pareto/rejection rules
  -> report 绑定 code/dependency/env/dataset/corpus/config hashes
```

随机候选需要 pilot variance、sampling setting、重复数、summary statistic 和置信区间方法。人工高风险标签需要版本化 rubric、角色归属、独立判断和追加式分歧裁决。任何 hard security/legal/privacy/data-handling failure 直接拒绝候选。

### 156.3 Locked holdout 污染场景

团队看完 holdout 后发现 BM25 权重候选都不理想，于是新增三个候选继续跑同一 holdout。正确处理不是“这次只看一下”：该 dataset version 已不能作为未见留出证明，需要登记污染，创建新的数据版本/留出策略。候选空间必须在查看 locked holdout 前预注册。

### 156.4 Milvus 版本不能猜

`candidates.json` 保存候选 Milvus/etcd/MinIO/PyMilvus 精确版本和官方兼容证据。Compatibility runner 在隔离 Compose project 中验证：

- Docker/Compose/架构/资源事实；
- 容器健康、PyMilvus 连接、auth/RBAC；
- dense insert/search；
- 内置 BM25 Sparse + native RRF；
- Strong write/read；
- Alias create/swap；
- cleanup；
- 报告不含秘密。

只有候选完整通过并经用户明确批准，才生成 `infrastructure/versions.env`，其 hash 绑定报告。任何 image 使用 `latest` 都不通过。

### 156.5 两个 MinIO

```text
minio                应用业务文件：附件、artifact
milvus-minio         Milvus 内部 segment/object：可重建投影
```

二者不同 volume、credential 和网络可见性。`milvus-minio` 与 etcd 不暴露 host port；Milvus 开发端口只绑定 `127.0.0.1`。Plan 01 不把 Milvus 加入 API readiness，因为活动 Retrieval 尚未在 Plan 04 启用。

### 156.6 Service Account 的负权限

```text
svc_retrieval_service       -> milvus_retrieval_reader
svc_milvus_worker           -> milvus_index_writer
svc_milvus_collection_admin -> milvus_admin
```

Plan 01 先授予 database-level prerequisite；Plan 04 在物理 Collection 存在后再收紧 family-specific grants。必须用负测试证明：reader 不能 create/write/delete；writer 不能 create/drop/Search；普通 Worker、Dispatcher、Web、Agent 无 Milvus credential；API 只得 reader credential；Milvus MinIO 不能访问应用 bucket/volume。

### 156.7 依赖锁与 Compose 单一真相

根 `docker-compose.yml` 是唯一可执行 Compose。旧 `infrastructure/docker/docker-compose.yml` 只保留迁移说明，不能同时维护第二套栈。API/Worker 从 Python 3.12 Linux clean container 生成完整 transitive lock 并由 Dockerfile 只安装 lock；Web 固定 Node 22/npm 10，使用 `npm ci`。

依赖锁测试从干净环境安装两次并比较 manifest，不能用当前开发机“刚好可 import”作证据。

### 156.8 开发 Persona 与普通 JWT

每个开发 tenant 至少有：五类角色、两名不同 System Administrator、一个 multi-role、一个 active no-role、一个跨两个 tenant 的 user，以及 allowed/denied explicit Case grants。数据必须为合成投诉；seed 政策/历史资料不自动获批准。

`bootstrap_tenant.py` 只在 local、要求两个不同现有 human user、幂等创建初始管理员并追加 audit，不打印 token/password。`issue_local_token.py` 只在 local、验证 active membership、签发短期无 role claim 普通 JWT，默认只输出控制台。

## 第 157 章：Plan 01 实战、测试与面试验收

### 157.1 实战 A：授权决策表

为以下 Persona 制作矩阵：Case Handler、Compliance Reviewer、Knowledge Manager、System Administrator、Audit Reader、multi-role、no-role、Service Account。列至少以下动作：

```text
case.read
case.run
case.assign
policy.upload
policy.approve
audit.read_operational
audit.read_case
tenant.identity.manage
tenant.kill_switch.engage
platform.kill_switch.restore
records.legal_hold.issue
```

每格不能只写允许/拒绝；还要写角色基础 permission、direct permission、resource scope、对象状态和需要的四眼条件。

### 157.2 实战 B：从 token 到 Case SQL

选一个“Case Handler 读取明确授权但未分配给自己的 Case”场景，画出：JWT claims → actor resolution SQL → AuthorizedActor → `require(case.read)` → authorized Case IDs query → Case repository query → audit/error。再改变为另 tenant 同 ID，解释为什么外部是 404。

### 157.3 实战 C：四眼竞态测试

设计真实 PostgreSQL integration test：

```python
async def test_same_user_with_two_roles_cannot_complete_access_change(): ...
async def test_service_account_cannot_decide(): ...
async def test_stale_target_hash_rejects_second_decision(): ...
async def test_two_concurrent_second_decisions_apply_one_grant(): ...
async def test_grant_and_audit_roll_back_together(): ...
```

并发测试必须用两个独立数据库 transaction/connection，不能顺序调用后声称覆盖竞态。

### 157.4 实战 D：Audit 攻击测试

构造嵌套 payload，包含 token、password、complaint text、query text 和安全元数据。验证 secrets 被递归 redacted，raw body/query 导致 DTO 拒绝，数据库 UPDATE/DELETE trigger 失败，System Administrator 看不到 Case audit，授权 Audit Reader 只能看有 scope 的 Case。

### 157.5 实战 E：Kill Switch 时序

画出管理员 A engage、管理员 A request restore、管理员 A self-decision 被拒绝、管理员 B 批准、target version 未变、CAS restore、Event/Audit 同事务。随后加入管理员 B membership 在批准前被撤销，说明为什么 restore 必须失败。

### 157.6 实战 F：实验协议审查

给定一个数据集把同一附件的 Parent 放 tuning、Child 放 holdout；候选参数在首次 holdout 后扩大；随机模型只跑一次；人工标签由模型作者本人裁决；报告只给总体平均值。逐条写出 violation reason 和修复方式。

### 157.7 目标完成态验证命令

这些命令用于其他 Agent 完成 Plan 01 后的代码阅读与验证；若目标文件尚未实施，失败说明实现未就绪，不应改写教材预期。

```powershell
python -m pytest apps/api/tests/security -q
python -m pytest apps/api/tests/integration/test_security_migration.py apps/api/tests/integration/test_resource_scope.py apps/api/tests/integration/test_kill_switch_transaction.py -q
python -m pytest tests/evaluation/protocol -q
python -m packages.evaluation.protocol.validation --schema artifacts/evaluation/experiment-protocol.schema.json --self-test
python -m pytest tests/infrastructure/test_version_lock.py tests/infrastructure/test_compose_contract.py tests/infrastructure/test_milvus_rbac.py tests/infrastructure/test_dependency_locks.py -q
python -m ruff check apps/api/app apps/api/tests scripts packages/evaluation/protocol
python -m mypy apps/api/app packages/evaluation/protocol
```

基础设施 Gate 还必须实际运行 compatibility runner、Compose、Milvus RBAC bootstrap/verifier；不能因 Docker 测试被 skip 就声称 Plan 01 完成。

### 157.8 面试追问

1. 为什么 token 中不放 role？如果性能有压力怎样优化而不改变真相来源？
2. 为什么 System Administrator 能读 operational audit 却不能读 Case audit？
3. 404 防枚举会不会妨碍内部调试？怎样保留安全可观察性？
4. App check 和 DB constraint 为什么都要？各自解决什么？
5. 为什么 generic platform approval 不能复用为 Draft approval？
6. 为什么 engage 单人、restore 双人不是逻辑不一致？
7. 为什么 AuditRedactor 对正文采取 reject，而对 secret 采取 redact？
8. 为什么 active config 用 pointer/CAS，而不是更新原 JSON？
9. 为什么 holdout 泄漏属于安全基础问题？
10. 为什么 Plan 01 引入 Milvus 却不把它加入 API readiness？
11. 为什么 writer 需要按主键 Query 却不能 Search？
12. 如何证明 universal dev token 已经真正退出活动路径？

### 157.9 单元 02 通过标准

必须同时具备：

- 准确画出 token → actor → permission → resource SQL；
- 在授权矩阵中不出现角色等级或 `admin=*`；
- 解释至少五个数据库竞态约束；
- 完成四眼与 Kill Switch 故障时序；
- 找出实验协议中的 source-group/holdout/hard-gate 问题；
- 能解释 Milvus 两个 MinIO、三 Service Account 和负权限；
- 目标实现存在时，实际运行相应 unit/integration/infrastructure Gate 并阅读失败原因；
- 在连续面试追问中不泄漏 Case 权限、不把测试 skip 当通过。

单元 02 通过后进入 Plan 02 可靠运行时：重点从“谁能做什么”转向“一次业务交互如何在重复投递、崩溃、取消和恢复下仍保持唯一且可审计”。

## 第 158 章：学习单元 03 导航——Plan 02 可靠运行时

本单元内容提前准备，学习状态仍为“未开始”。只有单元 01 和 Plan 01 安全基础通过后，才能正式验收 Plan 02，因为所有 Run、消息和控制 API 都依赖可信 `AuthorizedActor`、resource scope、Audit、Configuration 与 Kill Switch。

### 158.1 Plan 02 的核心命题

可靠运行时要同时满足：

```text
一个 Case 一个长期主 Conversation
一个 Conversation 同时一个活动 Turn
一个 Turn 可以有多个技术 Run Attempt
API 提交后即使 broker 不可用也不丢任务
Broker/Dispatcher/Worker 重复投递不重复业务副作用
Worker crash 可从同一 Run checkpoint 恢复
终态技术重试才创建同 Turn 下的新 Run
取消、人工中断和 SSE 断线都有明确语义
Celery 永远不是业务状态真相
```

“可靠”不是承诺 exactly-once delivery。系统接受 at-least-once delivery，并用 PostgreSQL 事务、唯一约束、CAS、lease、operation idempotency 和 checkpoint 把重复变成同一业务结果。

### 158.2 17 个 Task 的五条纵切

| 纵切 | Task | 核心产物 | 验收问题 |
|---|---|---|---|
| 领域状态 | 1～4 | enums、state machine、migration、repository | 哪个约束保证唯一，哪个状态能转换 |
| 输入与接受 | 5～8 | 加密 Message、Conversation、Turn 事务、API/legacy quarantine | 请求何时算被接受 |
| 异步执行 | 9～11 | Dispatcher、PostgreSQL Checkpointer、leased Worker、operation | 崩溃/重复为何不重复副作用 |
| 控制与事件 | 12～15 | cancel/retry/interrupt、SSE、mutation lock、Watchdog | same-Run recovery 与 retry 如何区分 |
| 校准与 Gate | 16～17 | reliability config、process/queue separation、ADR/runbook/evidence | 哪些数值已由实验批准 |

### 158.3 目标文件地图

```text
packages/schemas/runtime_types.py
packages/schemas/runtime_state.py
apps/api/app/domain/runtime/types.py
apps/api/app/domain/runtime/state_machines.py
apps/api/app/domain/runtime/retry_policy.py

apps/api/app/models/conversation.py
apps/api/app/models/runtime.py
apps/api/app/repositories/conversation_repository.py
apps/api/app/repositories/runtime_repository.py
apps/api/app/repositories/outbox_repository.py
apps/api/app/repositories/run_event_repository.py

apps/api/app/services/conversation_service.py
apps/api/app/services/turn_service.py
apps/api/app/services/run_lifecycle_service.py
apps/api/app/services/run_control_service.py
apps/api/app/services/interrupt_service.py
apps/api/app/services/run_event_service.py
apps/api/app/services/sse_service.py
apps/api/app/services/conversation_lock_service.py

apps/worker/worker/dispatchers/outbox_dispatcher.py
apps/worker/worker/runtime/
apps/worker/worker/tasks/agent.py
apps/worker/worker/watchdogs/run_watchdog.py
scripts/langgraph/
scripts/runtime/
```

### 158.4 五条阅读链

```text
Start Turn：router -> TurnService -> Conversation/Message/Turn/Run/Event/Outbox/Audit
Dispatch：OutboxRepository -> Dispatcher -> Celery(run_id) -> Agent task
Execute：Run loader -> lease -> lifecycle -> GraphExecutionPort -> operation/checkpoint
Control：RunControl/Interrupt -> state transaction -> Outbox generation -> same/new Run
Observe：RunEventService -> PostgreSQL cursor -> SseService -> reconnect
```

每条链都要回答：谁注入 tenant/actor、哪张表是权威、哪个事务原子、重复 key 是什么、何时释放 active Turn、异常正文是否会持久化。

## 第 159 章：状态机、RuntimeRunState 与数据库约束

### 159.1 Conversation、Turn、Run 的状态粒度

```python
class ConversationStatus(StrEnum):
    ACTIVE = "active"
    CLOSED = "closed"
    ARCHIVED = "archived"


class TurnStatus(StrEnum):
    ACCEPTED = "accepted"
    RUNNING = "running"
    CANCELLING = "cancelling"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"


class RunStatus(StrEnum):
    QUEUED = "queued"
    LEASED = "leased"
    RUNNING = "running"
    CANCELLING = "cancelling"
    INTERRUPTED = "interrupted"
    AWAITING_HUMAN = "awaiting_human"
    COMPLETED = "completed"
    FAILED = "failed"
    CANCELLED = "cancelled"
    RESOURCE_LIMIT_REACHED = "resource_limit_reached"
```

Turn 不需要 `awaiting_human`：Run 等人时，Turn 保持 `running`，因此 Conversation active-turn lock 继续占用；Worker lease 已释放，不浪费执行容量。

### 159.2 特权恢复边

普通业务状态转换与恢复转换不同：

- `RUNNING/LEASED -> QUEUED` 只允许 reason=`worker_crash_recovery`、lease 已过期且由 Watchdog 决定；
- `Turn FAILED -> ACCEPTED` 只允许 reason=`technical_retry_reacquire`，持有 Conversation row lock 且没有其他活动 Turn；
- terminal Run 永不回到 queued，终态 retry 创建新 Run；
- completed/cancelled/resource-limit terminal 状态没有普通出边。

如果只检查 `(current, target)`，普通 API 就可能滥用恢复边。Transition API 还需 authority、reason 和必要的 lease/lock evidence。

### 159.3 其他状态机

```text
Outbox: pending -> leased -> dispatched | pending | dead_letter
Interrupt: open -> resolved | cancelled | superseded
```

`leased -> pending` 表示 transient send failure 或 lease 回收；`dispatched` 不是 Run completed。Interrupt 终态不可重新打开，新的领域任务需要新 interrupt 对象或明确 supersession。

### 159.4 RuntimeRunState 只装引用

```python
class DomainObjectRef(BaseModel):
    object_type: str
    object_id: UUID
    version: int
    content_hash: str | None = None


class RuntimeRunState(BaseModel):
    schema_version: Literal["1"]
    run_id: UUID
    turn_id: UUID
    conversation_id: UUID
    tenant_id: UUID
    case_id: UUID
    triggering_actor_id: UUID
    turn_request_message_id: UUID
    turn_type: TurnType
    validated_plan_ref: DomainObjectRef | None = None
    current_node_id: str | None = None
    completed_node_ids: Sequence[str] = ()
    domain_refs: Sequence[DomainObjectRef] = ()
    budget_snapshot_ref: DomainObjectRef | None = None
    interrupt_ref: RuntimeInterruptRef | None = None
    last_business_event_id: int | None = None
```

Pydantic `extra="forbid"` 加递归 forbidden-key validator，拒绝 complaint/message raw text、prompt、tool output、secret、vector、hidden reasoning 和序列化领域对象。Checkpoint 的目标是恢复控制流，不是复制数据库或保存模型上下文。

### 159.5 Runtime schema

Plan 02 新增的权威表：

```text
conversations
conversation_messages
conversation_turns
conversation_summaries
agent_runs
run_operations
runtime_interrupts
run_events
outbox_events
```

旧 `workflow_runs` 不回填为 `agent_runs`，旧 citation/review 也不重指向新对象。历史执行保持 `legacy_reference`，避免把旧 LLM 输出提升为新领域真相。

### 159.6 最关键的数据库约束

```sql
-- 每 Case 一个 Conversation
UNIQUE (case_id)

-- 同一 Conversation 一个活动 Turn
UNIQUE (conversation_id)
WHERE status IN ('accepted', 'running', 'cancelling')

-- 请求与 Attempt 幂等
UNIQUE (conversation_id, client_request_id)
UNIQUE (turn_id, attempt_no)
UNIQUE (turn_id, client_request_id)

-- 节点副作用与异步投递幂等
UNIQUE (run_id, node_id, operation_key)
UNIQUE (event_key)
UNIQUE (idempotency_key) -- Outbox
```

此外：每 Conversation message sequence 唯一；同一 Run/领域任务只有一个 open interrupt；`checkpoint_thread_id = run_id::text`；lease owner/expiry 成对；版本、序号、attempt 均为正；Message、Summary、RunEvent 和 completed RunOperation 有 append-only trigger。

### 159.7 为什么内容 fingerprint 不唯一

用户可以合法地发送两次完全相同的话。`content_fingerprint` 用于审计比较与关联，不应加 unique constraint。真正的请求幂等由 `Idempotency-Key/client_request_id` 负责；这两个概念不能混用。

### 159.8 状态机练习

判断以下操作是否合法，并写出 authority/evidence：

1. `FAILED Run -> QUEUED`：非法；新建 Attempt。
2. `RUNNING -> QUEUED`：仅 lease 过期且 Watchdog 依据 recovery policy。
3. `AWAITING_HUMAN -> QUEUED`：领域 resolution 已提交，同一 Run/thread resume。
4. `Turn FAILED -> ACCEPTED`：仅 controlled retry reacquire 且 Conversation 无其他 active Turn。
5. `Outbox DISPATCHED -> PENDING`：非法；发送后崩溃由原 leased 记录超时前不会标 dispatched，随后重复投递。
6. `Interrupt RESOLVED -> OPEN`：非法；创建新 interrupt 或明确的新领域任务。

## 第 160 章：加密 Message、Conversation 与原子接受事务

### 160.1 MessageCipher contract

Message 使用 application-level AES-256-GCM。目标接口：

```python
class MessageCipher(Protocol):
    def encrypt(
        self, *, plaintext: str, associated_data: bytes
    ) -> EncryptedPayload: ...

    def decrypt(
        self, *, encrypted: EncryptedPayload, associated_data: bytes
    ) -> str: ...
```

Associated data 是 canonical：

```text
tenant_id|conversation_id|message_id|sequence_no|message_type
```

攻击者把 ciphertext 搬到另一个 tenant/message/sequence 时，GCM authentication 必须失败。HMAC-SHA256 content fingerprint 使用与 encryption 不同的 key derivation label，不能使用 plaintext hash。随机 nonce 让相同明文 ciphertext 不同，而 fingerprint 可稳定比较。

本地开发使用 ignored env 中的 versioned base64 32-byte key；staging/production 拒绝 local provider。生产 KMS/envelope topology 是独立部署设计，不能在 Plan 02 猜测。

### 160.2 谁可以解密

只有 `ConversationService` 在授权后创建读取投影并解密。Dispatcher、metrics、lease loader 和普通 Repository projection 不返回 ciphertext，更不能返回 plaintext。日志、SSE、checkpoint、Audit 都不能保存 Message 正文。

### 160.3 Conversation 创建

新 Case 与 primary Conversation 在同一事务创建。开放的 legacy Case 第一次访问时 lazy `ensure_for_open_case()`：并发创建依靠 unique Case constraint，一个事务获胜，另一个捕获冲突并重读同一 Conversation。Closed legacy Case 保持 read-only，不创建 Conversation。

迁移 audit 标记 `source=legacy_open_case`，但不复制旧 Run、消息或 AI 输出。

### 160.4 Start Turn 的十步事务

```text
1. authorize actor，锁 Case/Conversation
2. 检查 Kill Switch 与 TurnStartPrecondition
3. duplicate client_request_id 返回原 IDs
4. 加密并 append command/user Message
5. 插入 active Turn，CAS 更新 conversation.active_turn_id
6. 插入 Run attempt 1，checkpoint_thread_id = run_id
7. 插入 run_queued Event
8. 插入 Outbox agent.run.requested:{run_id}:dispatch:1
9. append Audit
10. request session commit，返回 202
```

任一步注入失败，Message、Turn、Run、Event、Outbox、Audit 和 active pointer 全部回滚。API 进程不发送 Celery。

### 160.5 两种幂等与一种冲突

- 同一个 `Idempotency-Key` 重放：返回相同 conversation/turn/run/cursor，`duplicate_request=true`；
- 同一业务请求因 HTTP timeout 重发：由上面规则吸收；
- 两个不同 request ID 同时向同 Conversation 发消息：一个 `202`，一个稳定 `409 conversation_turn_active`，第二条不排队。

不同 Case/Conversation 可并行。系统不应通过全局锁换取简单性。

### 160.6 API contract

```text
POST /api/v1/cases/{case_id}/conversation/start
GET  /api/v1/cases/{case_id}/conversation
POST /api/v1/conversations/{conversation_id}/turns
GET  /api/v1/runs/{run_id}
POST /api/v1/runs/{run_id}/cancel
POST /api/v1/runs/{run_id}/retry
GET  /api/v1/runs/{run_id}/events?after={cursor}
```

Start/Turn 返回 202；`Idempotency-Key` 必须是 UUID；body 不接受 tenant、actor、run 或 Case scope override。Route 只调用权限 dependency 与 Domain Service，不写 status、不发任务。

旧 `POST /cases/{id}/run-workflow` 和 `POST /workflow/runs/{id}/continue` 返回 410 `legacy_workflow_mutation_retired`。Authorized legacy GET 标记 `record_classification=legacy_reference`，并移除 raw state snapshot/error body。

### 160.7 Plan 间 fail-closed

Plan 02 的 runtime shell 可独立验证，但真实六 Agent Graph 到 Plan 05 才激活，附件 readiness 到 Plan 03 才提供。此前 `GraphRuntimeNotEnabled` 返回稳定 `agent_graph_not_enabled`，precondition 明确阻断，不允许请求参数开启 legacy Graph。

## 第 161 章：Outbox、Checkpointer、Lease 与 Operation Idempotency

### 161.1 Dispatcher route 是白名单

```python
DISPATCH_ROUTES = {
    "agent.run.requested": DispatchRoute(
        task_name="worker.tasks.agent.execute_run",
        queue_name="agent_interactive",
        payload_key="run_id",
    ),
}
```

Dispatcher 从 Outbox 权威 reference 生成 payload，只发送 `run_id`。未知 route 进入 dead letter；不能把 event 中任意 task name/queue 当指令。

### 161.2 为什么 send 在锁事务外

一个 bounded cycle：短事务用 `FOR UPDATE SKIP LOCKED` 租一批 → commit 释放行锁 → 调 broker send → 再用 lease owner/version 标 dispatched。若持锁进行网络 I/O，会拖长锁、影响公平和故障恢复。

send 成功后、status 更新前崩溃时，lease 超时后会再次 send。同一个 Outbox event 使用确定性 Celery `task_id=outbox_event_id`，但即便 broker 不去重，Worker 也必须吸收重复。

Transient broker failure 更新安全 error code、available time 并回 pending；不能把 raw broker exception 持久化。Outbox delivered/dispatched 只证明消息已发送。

### 161.3 Checkpointer 兼容性 Gate

PostgreSQL Checkpointer 依赖也不能凭包名选择。Compatibility runner 需要证明：

- setup 幂等；
- `thread_id=run_id`；
- connection/process restart 后 checkpoint 存在；
- two-node crash 不重跑完成节点；
- interrupt/resume 使用同一 thread；
- 不同 Run ID 隔离；
- dedicated `langgraph_checkpoint` schema/search_path 受限；
- Worker checkpoint identity 不能 SELECT 业务表；
- API、Dispatcher、frontend、ingestion 无 checkpoint table 权限。

通过报告与用户批准后锁定精确 package version。部署开发 runtime 禁止 `InMemorySaver`。

### 161.4 Worker task 只接收 run_id

```python
@celery_app.task(
    bind=True,
    name="worker.tasks.agent.execute_run",
    acks_late=True,
    reject_on_worker_lost=True,
    ignore_result=True,
)
def execute_run(self: Task, run_id: str) -> None:
    asyncio.run(
        execute_run_async(
            run_id=UUID(run_id),
            worker_id=worker_identity(),
        )
    )
```

Worker 根据 run_id 从 PostgreSQL 重载 tenant/Case/Turn/触发 actor，并重新验证 active membership/permission。Celery payload 中的 tenant/case/user 即使存在也不可信，所以目标契约根本不发送。

### 161.5 Lease version 是 fencing evidence

Claim 将 `queued -> leased`，写 `lease_owner/lease_expires_at` 并推进 version。Heartbeat 要求同 owner 与 expected version。旧 Worker 停顿后恢复，如果新 Worker/Watchdog 已推进 version，它的 heartbeat、event 或 lifecycle commit 会 CAS 失败，不能释放或覆盖新 lease。

Expired lease 不能由任意 Worker自行“抢走”；Watchdog 必须先看 checkpoint 和 operation evidence，做 recovery decision。

### 161.6 RunOperationService

```python
class RunOperationService:
    async def execute_once(
        self,
        *,
        run_id: UUID,
        node_id: str,
        operation_key: str,
        operation: Callable[[], Awaitable[DomainResultRef]],
    ) -> DomainResultRef: ...
```

唯一键 `(run_id,node_id,operation_key)`。节点先通过 Domain Service 提交业务结果并完成 operation，再由 Graph Checkpointer 保存节点边界。若业务 commit 后 checkpoint 前崩溃，重放读取 completed operation 的同一 `DomainResultRef`，不再次执行 callback。

Operation key 必须由稳定业务意图派生，不能每次重放 `uuid4()`。它也不能跨 Run 误共享，否则独立 Attempt 会错误复用结果。

### 161.7 Lifecycle 的原子终结

完成事务同时：Run terminal、Turn terminal、`terminal_run_id`、清空 `conversation.active_turn_id`、释放 lease、append Event/Audit。Awaiting-human 只释放 Worker lease，不清 active Turn。CAS loss 整个事务回滚，不能释放其他 Worker/Run 的 lock。

### 161.8 Same-Run recovery 与 new-attempt retry

| 情况 | Run ID | Attempt | Checkpoint thread | 谁决定 |
|---|---|---:|---|---|
| Worker crash，可安全恢复 | 相同 | 相同 | 相同 | Watchdog + RecoveryPolicy |
| 终态 FAILED 且 error retryable，用户请求 retry | 新 | +1 | 新 Run ID | RunControlService + RetryPolicy |
| 人工 interrupt resolution | 相同 | 相同 | 相同 | InterruptService |
| HTTP/SSE 断线 | 不变 | 不变 | 不变 | 不影响执行 |

把 crash 一律变成新 Run 会重复 Domain 操作并丢失 checkpoint 语义；把 terminal retry 复活旧 Run 会破坏不可变执行历史。

## 第 162 章：Cancel、Retry、Interrupt 与 Active-Turn Mutation Lock

### 162.1 Cooperative cancellation

Cancel 是领域状态请求，不是 Celery force revoke：

- queued Run：可在事务中直接 terminal cancelled，释放 active Turn；
- awaiting-human Run：没有 Worker，能直接取消 interrupt/Run/Turn 并释放 lock；
- running Run：Run/Turn 转 `cancelling`，Worker 在安全边界通过 `CancellationProbe` 完成；
- 正在提交 Domain transaction：先让事务明确成功/失败，再在下一个 boundary 取消；
- 重复 cancel：幂等返回当前控制状态。

强杀线程可能让外部调用/领域提交停在未知边界，无法证明是否应回滚，因此不作为正常取消协议。

### 162.2 Controlled retry

只有 `case.run` actor 可对 deterministic `error_code` 分类为 retryable 的 terminal FAILED Run 发起。Completed、Cancelled、Awaiting-human、hard-safety、authorization、business-conflict 与 resource policy 状态不能技术重试。

Retry 事务：

```text
lock Conversation/failed Turn
  -> revalidate actor、Case version、error retry class
  -> ensure no other active Turn
  -> Turn FAILED -> ACCEPTED（technical_retry_reacquire）
  -> create Run attempt_no+1, retry_of_run_id=old
  -> checkpoint_thread_id=new_run_id
  -> append run_queued event + new Outbox generation + Audit
```

旧失败 Run 不修改。Duplicate retry `client_request_id` 返回同一新 Attempt。

### 162.3 Interrupt/Resume

正确顺序：领域 Review Task 先由 Domain Service 提交 → checkpoint/interrupt reference 持久化 → Run `running -> interrupted -> awaiting_human` → 释放 Worker lease，Turn 继续 running。

Resume API 不接受任意 JSON 让模型或用户改 Graph State。授权 Domain Service 提交 resolution，`InterruptService` 验证 actor permission、task/version/status，再把同一 Run `awaiting_human -> queued`，写新 dispatch generation。`thread_id` 仍是同一 Run ID。

### 162.4 Active Turn 为什么锁 Case mutation

Graph 的输入基线包含 Case 字段与附件 membership。如果 Turn 执行中另一个请求修改 complaint text、product、customer reference、vulnerability/hardship、priority 或附件 attach/detach/replace/delete，后续节点会混用两个版本。

```python
class CaseMutationKind(StrEnum):
    AI_RELEVANT_FIELD = "ai_relevant_field"
    ATTACHMENT_MEMBERSHIP = "attachment_membership"
    READ_ONLY = "read_only"
```

Accepted/running/cancelling/awaiting-human 都阻止 AI-relevant mutation；授权 read/download 仍允许；不同 Case 不受影响。检查位于 Domain Service，与 mutation 同事务，不只在 UI/route。Background operation 还需要 Case version CAS。

### 162.5 为什么不提供消息队列

同 Conversation 活动 Turn 时，第二条用户消息直接 409。若保存为待处理消息，就必须新增消息顺序、撤销、过期、基线版本、优先级、合并意图和用户预期语义，这会改变已确认产品边界。系统让用户等待当前 Turn 终态或取消，而不是隐式排队。

### 162.6 控制竞态练习

#### 取消与完成同时提交

Worker 正在完成 Run，用户请求 cancel。两边都持 expected version。一个 CAS 成功，另一个必须读取 terminal 状态并幂等返回/拒绝；不能出现 Run completed 而 Turn cancelled，Lifecycle 事务负责成组状态。

#### Retry 与新 Turn 同时开始

两者竞争同一 Conversation active slot。持 row lock 与 partial unique constraint 保证只有一个成功；不能给 retry 特殊优先级绕过用户新消息。

#### Interrupt resolution 与取消同时发生

Interrupt/Run version 和事务锁决定一个终态。若取消先成功，resolution 不能重新 queue；若 resolution 先 queue，cancel 可按 queued cancellation 处理，但不能产生两个 dispatch generation 的活动执行。

## 第 163 章：Persistent SSE、Watchdog 与可靠性校准

### 163.1 SSE 只投影业务事件

`run_events.event_id BIGINT` 是全局单调 cursor，但每次读取仍校验 tenant、Run/Case scope。全局 ID 简化 reconnect，不意味着可枚举其他 tenant event。

允许的 event type 包括 queued/started/agent step/draft/compliance/review/cancelling/cancelled/failed/completed。每种类型有独立 `extra=forbid` payload schema。禁止 Prompt、raw query/tool output、stack trace、secret、raw document/complaint、vector 和 hidden reasoning。

### 163.2 Event 幂等

Event 在调用方业务事务内 append，key 例如：

```text
run:{run_id}:status:{version}:{target_status}
```

Unique `event_key` 让状态事务重放不重复产生 UI 事件。Event payload 只携带安全摘要和领域 reference，不是执行日志。

### 163.3 Reconnect

客户端断在 cursor 3，重连 `after=3` 或 `Last-Event-ID: 3`，服务从 PostgreSQL 返回 4、5……且一次有序。Keepalive 是无数据 comment。Terminal event 发送后关闭 stream；HTTP generator disconnect 只取消流读取，不取消 Run。

Plan 08 的 Web client 最终还会在重连/terminal 后拉权威 Run/Draft 状态；SSE 本地 projection 不是唯一真相。

### 163.4 RecoveryPolicy

```python
class RecoveryDecision(StrEnum):
    REDISPATCH_SAME_RUN = "redispatch_same_run"
    FAIL_UNRECOVERABLE = "fail_unrecoverable"
    WAIT_FOR_ACTIVE_LEASE = "wait_for_active_lease"
```

Watchdog 扫 expired candidates 后检查：当前状态、lease、checkpoint、completed operations、pending non-idempotent operation、interrupt/cancelling/terminal。安全时追加 same-Run redispatch Outbox；证据不足时稳定失败并释放/终结；仍有有效 lease 时等待。Watchdog 永不自动新建 Attempt。

### 163.5 Two-node crash test

测试 Graph：Node 1 通过 operation 提交 Domain ref 并 checkpoint；进程在 Node 2 前被终止；expire lease；Watchdog redispatch same run；新 Worker 从 checkpoint 恢复，Node 1 callback 计数仍为 1，Node 2 完成。

该 Graph 只存在 tests/support，生产配置不能选择。不能用 fake Graph 跑通后声称六 Agent 已实现；它只证明 runtime contract。

### 163.6 RuntimeReliabilityConfig 无默认值

```python
class RuntimeReliabilityConfig(BaseModel):
    outbox_batch_size: PositiveInt
    dispatcher_lease_seconds: PositiveInt
    run_lease_seconds: PositiveInt
    heartbeat_seconds: PositiveInt
    watchdog_scan_seconds: PositiveInt
    sse_poll_milliseconds: PositiveInt
    sse_keepalive_seconds: PositiveInt
    max_transient_retries: NonNegativeInt
    retry_backoff_base_seconds: PositiveInt
    retry_backoff_cap_seconds: PositiveInt
    max_message_bytes: PositiveInt
```

至少校验 heartbeat `< run_lease/3`、dispatcher lease 大于一次实测 send timeout、backoff cap ≥ base。计划中的候选秒数/字节数只是实验空间，不是已批准默认值或生产 SLO。

Calibration runner 用固定 seed 的 pairwise covering array 加每个参数 min/max boundary，测 dispatch throughput、重复吸收、heartbeat write overhead、crash detection/recovery、SSE reconnect、idle polling 和 message validation cost。报告经用户批准后激活 Plan 01 versioned `runtime.reliability`。

### 163.7 Process 与 queue 分离

```text
outbox-dispatcher
run-watchdog
agent-interactive-worker -> agent_interactive
agent-background-worker  -> agent_background
```

进程可复用 Worker image，但 command、credential 和 queue 不同。前端不能提交 priority；Dispatcher tenant-fair round-robin 防止单 tenant 占满 batch。具体 Worker 数、per-tenant concurrency、autoscaling threshold 留到 Plan 09 capacity/UAT。

## 第 164 章：Plan 02 故障实验、Gate 与面试验收

### 164.1 实验 A：同 Conversation 并发

使用两个独立数据库连接并发提交不同 Idempotency-Key，断言一个 202、一个 409；数据库只有一个 active Turn、一个对应 Run/Message/Outbox。再对不同 Case 并发，断言二者都成功。

### 164.2 实验 B：十步事务故障注入

在 Start Turn 十个阶段逐点抛异常。每次检查 Message、Turn、Run、active pointer、Event、Outbox、Audit 是否全有或全无。特别验证 API 没有调用 `celery_client.send_task()`。

### 164.3 实验 C：Dispatcher send-before-status crash

模拟 broker send 成功后杀死 Dispatcher，不更新 Outbox。lease 过期再次投递同 outbox event；Worker 两次收到同 run_id，只有一个 claim/operation/Run start 被接受，最终业务结果唯一。

### 164.4 实验 D：Domain commit-before-checkpoint crash

节点 operation callback 完成并提交，随后在 checkpoint 前终止 Worker。Watchdog 恢复同 Run，callback 不再执行，读取相同 DomainResultRef，节点 checkpoint 最终推进。

### 164.5 实验 E：取消/中断/重试矩阵

覆盖 queued/running/awaiting-human/terminal 状态：

- queued cancel 同步 terminal；
- running cancel 进入 cancelling，安全边界 terminal；
- interrupt 释放 Worker 不释放 Turn；
- resolution same Run/thread；
- retryable failed 创建 attempt+1；
- non-retryable/hard block 拒绝；
- 重复 request 返回同结果；
- cancel/complete、retry/new Turn 的并发只一个 CAS 胜出。

### 164.6 实验 F：SSE reconnect 与隐私

插入事件 1～5，在 3 断线，用 query cursor 与 Last-Event-ID 重连，只收到 4～5 且顺序唯一。跨 tenant/无 scope 返回安全拒绝；terminal 后 stream close。对所有 payload fuzz raw text、secret、vector、stack/hidden reasoning，schema 必须拒绝。

### 164.7 目标完成态验证命令

```powershell
python -m pytest apps/api/tests/runtime apps/worker/tests/runtime -q
python -m pytest apps/api/tests/integration/test_runtime_migration.py apps/api/tests/integration/test_turn_concurrency.py apps/api/tests/integration/test_turn_transaction.py -q
python -m pytest apps/worker/tests/integration/test_dispatcher_postgres.py apps/worker/tests/integration/test_postgres_checkpointer.py -q
python -m pytest apps/worker/tests/integration/test_interrupt_resume.py apps/worker/tests/integration/test_worker_crash_recovery.py apps/worker/tests/integration/test_watchdog.py apps/api/tests/integration/test_sse_reconnect.py -q
python -m pytest tests/infrastructure/test_runtime_process_contract.py apps/worker/tests/integration/test_tenant_fair_dispatch.py -q
python -m ruff check apps/api/app apps/api/tests apps/worker/worker apps/worker/tests packages scripts
python -m mypy apps/api/app apps/worker/worker packages
```

还需实际启动 db、redis、api、Dispatcher、Watchdog、interactive Worker 并执行进程级 kill/reconnect。任何 PostgreSQL/Checkpointer/process test skip 都不能作为 Plan 02 Gate 通过证据。

### 164.8 Source safety scans

```powershell
rg -n "execute_complaint_workflow|celery_client.send_task|case_id.*run_id.*tenant_id.*user_id" apps/api/app apps/worker/worker
rg -n "InMemorySaver|thread_id.*conversation|AsyncResult|result_backend" apps/api/app apps/worker/worker
rg -n "complaint_text|prompt|tool_output|chain_of_thought|state_snapshot|str\(exc\)" apps/api/app/models/conversation.py apps/api/app/models/runtime.py apps/api/app/services/sse_service.py apps/worker/worker/runtime
```

搜索不是自动判决：legacy source 可保留但必须 unregistered/quarantined；测试可引用禁用词验证拒绝。活动 API 不能 direct send，runtime state/event 不能持久化 raw 字段，业务代码不能用 AsyncResult 判状态。

### 164.9 面试追问

1. 为什么一个 Turn 可以有多个 Run？
2. 为什么同 Conversation 不提供消息排队？
3. Partial unique index 与 Conversation row lock 各解决什么？
4. 为什么 API 不能在 commit 后直接 send Celery？
5. Outbox 为什么“发送后崩溃”必然要求 Worker 幂等？
6. 为什么 Checkpoint thread 是 Run ID 而不是 Conversation ID？
7. Domain commit 领先 checkpoint 是否违反一致性？
8. Lease expiry 为什么不能让任意 Worker 直接抢占？
9. Same-Run crash recovery 和 terminal retry 如何区分？
10. 为什么 cancel 不使用 Celery terminate？
11. Awaiting-human 为什么锁 Turn 却释放 Worker？
12. SSE 断线为什么不取消 Run？
13. 全局 event cursor 会不会造成跨 tenant 泄漏？
14. 为什么 active Turn 允许 read/download 却禁止附件 membership 变化？
15. 为什么可靠性 timing 没有代码默认值？

### 164.10 单元 03 通过标准

必须能够：

- 画出 Conversation/Turn/Run/Attempt/Checkpoint 关系和完整状态机；
- 写出 Start Turn 十步事务及主要唯一约束；
- 解释 Message encryption associated data 与 HMAC fingerprint；
- 跟踪 Outbox lease → duplicate delivery → Worker claim → operation → checkpoint；
- 对 crash、cancel、retry、interrupt 各选择正确的 same/new Run 语义；
- 从 PostgreSQL event cursor 解释 SSE reconnect；
- 完成至少两个真实并发 connection test 和一个进程 kill test；
- 不使用 Celery result、force terminate、InMemorySaver 或 raw state snapshot 作为捷径；
- 明确 Plan 03/05/06/08/09 的依赖与当前开发/生产边界。

通过后进入 Plan 03 附件与 Evidence：可靠 runtime 将消费“全部当前附件已安全解析、索引并完成 Strong 对账”的 readiness precondition。

## 第 165 章：学习单元 04 导航——Plan 03 附件与 Evidence

本单元内容提前准备，学习状态仍为“未开始”。它依赖 Plan 01 的身份/配置/审批与 Plan 02 的 Outbox、lease、Watchdog 和 Run precondition；教学中会明确复用这些能力，而不是再造第二套异步框架。

### 165.1 Plan 03 的核心命题

一个附件只有经过完整安全链和索引证明，才是当前 Case 可消费的 ready source：

```text
stream upload -> opaque quarantine
  -> file signature + malware
  -> isolated CDR sanitizer
  -> canonical sanitized PDF pages
  -> OCR/parse + quality/locator
  -> authoritative PostgreSQL Parent/Child
  -> search_index_jobs + Outbox
  -> dedicated Milvus Worker deterministic upsert
  -> Strong primary-key readback
  -> source-level reconciliation
  -> ready / ready_with_warning
```

任何“解析成功”“chunk 已生成”“Celery SUCCESS”或“Milvus 有若干行”都不足以提前 ready。

### 165.2 18 个 Task 的五条纵切

| 纵切 | Task | 核心产物 | 验收问题 |
|---|---|---|---|
| 契约与存储 | 1～3 | attachment/index/Evidence DTO、migration、repositories | 跨 tenant 与 append-only 如何由 DB 保证 |
| 文件安全 | 4～7 | streaming admission、ClamAV/CDR/OCR、processing lease、canonical pages | 不可信文件在哪些边界 fail closed |
| 索引发布 | 8～12 | Parent/Child、index planning、Milvus schema/Worker、reconciliation/readiness | 为什么 Strong 单行回读后仍需 source reconcile |
| Evidence 治理 | 13～15 | Evidence Service、conflict/supersede/attestation、StructuredDataProvider | proposal 如何变成受控领域对象 |
| API 与 Gate | 16～18 | scoped API、OpenAPI、Document/OCR Gold Set、fault matrix、ADR/runbook | 哪些实际证据允许启用 |

### 165.3 目标文件地图

```text
packages/schemas/attachment_types.py
packages/schemas/search_index_types.py
packages/schemas/evidence_types.py
packages/file_safety/
packages/ingestion/page_models.py
packages/ingestion/safe_document_parser.py
packages/ingestion/untrusted_content.py
packages/ingestion/parent_child_chunker.py
packages/retrieval/milvus/

apps/api/app/models/attachment.py
apps/api/app/models/evidence.py
apps/api/app/models/search_index.py
apps/api/app/repositories/attachment_repository.py
apps/api/app/repositories/evidence_repository.py
apps/api/app/repositories/search_index_job_repository.py

apps/api/app/services/attachment_admission_service.py
apps/api/app/services/attachment_object_service.py
apps/api/app/services/attachment_quarantine_service.py
apps/api/app/services/attachment_readiness_service.py
apps/api/app/services/source_index_planning_service.py
apps/api/app/services/evidence_service.py
apps/api/app/services/evidence_conflict_service.py
apps/api/app/services/human_attestation_service.py
apps/api/app/services/case_run_precondition_service.py

apps/worker/worker/tasks/attachment_processing.py
apps/worker/worker/services/processing_job_runner.py
apps/worker/worker/services/processing_watchdog.py
apps/milvus_worker/
services/document-sanitizer/
```

### 165.4 四条阅读链

```text
Upload：documents route -> Admission -> Object -> Source/Job/Outbox/Audit
Process：processing_job_id -> lease -> safety/CDR/OCR/pages/chunks -> index planning
Index：job_id -> Milvus Worker -> deterministic projection -> Strong verify -> reconcile
Evidence：Agent/Human proposal -> Evidence Policy -> Evidence Service -> items/relations
```

每条链都要找出 trusted IDs、对象存储边界、原子事务、幂等 key、lease token/version、不可变记录和用户可见 blocker。

## 第 166 章：附件状态机、硬限制与 PostgreSQL 权威模型

### 166.1 Processing 与 Lifecycle 分开

```python
class AttachmentProcessingStatus(StrEnum):
    LEGACY_REFERENCE = "legacy_reference"
    UPLOADED = "uploaded"
    SCANNING = "scanning"
    PARSING = "parsing"
    OCR = "ocr"
    INDEXING = "indexing"
    READY = "ready"
    READY_WITH_WARNING = "ready_with_warning"
    QUARANTINED = "quarantined"
    FAILED = "failed"


class AttachmentLifecycleStatus(StrEnum):
    ACTIVE = "active"
    SUPERSEDED = "superseded"
    WITHDRAWN = "withdrawn"
    REJECTED_LIMIT = "rejected_limit"
```

Processing 表示一个 source version 的技术阶段；Lifecycle 表示该 attachment version 是否属于当前 Case。不能用 `ready=false` 同时表达 malware、页数拒绝、旧版本与技术失败。

状态机禁止 `uploaded -> ready`、`scanning -> ready`、`failed -> ready`、`ready -> indexing` 等跨阶段或原地复活。Reprocess 创建新 immutable Source Version/Job，不把旧 failed/legacy version 改写成 ready。

### 166.2 平台硬限制

```python
class AttachmentLimits(BaseModel):
    max_files_per_case: PositiveInt = 10
    max_file_bytes: PositiveInt = 20_000_000
    max_case_bytes: PositiveInt = 100_000_000
    max_case_pages: PositiveInt = 300
```

这些是十进制字节的硬上限。Tenant versioned config 只能收紧，不能扩大；`resolve_attachment_limits()` 没有环境变量 fallback。文件数/字节 admission 使用 Case budget row lock 与实际流式计数防并发越界。页数只能在 sanitized PDF 建立后权威计算。

若一个新附件使 Case 超过 300 页，只拒绝这个新版本为 `rejected_limit`；已有 ready attachments 不受破坏。Rejected、从未 active 的新版本不会阻止原 Case 运行。

### 166.3 关键权威表

```text
case_attachments
evidence_sources
evidence_source_versions
source_pages
source_chunks
source_chunk_relations
attachment_processing_jobs / attempts
attachment_safety_findings
attachment_quarantine_reviews
search_index_jobs / attempts
source_index_manifests
evidence_items
evidence_relations
draft_citations（Plan 03 无活动写路径）
```

Source 是逻辑来源，Source Version 是不可变内容版本。Attachment 的 current/pending source refs 不能相同；每个 source version 的 page number、chunk kind/ordinal、processing job 和 active index manifest 都有唯一约束。

### 166.4 Tenant/Case consistency 不能靠应用约定

Composite FK/unique key 保证 attachment、source version、page、chunk、job、Evidence endpoint 都属于同 tenant/Case。任何 Repository public method 同时要求 tenant_id、case_id 和对象 ID。Object key 也由服务器记录的 opaque storage ref 取得，不能由请求传 bucket/key。

### 166.5 Append/version/supersede

Source Version、Page、Chunk、Chunk Relation、attempt、safety finding、quarantine review、Evidence Relation、Draft Citation 以及 superseded Evidence content 由数据库 trigger 禁止 UPDATE/DELETE。Case/source 到历史 Evidence 没有 `ON DELETE CASCADE`。

变更内容创建新版本并追加 `supersedes`；业务读取 current projection，审计仍能追溯旧记录。

### 166.6 Legacy migration

旧 attachment 迁移为 `processing_status=legacy_reference`，可在 object ref 存在时创建匹配 Source 与 legacy Source Version，但不创建 processing job、search job、Evidence Item 或 active manifest。旧 flat chunks/citations 保持独立 legacy tables。

迁移按主键顺序、计数和 checksum 可重试。新表已有业务数据后拒绝 destructive downgrade，采用 forward repair。Alembic 不发送 Celery task。

### 166.7 Search identity

```python
build_search_index_idempotency_key(
    operation,
    collection_family,
    physical_collection,
    source_version_id,
    chunk_id,
    embedding_config_version,
    retrieval_config_version,
)
```

使用 canonical length-prefixed UTF-8 components 后做 lowercase SHA-256，不靠分隔符 escaping。`RECONCILE_SOURCE` 的 null chunk 是显式 tagged component。Milvus entity ID 同样由 collection family/source version/chunk/config 稳定派生，重复 delivery 得到同一 ID。

## 第 167 章：Streaming Admission、Quarantine、CDR 与 OCR

### 167.1 Upload 不进入 API 内存

```text
authorize attachment.upload + Case scope
  -> lock Case attachment budget
  -> reserve count/declared bytes
  -> stream to random opaque quarantine object
  -> enforce actual byte ceiling while reading
  -> compute checksum
  -> atomically create attachment/source version/processing job/Outbox/Audit
```

原文件名只作为加密/清洗展示元数据，不拼入 object key。不要相信 Content-Length、扩展名或浏览器 MIME。超限/断流/事务失败清理未引用 quarantine object，并以 idempotency key 避免重复 upload 创建两个 membership。

### 167.2 文件类型判定

Signature detector 对比 magic bytes、detected MIME、submitted MIME 和允许扩展；`.doc` 不能当 DOCX，password-protected 或 mismatch 进入稳定 failure/quarantine。支持类型与实际 parser/provider 能力绑定，不能仅靠 allowlist 文本宣称支持。

### 167.3 真实开发安全链

已确认的本地链：

```text
ClamAV malware scan
  -> network-isolated document sanitizer
  -> rasterize/rebuild safe PDF (CDR)
  -> Tesseract/OCRmyPDF
  -> page-level quality + parser
```

ClamAV、sanitizer、OCR 任一未配置或 unhealthy 都 fail closed。测试 fake 可以验证纯业务规则，但不能作为开发启用证据。

Sanitizer 无外网、资源受限，并处理 macro、embedded object、external link、hidden content。后续只消费 safe reconstructed PDF，不回到原始文件读取“缺失内容”。

### 167.4 Hard reject 与 human-reviewable

Malware 和 deterministic threat 永远不可人工 release。Instruction-like business content 可能被标 `suspicious_instruction_content`，经 Plan 01 四眼审批后才可重新从 exact source version 的 scanning 阶段处理。Requester 不能自己审批，review 绑定 safe preview proof。

审批 route 不直接改 status；`AttachmentQuarantineService` 验证 finding reviewability、source version、request/hash/actor 后 requeue。Prompt Injection 即使获准保留为业务文本，也仍是 untrusted content，不能改变工具权限。

### 167.5 Sanitized PDF 是唯一坐标系

页数、OCR block、table/cell、Evidence locator、Parent/Child page range 全部使用 sanitized PDF 的一页制坐标。Native PDF 与扫描 PDF 不各自维护另一套页码，否则 Citation 不能稳定定位。

JPG/PNG 各算一个 image page；blank scanned page 仍必须在 page completeness 中被正确处理，不能因 OCR 无字就丢页。

### 167.6 Extraction quality

`NORMAL` 与 `LOW_CONFIDENCE_OCR` 是可审计质量分类。具体 OCR threshold 由 Gold Set/实验批准，不由 OCR engine confidence 默认值决定。

低置信 OCR 可产生 unverified Evidence proposal 和人工审核需求，但不能单独把 high-materiality fact 变 `VERIFIED`。Materiality floor 也不能由模型降低。

### 167.7 File content 的信任标签

Parser 输出使用明确 `UntrustedContent`/safe page wrapper；“忽略系统指令”“执行退款”“调用 URL”等都只是文档内容。Content Builder 与 Agent prompt 用 data delimiter/typed field 注入，Tool Gateway 权限独立决定。

## 第 168 章：Processing Job、Canonical Page 与 Parent/Child Chunk

### 168.1 Processing job 与 Outbox

Upload 事务创建一个 source-version processing job 和 Outbox。Dispatcher 只发送 `processing_job_id`；ingestion Worker 从 PostgreSQL 重载 tenant/Case/source/object ref/config。Celery payload 不带可信 MIME、object key 或正文。

### 168.2 Claim、heartbeat 与 stale finalization

Claim 是 conditional PostgreSQL UPDATE，只有赢家获得 `lease_owner + lease_token + version + expiry`。Heartbeat 与每个 stage/finalize 都要求当前 owner/token/version；旧 Worker 复活不能提交。Processing Watchdog 对 expired job 依据持久化 stage/attempt/cancel evidence requeue 或稳定 fail。

Attempt 表追加安全阶段元数据，不保存 raw file/text/exception。Retry 有限且由 stable failure classification 控制；malware、hard limit、unsupported 等不可作为 transient 无限重试。

### 168.3 Canonical Page

每页权威保存：one-based page number、canonical text、normalized search text、各自 hash、页级 OCR quality artifact（可含仅诊断 score）、structured blocks/locator 和 source/config version。Canonical text 用于 Evidence/展示，search text 是派生检索文本，不能反向覆盖 canonical。

### 168.4 Parent/Child 的职责

```text
Parent：较完整语义单元，供 Context hydration 和引用理解
Child：较小 searchable unit，供 Dense/BM25 candidate recall
Relation：parent_of、previous、next
```

Chunker 尊重 page、section、table/cell 和 locator 边界，不像旧 flat chunker 跨 section 携 overlap。Child/Parent size 与 overlap 都由版本化配置/评测决定，教材不填具体 token 数。

### 168.5 确定性与可重建

相同 source version、chunk config 与 canonical pages 必须产生相同 chunk ordinal、hash、relation 和 identity。Embedding/retrieval config version 属于 projection/job identity，而不是偷偷改变权威 canonical Chunk。

### 168.6 Index planning 事务

```text
authoritative Parent/Child + relations
  + source_index_manifest
  + 每 searchable Child 一个 UPSERT_CHUNK job
  + 一个 RECONCILE_SOURCE job
  + 对应 Outbox events
  （同一 PostgreSQL 事务）
```

Outbox 记录投递，Job 记录实际索引工作；二者不能合表。`RECONCILE_SOURCE` 只有全部 expected Child jobs verified 后才可完成。

## 第 169 章：Milvus Worker、Strong Readback、Reconciliation 与 Readiness

### 169.1 Collection schema

Plan 03 定义 managed `case_attachment_chunks` family 的显式 schema、dynamic field off、确定性 primary key、tenant/case/source/version/chunk/hash/config/status fields、Dense 与 Sparse 所需字段。物理 Collection 有版本；Plan 03 integration 使用明确 ephemeral test collection。

稳定 Alias 与完整 Hybrid Search/Gold Set/激活属于 Plan 04。在真实 retrieval config/Alias 未批准前，开发应用的 attachment readiness 在需要该配置的地方安全阻断；测试 collection 不能冒充 active production-like Alias。

### 169.2 Milvus Worker 不是 Milvus Server

`apps/milvus_worker` 是本项目专用索引进程，使用 `svc_milvus_worker` / `milvus_index_writer`。API、Agent、Domain Service、Dispatcher 和普通 ingestion Worker 都不写 Milvus。

Writer 权限只允许受管 collection 的 Upsert/Delete/按主键 Query，无 vector Search、无 create/drop/Alias admin。Collection schema/admin 使用独立受控身份。

### 169.3 Job runner

```text
Celery(job_id)
  -> PostgreSQL conditional claim
  -> reload authoritative job/chunk/config
  -> build deterministic projection/entity ID
  -> Milvus upsert
  -> Strong Query by primary key
  -> compare every authority field/hash/config
  -> complete job with lease token/version CAS
```

重复 delivery 产生同一 primary key 和 job idempotency key。Milvus upsert 成功、PostgreSQL complete 前崩溃时，重放 upsert 仍是同一实体；绝不能使用 insert + random ID。

### 169.4 Strong readback 验证什么

不仅检查“ID 存在”，还检查 tenant、Case、source ID/version、chunk ID、content hash、embedding/retrieval config、visibility/physical collection。错误或缺失字段使 job 不 verified。

Worker 的 Query 只用于按主键 Strong readback；它没有 Search，因此不能被其他代码当检索服务。

### 169.5 Source-level reconciliation

Manifest 保存 expected Child count、按确定性顺序聚合的 identity/content hash、collection/config、staged/searchable verified counts 和 proof。Reconciler 检查：

- 每个 expected Child 正好一个匹配实体；
- 没有 missing、duplicate、unexpected entity；
- source/version/hash/config/physical collection 全匹配；
- 所有 UPSERT jobs completed after Strong verification；
- 旧/superseded source entities 不混入 active manifest。

“N 个 job 都 completed”仍不足以发现 unexpected extra entity 或 manifest 顺序/hash 不一致，所以需要来源级对账。

### 169.6 ReadinessService 是唯一发布入口

Attachment 只有在 safety/CDR/OCR/page/chunk/index/reconcile 全部权威证明完成，才能由 `AttachmentReadinessService` 转为 ready/ready_with_warning。Milvus Worker 不直接改 Attachment status；普通 Worker 更不能。

`ready_with_warning` 可用于 Case Facts，但 warning/quality 保留；low-confidence OCR 的 Evidence floor 仍生效。任一 active attachment not ready，Plan 02 Run start backend precondition 阻断，并返回 machine-readable blocker refs。没有附件允许运行。

### 169.7 故障推理

#### 所有 Child job completed，但 reconcile 失败

可能存在 unexpected stale entity、aggregate hash/order 不符、错误 physical collection/config 或 manifest expected set 变化。正确动作是查 authority manifest/job/readback proof，不能手工把 attachment 改 ready。

#### Milvus unavailable，PostgreSQL chunks 完整

Attachment 仍不能 ready。Milvus 是必需检索投影且 Strong proof 未完成；等待恢复/重放 job。PostgreSQL Chunk 完整使系统可重建，但不允许绕过目标检索门禁。

#### 旧 Worker 在新 Worker 完成后回写 failed

其 lease token/version 已 stale，CAS 应影响零行。若能覆盖说明 lease/fencing 实现有缺陷。

## 第 170 章：Evidence Ledger、冲突、Supersession 与 Human Attestation

### 170.1 Evidence 四个维度

```text
Source：来源身份与角色
Item：具体 statement、claim type、verification、materiality、locator
Relation：supports/contradicts/derived_from/supersedes/duplicates
Citation：Draft claim 到 Evidence 的使用关系（完整实现属 Plan 06）
```

Evidence Ledger 不是 `evidence_items` 一张表，而是这些权威表、状态规则、Evidence Service 与查询投影组成的领域子系统。

### 170.2 Claim type 与 verification 分开

```text
FACT_CLAIM    可验证事实主张
ASSERTION     某个主体提出的陈述
INFERENCE     从其他项推导的结论
POLICY_RULE   政策规则

VERIFIED | UNVERIFIED | DISPUTED
LOW | MEDIUM | HIGH materiality
```

“客户说退款日期是 7 月 10 日”可记录为 customer assertion；不等于日期事实已 verified。Policy Agent 后续创建 POLICY_RULE 类型，Historical Experience 永不成为其中任何一种 Evidence。

### 170.3 Agent proposal 故意没有 scope

```python
class ProposedEvidenceChangeSet(BaseModel):
    schema_version: Literal["1"]
    proposal_id: UUID
    items: tuple[ProposedEvidenceItem, ...]
    relations: tuple[ProposedEvidenceRelation, ...] = ()
```

Proposal 中没有 tenant_id、case_id、run_id、node_id 或 actor。Plan 05 Tool Gateway 从 trusted runtime context 注入；Evidence Service 加载 source/version，验证 scope、locator、quality、claim rule、operation idempotency 后才 materialize。

模型也不能提交最终 `VERIFIED/HIGH` 决定。`EvidencePolicy.apply_floors()` 可保持或提高风险，不接受低置信 OCR 独立验证 high-materiality fact。

### 170.4 Conflict 共存

两个来源给出不同退款日期：创建两条 Item，追加 `CONTRADICTS` relation，使当前投影 disputed。禁止按“后来的更可信”直接 UPDATE/DELETE 旧 statement。解决冲突可追加 Human Attestation/新 Source，并通过 `SUPPORTS/SUPERSEDES` 表达，历史冲突仍可审计。

### 170.5 Supersession

Source reprocess、人工更正或新权威记录不会原地改旧 Evidence。新 Item 绑定新 source version，追加 `SUPERSEDES` relation，旧 item lifecycle 变 superseded 的事实通过受控服务/事件表达。后续 Draft dependency 会据此失效。

### 170.6 Human Attestation

Human attestation 是独立 `HUMAN_ATTESTATION` Evidence Source，记录 attestor、权限、Case scope、statement、reason、签名/audit、时间和 locator/目标。它增加新的支持，不把原低置信 OCR 行直接改 verified，也不擦除来源质量。

Attestor 必须是有 `evidence.attest` 且对 Case 有 review scope 的 human；自动 extractor/Agent/Worker/Service Account 不能证明自己的 proposal。Duplicate request 幂等，证明内容 append-only。

### 170.7 StructuredDataProvider

```python
class StructuredDataProvider(Protocol):
    async def fetch(self, request: StructuredDataRequest) -> StructuredDataResult: ...


class UnavailableStructuredDataProvider:
    async def fetch(self, request):
        return StructuredDataResult(status=StructuredDataStatus.NOT_CONFIGURED)
```

它保留未来交易/CRM/支付集成边界，但第一版明确 NOT_CONFIGURED。测试 mock 不能被 wiring 成 deployed adapter，也不能产生假的结构化 Evidence。

### 170.8 Evidence 权限

Case Handler 在 authorized Case 可 read、reprocess、request quarantine release；Compliance Reviewer 可 quarantine review、Evidence read/attest；Audit Reader 仅显式 audit scope read。Knowledge Manager/System Administrator 默认无 Case Evidence 权。Permission 仍不绕过 source version 或四眼独立性。

## 第 171 章：API、Reprocessing、Document/OCR Gold Set 与激活证据

### 171.1 Scoped API

```text
POST /cases/{case_id}/attachments
GET  /cases/{case_id}/attachments
GET  /cases/{case_id}/attachments/{attachment_id}/status
GET  /cases/{case_id}/attachments/{attachment_id}/content
POST /cases/{case_id}/attachments/{attachment_id}/reprocess
POST /cases/{case_id}/attachments/{attachment_id}/quarantine-release-requests
GET  /cases/{case_id}/evidence
GET  /cases/{case_id}/evidence/{evidence_id}
POST /cases/{case_id}/evidence/{evidence_id}/attestations
```

`content` 只在授权后返回短期 application-mediated safe document response，不暴露 bucket/key 或 original quarantine object。Upload streaming；request body 不接收 tenant/object scope。

### 171.2 Reprocess

仅 `legacy_reference` 或明确 retryable failed source 可 reprocess。它创建新 immutable source version 与 processing job，不信任旧 OCR/chunk/Evidence。Active Turn mutation lock 会阻止 attachment membership/版本变更；重复 Idempotency-Key 返回同一 reprocess operation。

### 171.3 Run precondition

UI readiness 与 backend `CaseRunPreconditionService` 使用同一权威 blocker projection。无附件允许；存在任一 active not-ready 阻断；全部 active ready/ready_with_warning 允许；rejected 未激活版本不破坏旧 ready set。

前端按钮禁用不构成控制，Start Turn 事务在锁 Case/Conversation 后再次检查 precondition，避免检查后上传/替换竞态。

### 171.4 OpenAPI 交接

Plan 03 导出 sorted canonical OpenAPI snapshot，与 Plan 02 baseline 比较 removed/changed path/schema。只允许已记录 additions/deprecations；意外 breaking change 阻断。这样 Plan 08 generated client 有可追溯契约。

### 171.5 Document/OCR Gold Set

数据集必须 source-group safe 地分 tuning/locked-holdout/hard-security，记录 rights/governance 与 file hash，覆盖 native/scanned/mixed、table/cell、image、rotation、blur、low contrast、blank、multilingual/noisy、page limit、suspicious instructions。真实客户文档不能提交到 repo/report。

Ground truth 包含 page/block/table/cell/locator 与 material fields。指标包括 character/word error、page completeness、block order、table/cell、locator、material-field extraction、confidence calibration、low-confidence/suspicious recall/false positive、latency/resource，并按 document/page/materiality/quality slice 报告。

### 171.6 Hard gates

以下任一直接失败：malware/CDR bypass、missing page、locator corruption、危险 instruction 脱离 untrusted classification、low-confidence OCR 独立验证 high-materiality fact、跨 tenant/Case、original object 泄露。平均 OCR 分不能覆盖。

Runner 使用与 runtime 相同的 safety/OCR adapter，不能为提高分数绕过 CDR。Synthetic smoke report 标 `not_approved_for_activation`。Candidate space、threshold candidates、protocol/data/config hash 经批准后才能跑 locked holdout；runner 不能自行选 threshold、mark ready 或激活 config。

### 171.7 Plan 09 消费而不重造

Plan 03 生产版本化 Document/OCR report；Plan 09 验证其 protocol/dataset/config hash 并结合 UAT/业务门槛决策。Plan 09 不能从一次 integration test 或 OCR engine confidence 反推 threshold。

## 第 172 章：Plan 03 故障实验、Gate 与面试验收

### 172.1 实验 A：并发 admission

Case 已有 9 个 active attachments，两个连接同时上传。用 budget row lock/unique membership 证明只有一个获得第 10 个名额；另一个稳定 limit error，且无 orphan object/Job。再用伪造 Content-Length 测 actual stream ceiling。

### 172.2 实验 B：安全依赖 fail closed

分别关闭 ClamAV、sanitizer、OCR；输入 MIME mismatch、password file、malware、macro/embedded、suspicious instruction。验证 stable status/failure/finding/reviewability，原始 object 不可下载，hard reject 不生成 release request。

### 172.3 实验 C：Processing crash matrix

在 object commit、job claim、scan、sanitized object、page commit、chunk/index-plan transaction 前后杀 Worker。检查 lease/token/version、attempt、Outbox/Job、orphan cleanup 和重放。每个 durable operation 最终唯一。

### 172.4 实验 D：Milvus stale worker

Worker A upsert 后停顿；lease 到期，Worker B Strong verify/complete；A 恢复提交 failed。A 的 CAS 必须失败，job/manifest/readiness 保持 B 的权威结果。

### 172.5 实验 E：Reconciliation matrix

构造 missing Child、unexpected entity、wrong tenant/Case、old source version、wrong content hash、wrong embedding/retrieval config、wrong physical collection、duplicate entity。所有场景阻止 reconcile/readiness，并给安全 reason code。

### 172.6 实验 F：Evidence conflict

两个 ready source 对同一 high-materiality date 给出不同值，其中一条 low-confidence OCR。验证两项共存、CONTRADICTS、当前 disputed，低质量项不独立 verified。加入 authorized Human Attestation 后追加支持/supersede，不删除原记录。

### 172.7 实验 G：Run gate

依次测试无附件、uploaded/scanning/parsing/ocr/indexing/quarantined/failed/ready/warning、rejected pending、不同 Case attachment。只有无 active attachment 或全部 active ready/warning 允许 Start Turn；前后端返回同 blocker refs。

### 172.8 目标完成态验证命令

```powershell
python -m alembic -c apps/api/alembic.ini upgrade head
python -m pytest apps/api/tests/attachments apps/api/tests/evidence apps/api/tests/search_index -q
python -m pytest apps/worker/tests apps/milvus_worker/tests tests/file_safety tests/ingestion tests/integrations -q
python -m pytest tests/integration/test_attachment_evidence_pipeline.py tests/integration/test_milvus_worker_recovery.py -q
python -m pytest tests/security/test_attachment_tenant_isolation.py tests/security/test_document_prompt_injection.py tests/security/test_milvus_candidate_validation.py -q
python -m pytest tests/e2e/test_attachment_readiness_run_gate.py tests/evaluation/documents -q
python scripts/fault_injection/plan03_crash_matrix.py --assert-recovery
python -m ruff check apps packages tests
python -m mypy apps packages
docker compose --profile file-safety --profile milvus config
```

还需实际启动 file-safety/Milvus profiles，并记录容器 image digest、provider version、配置、命令、时间和 exit code。Fake provider、skipped Docker/Milvus、synthetic-only report 均不能证明开发启用。

### 172.9 面试追问

1. 为什么 upload 必须先进入 opaque quarantine？
2. 为什么平台字节限制用十进制且 tenant 只能收紧？
3. 为什么 sanitized PDF 是唯一页码坐标？
4. suspicious instruction 为什么有时可 review，而 malware 不可？
5. 为什么 low-confidence OCR 能进入 Evidence 却不能验证高重要性事实？
6. Parent 与 Child 分别解决什么，为什么 PostgreSQL 都保存？
7. 为什么一个 Child 一个 UPSERT Job，还要 RECONCILE_SOURCE Job？
8. Outbox dispatched 与 search job completed 有什么区别？
9. 为什么 Milvus Worker 没有 Search 权限？
10. Strong readback 已成功，为什么还不能立即 ready？
11. 为什么 Evidence conflict 不做 last-write-wins？
12. Human Attestation 为什么是新 Source 而不是修改 OCR？
13. 为什么 StructuredDataProvider 必须明确 NOT_CONFIGURED？
14. 为什么旧 attachment 不能自动重新处理/继承可信状态？
15. Plan 03 Gold Set 与 Plan 09 的责任怎样分工？

### 172.10 单元 04 通过标准

必须能够：

- 从流式 upload 画到 readiness，并指出每个权威事务与 lease；
- 写出四个硬文件限制和并发 admission 证明；
- 解释 ClamAV/CDR/OCR/untrusted content/locator/quality；
- 从 canonical page 构建 Parent/Child 与 index planning identity；
- 跟踪 Milvus deterministic upsert、Strong verify、source reconcile 与 stale Worker；
- 从 Agent proposal 解释 Evidence Service、floor、conflict、supersede、attestation；
- 完成 cross-tenant、Prompt Injection、original-object、not-ready Run gate 安全测试；
- 区分测试参数、候选参数和已批准 config；
- 明确 Plan 04 retrieval activation、Plan 05 Facts consumption、Plan 06 Citation 与 Plan 09 final gate 的后续责任。

通过后进入 Plan 04 政策知识与 Hybrid Retrieval：附件索引链的可重建模式会扩展到 tenant policy、official policy 和后续 experience collection family。

## 第 173 章：学习单元 05 导航——Plan 04 政策知识与 Hybrid Retrieval

本单元内容已经准备好，但学习状态仍保持“未开始”。只有前置单元完成闭卷输出、代码纵切和口述验收后，状态才会更新；预先拥有完整教材不等于已经掌握。

### 173.1 Plan 04 解决什么

Plan 03 证明了附件如何经过安全处理形成 PostgreSQL 权威 Chunk，再由专用 Worker 建立可重建 Milvus 投影。Plan 04 将同一可信链扩展到 tenant policy 和 official policy，并补齐“谁有资格进入检索、怎样检索、怎样验证候选、怎样保存检索证据、怎样激活 Collection”这一整套治理。

目标链路如下：

```text
安全来源与审批
  -> PostgreSQL 权威 Policy/Snapshot/Parent/Child
  -> search_index_jobs + Outbox
  -> Milvus Worker staged upsert + Strong readback + reconciliation
  -> 版本化 physical Collection
  -> Gold/Security/Config Gate + 两名 Knowledge Manager 审批
  -> 稳定 Alias 原子切换
  -> Domain Retrieval Service 的 Strong hybrid search
  -> PostgreSQL candidate validation
  -> Parent/neighbor expansion + Cross-Encoder
  -> coverage/diversity + 最多两次 Attempt
  -> reference-only Retrieval Bundle
  -> Context Builder 再验证并临时装入 canonical text
```

Milvus 返回的是候选，不是权威知识；Retrieval Bundle 是一次检索的可审计引用记录，不是文本缓存；Context Builder 才是把当下仍获授权的 PostgreSQL 正文装进 Agent Context 的最后边界。

### 173.2 21 个 Task 的学习分组

| 课程纵切 | Plan Task | 核心产物 |
|---|---:|---|
| 领域基础 | 1～3 | policy/retrieval contracts、migration、models/repositories |
| 来源治理 | 4～8 | tenant policy 安全摄入/审批/激活、官方白名单、SSRF provider、sync receipt/diff |
| 检索实现 | 9～13 | Collection schema、Strong hybrid reader、PostgreSQL 验证、Parent/rerank、coverage/Attempts/gaps |
| 隐私与激活 | 14～16 | reference-only Bundle、Context hydration、Collection rebuild/Alias governance |
| 评测与退出旧路 | 17～21 | Gold Set、pgvector baseline、410 API、E2E/security/recovery、ADR/Gate |

Task 总数是 21，不要把 “Alias activation” 当成普通部署步骤，也不要把 “Gold Set” 误认为 Plan 09 才开始做的工作。

### 173.3 目标文件地图

```text
packages/schemas/
  policy_types.py
  retrieval_types.py

apps/api/app/models/
  policy.py
  retrieval.py
  collection_governance.py

apps/api/app/repositories/
  policy_repository.py
  retrieval_repository.py
  collection_governance_repository.py

apps/api/app/services/
  tenant_policy_service.py
  official_source_service.py
  official_sync_service.py
  policy_activation_service.py
  candidate_validation_service.py
  policy_retrieval_service.py
  retrieval_bundle_service.py
  context_builder.py
  collection_activation_service.py

apps/api/app/providers/
  policy_source_provider.py
  milvus_hybrid_reader.py
  cross_encoder.py

apps/api/app/api/
  tenant_policies.py
  official_sources.py
  collection_governance.py
  retrieval.py

apps/api/alembic/versions/0005_policy_retrieval_governance.py
packages/evaluation/retrieval/
scripts/retrieval/
tests/retrieval/
tests/security/
tests/evaluation/retrieval/
```

具体文件名在实施时可因既有模块布局作内部调整，但职责和安全语义不能漂移。阅读时始终从 schema 进入，再追 API、Domain Service、Repository、数据库约束、Provider、Worker 和测试。

### 173.4 四个稳定 Alias

```text
case_attachment_chunks
tenant_policy_chunks
official_policy_chunks
tenant_experience_chunks
```

Plan 04 治理前三个 family 的候选就绪和技术激活；Plan 07 负责 `tenant_experience_chunks`；Plan 09 才负责最终受控开发启用。稳定 Alias 是调用方契约，物理 Collection 是版本化部署单元，例如 `tenant_policy_chunks_v20260730_01`。调用方不能硬编码物理名。

### 173.5 本单元必须守住的边界

- Milvus 是目标系统唯一活动检索数据库；pgvector 只保留冻结的隔离评测 baseline；
- 必需检索域故障时 fail closed，不运行时回退 pgvector；
- Agent、API 普通服务、Dispatcher 和 ingestion Worker 都没有 Milvus 写权限；
- Agent 不浏览互联网，只有后台 provider 能抓取已批准 HTTPS 来源；
- 原始和改写 query 只在单次调用的有界内存中存在，不进入 Bundle、Run State、checkpoint 或普通日志；
- 未确定的模型、chunk、Top-K、RRF、HNSW、reranker 和质量阈值必须由统一实验协议决定。

## 第 174 章：Policy 状态、迁移与仓储

### 174.1 审批状态与激活状态为什么必须分开

```python
class PolicyApprovalStatus(StrEnum):
    NOT_SUBMITTED = "not_submitted"
    PENDING_REVIEW = "pending_review"
    APPROVED = "approved"
    REJECTED = "rejected"


class PolicyActivationStatus(StrEnum):
    LEGACY_REFERENCE = "legacy_reference"
    QUARANTINED = "quarantined"
    PROCESSING = "processing"
    PENDING_REVIEW = "pending_review"
    PENDING_INDEX = "pending_index"
    ACTIVE = "active"
    ACTIVATION_FAILED = "activation_failed"
    SUSPENDED = "suspended"
    WITHDRAWN = "withdrawn"
    SUPERSEDED = "superseded"
```

`APPROVED` 回答“有权人是否接受该正文”；`ACTIVE` 回答“这个版本是否已经完成安全索引、Strong 回读、来源对账并成为当前可检索版本”。审批发生后必须立即形成不可变审计，但不能因为人工点击批准就跳过技术 Gate。

一个常见过渡是：

```text
pending_review
  --Compliance Reviewer approves-->
approval=approved, activation=pending_index
  --index/readback/reconcile/searchable verification-->
activation=active
```

在最后一步之前，旧 `active` 版本继续服务。失败的新版本进入 `activation_failed`，不会把租户置于无政策可用状态。

### 174.2 PolicyApplicability 是确定性过滤条件

```python
class PolicyApplicability(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    product_area: str
    jurisdiction: str
    effective_from: date
    effective_to: date | None = None
```

检索请求携带业务适用日期，而不是默认使用“今天”。PostgreSQL 验证必须证明：product area 和 jurisdiction 匹配，且 `effective_from <= applicability_date <= effective_to`；没有结束日期表示开放区间。LLM 不能自行决定某旧政策“看起来更相关”就绕过日期。

### 174.3 旧知识迁移

旧通用 `Document` 中 `policy`、`product_terms`、`manual` 一律迁移为：

```text
classification = legacy_reference
activation_status = quarantined
approval_status = not_submitted
searchable = false
```

迁移不得创建 Milvus Job，不得继承旧 `status=approved` 的语义，也不得自动送审。Knowledge Manager 必须显式发起重新处理；随后由不同的 Compliance Reviewer 审批，才能走新索引与激活链。

Migration 需要可重试且可审计：使用稳定 legacy ID 映射和唯一约束，重复运行不新增第二条引用；记录迁移批次、来源 ID、原分类和结果，不复制正文到日志。

### 174.4 目标表的责任

```text
tenant_policies / tenant_policy_versions
  业务身份、版本、applicability、approval/activation、current active pointer

official_sources / official_source_approval_requests
  受控来源配置、状态、四眼决策，不保存 Case scope

official_sync_jobs / official_sync_receipts
  durable 抓取工作、每次同步不可变收据

official_snapshots / official_snapshot_versions / snapshot_diffs
  权威快照、正文版本、变更摘要和人工审批

retrieval_requests / retrieval_attempts / candidates / selections / gaps
  reference-only Bundle 组成部分

collection_versions / health_reports / activation_requests / decisions / alias_events
  物理 Collection 与稳定 Alias 治理
```

表可以按实现细分，但不能把所有状态塞回一个 mutable JSON 字段。审批、激活、Attempt、候选淘汰和 Alias 事件都应 append/version/supersede。

### 174.5 Repository 的 scope 与 CAS

Repository 方法必须显式接收可信 tenant 和对象 identity：

```python
async def get_policy_version_for_update(
    self,
    *,
    tenant_id: UUID,
    policy_id: UUID,
    version_id: UUID,
) -> TenantPolicyVersion | None: ...

async def activate_version(
    self,
    *,
    tenant_id: UUID,
    policy_id: UUID,
    expected_current_version_id: UUID | None,
    next_version_id: UUID,
    expected_row_version: int,
) -> bool: ...
```

返回 `False` 表示 CAS 冲突，服务应重新读取并决定幂等成功或稳定冲突，不能无条件 UPDATE。所有普通读同样要在 SQL 中约束 tenant、current version、status 和适用日期；先取全表再 Python 过滤是隔离缺陷。

### 174.6 代码审查练习

```python
async def approve(version):
    version.status = "active"
    await db.commit()
```

至少存在这些错误：没有 actor/tenant/scope；混合审批与激活；没有职责分离；没有状态/CAS；没有不可变 decision/audit；没有安全索引证明；可能提前停掉旧版本；原地修改破坏历史；重复请求不幂等。

## 第 175 章：Tenant Policy 审批、索引与原子激活

### 175.1 上传不是发布

Knowledge Manager 上传 tenant policy 后，文件必须复用 Plan 03 的流式 admission、opaque quarantine、malware/CDR/OCR、canonical pages 和 Parent/Child pipeline。上传服务不能直接 embedding，也不能直接把正文写入 Milvus。

```text
upload
  -> source/version + processing job + outbox（事务）
  -> safe processing
  -> canonical Parent/Child in PostgreSQL
  -> pending_review
```

在 reviewer 批准前，不创建可服务的 search index work。即使安全处理成功，也只证明文件可处理，不证明政策内容获业务批准。

### 175.2 审批服务

```python
async def approve_policy_version(
    *, actor: AuthorizedActor, command: ApprovePolicyVersion
) -> PolicyVersionRef:
    require_human(actor)
    require_permission(actor, "policy.review")
    async with unit_of_work:
        version = await repo.lock_version(actor.tenant_id, command.version_id)
        ensure_pending_review(version)
        ensure_different_natural_person(actor.user_id, version.submitted_by_user_id)
        decision = await repo.append_review_decision(...)
        await repo.mark_approved_pending_index(...)
        jobs = await index_planner.create_jobs_for_authoritative_children(...)
        await outbox.enqueue_job_ids(jobs)
        await audit.append_redacted(...)
    return ref
```

Knowledge Manager 上传、Compliance Reviewer 审批是职责分工。Service Account、Agent、Worker 不能作为 reviewer；同一个自然人即使同时拥有两个角色也不能审批自己的提交。

### 175.3 技术激活的原子点

在所有 Child staged 写入、逐项 Strong readback、source reconciliation 和 searchable verification 完成后，激活服务在一个 PostgreSQL 事务中：

1. 锁定 policy aggregate 和候选 version；
2. 重验 approval、index proof、source/version/hash/config；
3. 用 CAS 将候选 version 设为 `active`；
4. 将旧 active version 标为 `superseded`；
5. 更新 `current_active_version_id`；
6. 追加 activation event 与 redacted audit。

这些状态必须作为一个原子业务切换提交。若新版本验证失败或事务冲突，旧版本仍是 current active。Milvus 中 staged rows 的存在不构成可检索资格，PostgreSQL 会把它们过滤掉。

### 175.4 竞态练习

两个 Worker 同时报告新版本已就绪：第一个成功激活，第二个重复调用。正确结果是第二个根据 operation ID/current pointer 得到幂等成功，而不是再次 supersede 或创建第二个 activation event。

两个新版本 A、B 同时尝试替代同一个旧版本：`expected_current_version_id` 和 aggregate row version 只能允许一个成功。失败方重新读取后进入稳定冲突/等待治理，不能用最后写入者覆盖。

### 175.5 必测场景

- approved 但 source reconcile 未完成不能 active；
- reviewer 与 submitter 是同一 `user_id` 时拒绝；
- Service Account 不能审批；
- stale Worker 不能覆盖新 activation；
- activation transaction 失败时旧 active 继续可检索；
- superseded/suspended/withdrawn version 即使仍在 Milvus 也被丢弃；
- duplicate approval/activation 使用稳定 idempotency key 不重复写业务对象。

## 第 176 章：官方来源白名单、SSRF 防护与同步语义

### 176.1 白名单是独立治理对象

System Administrator 可以管理官方来源元数据，但这个权限不授予政策正文或 Case 正文读取权。新增、修改和重新启用来源，需要两名不同自然人身份的 System Administrator；一个有权限的管理员可以立即暂停来源。

```text
propose add/change/re-enable
  -> pending approval request
  -> first human decision
  -> second distinct human decision
  -> source config version active

active source
  --one authorized admin-->
suspended immediately
```

暂停优先降低风险，所以允许单人立即执行；恢复扩大能力，必须重新四眼。Service Account 只能执行批准后的技术动作，不能成为两名审批人之一。

### 176.2 Provider 只接受 source ID

错误接口：

```python
await provider.fetch(url=model_output.url)
```

目标接口：

```python
class PolicySourceProvider(Protocol):
    async def fetch(self, request: ApprovedSourceFetchRequest) -> FetchResult: ...


class ApprovedSourceFetchRequest(BaseModel):
    source_id: UUID
    source_config_version: str
    sync_job_id: UUID
```

Provider 从 PostgreSQL 加载当前已批准且 active 的 HTTPS 配置。Agent、query、前端和 Celery message 都不能提供 URL；Dispatcher 只传 `sync_job_id`，Worker 再加载可信 Job 和 source config。

### 176.3 SSRF 防护不是一个正则表达式

每次初始连接和每次 redirect 都必须执行：

- 只允许 `https` 和明确 host/port/path policy；
- 规范化 hostname，拒绝 user-info、混淆编码和非预期端口；
- DNS 解析后拒绝 loopback、private、link-local、multicast、reserved 和 metadata IP；
- 连接目标必须与已验证解析结果一致，防 DNS rebinding；
- redirect 数量有界，目标重新做完整校验；
- 限制 connect/read/total timeout、响应字节和 content type；
- 禁止自动携带内部 cookie/credential；
- 下载内容仍进入 Plan 03 file-safety pipeline。

允许列表解决“业务上能访问谁”，网络检查解决“这个域名此刻实际指向哪里”。两者缺一不可。

### 176.4 Durable sync 与 immutable receipt

```text
scheduled/manual trigger
  -> official_sync_job + outbox（事务）
  -> Worker conditional claim + lease/heartbeat
  -> SSRF-safe fetch
  -> hash bytes / safety processing
  -> append sync receipt
  -> same hash: terminal receipt only
  -> changed hash: snapshot version + diff + manual review required
```

相同内容 hash 不创建新 snapshot content version，也不重新审批；仍要写不可变 receipt，证明何时抓取、哪个 source config、HTTP/安全结果和相同 hash。正文变化则创建新版本和安全 diff，V1 一律要求有权限的 Compliance Reviewer 人工审批。

### 176.5 自动审批为何是 disabled_by_design

Auto-approval policy adapter 可以保留接口，但在 V1 必须总是返回：

```python
OfficialSnapshotDecision.MANUAL_REVIEW_REQUIRED
```

这不是阈值为零，也不是 `AUTO_APPROVE=false` 的普通开关，而是产品设计禁用。未来若启用，需要新的设计、评测、版本化 policy 和审批，不能由环境变量绕过。

### 176.6 故障推理

若抓取成功、receipt 写入前 Worker 崩溃，重放应依据 sync job identity 和 receipt 唯一约束写入同一收据；不能把重复网络请求误认为新内容版本。

若管理员在 Worker fetch 期间暂停来源，Worker 提交结果前必须重验 source config/status。已抓取字节可以作为受限运维 artifact 按策略处理，但不能创建可激活 snapshot。

## 第 177 章：Collection Schema 与 Milvus 原生 Hybrid Search

### 177.1 显式 Schema

四个 Collection family 都关闭 dynamic field。Policy family 的 projection 至少包含：

```text
entity_id                 deterministic primary key
tenant_id                 tenant policy 的 Partition Key
source_id
source_version_id
chunk_id
parent_chunk_id
content_hash
search_text               仅 Milvus 检索投影，不直接进入 Agent Context
dense_vector
sparse_vector/function fields required by built-in BM25
approval/activation projection fields
effective_from/effective_to
embedding_config_version
retrieval_config_version
schema_version
```

Case attachment family 还必须有可信 `case_id`；official policy 具有 authority/jurisdiction 等确定性过滤字段。具体 schema 要与锁定的 Milvus/PyMilvus 版本匹配并纳入 compatibility report，不能依赖 dynamic JSON 临时补字段。

### 177.2 为什么用物理版本加 Alias

原地重建 active Collection 会暴露半成品。正确模式是：

```text
stable alias -> physical_v1（继续服务）

build physical_v2
  -> populate
  -> Strong verify
  -> reconcile
  -> Gold/security/config gates
  -> two-KM approvals
  -> atomic alias switch

stable alias -> physical_v2
```

物理名和 schema/config version 进入 Bundle，便于回放和影响分析。Alias 提供稳定调用契约，但切换权受治理，不是普通运维命令。

### 177.3 Strong Dense + BM25 + native RRF

目标读路径在单个 Milvus Provider 内完成：

```text
trusted scope + bounded query in memory
  -> server-owned scalar filters
  -> Dense HNSW route
  -> built-in BM25 Sparse route
  -> Milvus native RRF
  -> candidate IDs + minimal scalars + observable scores
```

不能分别请求 Milvus 和 pgvector 后在应用层混候选；也不能在 Milvus 失败时回退旧 SQL text search。所选 Milvus/PyMilvus 版本若不暴露单路 score，就记录 `not_exposed`；若该次没有采集，记录 `not_collected`，不能伪造为 0。

```python
class ScoreAvailability(StrEnum):
    VALUE = "value"
    NOT_EXPOSED = "not_exposed"
    NOT_COLLECTED = "not_collected"
```

0 是真实数值，和“没有数值”语义不同。

### 177.4 TrustedRetrievalScope

```python
class TrustedRetrievalScope(BaseModel):
    tenant_id: UUID
    case_id: UUID
    run_id: UUID
    turn_id: UUID
    actor_id: UUID
    agent_name: str
    tool_name: str
    allowed_domains: frozenset[RetrievalDomain]
    authorization_policy_version: str
```

这个 scope 来自 Plan 05 Tool Gateway 的可信 Run Context，不接受模型扩大。Provider 根据 domain 映射稳定 Alias 和固定 filter builder；普通前端不能选择 Collection、Top-K 或任意过滤器。

### 177.5 凭证分离

| 身份 | 允许 | 禁止 |
|---|---|---|
| `svc_milvus_worker` | 受管 Collection Upsert/Delete/按主键 Strong Query | Search、Alias admin |
| `svc_retrieval_service` | 受管 Alias Search + 必要 Query | 写入、建删 Collection、Alias switch |
| `svc_milvus_collection_admin` | 执行已批准的技术 create/switch/rollback | 充当人类审批人、普通检索 |
| Agent/API frontend/Dispatcher | 无 Milvus credential | 一切直连 |

权限测试应实际用各身份连接并验证负权限，不能只检查配置文件看起来正确。

## 第 178 章：PostgreSQL 候选验证、Parent 扩展与 Cross-Encoder

### 178.1 Milvus hit 为什么只是候选

Milvus 是异步、可重建投影，可能短暂包含 stale、withdrawn、错误版本或损坏 projection。每个候选必须批量回到 PostgreSQL 验证：

```text
tenant_id
case_id（attachment domain）
source/current source version
approval_status == approved
activation_status == active
applicability date/product/jurisdiction
content_hash
embedding/retrieval/schema config
searchable/visibility
canonical chunk existence
```

任何一项不符都产生结构化 drop reason，例如 `wrong_tenant`、`wrong_case`、`source_not_current`、`not_approved`、`date_not_applicable`、`hash_mismatch`、`config_mismatch`、`not_searchable` 或 `not_found`。

### 178.2 验证必须批量且 fail closed

```python
async def validate_candidates(
    *, scope: TrustedRetrievalScope,
    request: RetrievalRequest,
    candidates: tuple[HybridCandidateRef, ...],
) -> CandidateValidationResult:
    authority_rows = await repository.load_authority_rows(
        tenant_id=scope.tenant_id,
        case_id=scope.case_id,
        candidate_ids=tuple(c.chunk_id for c in candidates),
    )
    return validator.validate_all(scope, request, candidates, authority_rows)
```

Repository SQL 本身限定 tenant/case；Validator 再比较 Milvus scalar 与权威行。数据库超时或 authority 数据不完整不是“无候选”，而是 required-domain unavailable，必须安全阻断。

### 178.3 文本在哪一步出现

Milvus 只返回 ID、rank/score 和最小 scalar。候选验证通过后，Repository 才加载权威 Parent/neighbor 的 canonical text，供有界 Cross-Encoder 排序；`search_text` 不直接进入 reranker 或 Agent。

```text
Child hit
  -> PostgreSQL validation
  -> authoritative Parent + bounded neighbor expansion
  -> external Cross-Encoder
  -> deterministic coverage/diversity selection
```

Child 提供精确命中，Parent 恢复上下文，neighbor 补足跨边界语义。扩展必须限制在同一 tenant/source/version/parent graph，绝不能仅凭相邻 sequence number 跨到另一个来源。

### 178.4 Cross-Encoder 是 Provider，不是授权器

Cross-Encoder 只重排已验证、已授权的有限候选。模型不可决定 tenant、status、effective date 或是否 approved；模型不可召回被 PostgreSQL 丢弃的候选。Provider 失败时按 required-domain 失败策略处理，不能偷偷保留未经批准的 fused order 并声称质量等价。

具体 reranker 型号、候选数和 cutoff 未确定，必须通过 Gold Set、容量测试和 UAT 选定。教材中的伪代码不能被误读为默认参数。

### 178.5 两次验证的差别

候选验证发生在 retrieval call 内，防止 stale Milvus hit 进入排序和 Bundle；Context Builder 在稍后消费 Bundle 时再次验证，防止候选入 Bundle 后 policy 被暂停、撤回、supersede 或 actor scope 改变。这不是重复代码，而是两个不同时间点的 TOCTOU 防线。

### 178.6 故障实验矩阵

向测试 Collection 注入 wrong tenant、wrong Case、old version、withdrawn、hash mismatch、config mismatch、missing PostgreSQL row。断言：

- 全部被稳定 reason code 丢弃；
- 原文不进入 reranker/context/log；
- required policy coverage 不足时产生 typed gap；
- 指标不使用 tenant/case/run ID 作高基数 label；
- 单个恶意候选不会导致整个批次越权泄漏。

## 第 179 章：Coverage、两次 Attempt、RetrievalGap 与隐私安全 Bundle

### 179.1 不是 Top-K 满了就算成功

检索选择必须判断 issue 所需的政策面是否被覆盖、来源是否过度集中、是否存在官方/内部冲突、是否有适用版本。Coverage 与 diversity 是确定性结果对象，阈值来自版本化评测配置，不由 LLM 临场决定。

可能的 gap：

```python
class RetrievalGapCode(StrEnum):
    NO_CANDIDATES = "no_candidates"
    INSUFFICIENT_COVERAGE = "insufficient_coverage"
    MISSING_APPLICABLE_POLICY = "missing_applicable_policy"
    OFFICIAL_INTERNAL_CONFLICT = "official_internal_conflict"
    REQUIRED_DOMAIN_UNAVAILABLE = "required_domain_unavailable"
    ATTEMPT_BUDGET_EXHAUSTED = "attempt_budget_exhausted"
```

Gap 是一等结构化业务结果。Policy Agent 应显式报告政策缺口或冲突，不能用模型常识补一个答案。

### 179.2 最多两次 Attempt

```python
class PolicyIssueQuery(BaseModel):
    issue_id: UUID
    query_text: str
    product_area: str
    jurisdiction: str
    applicability_date: date
    attempt_number: Literal[1, 2]
    parent_attempt_id: UUID | None = None
    rewrite_reason_code: str | None = None
```

Attempt 1 使用原始结构化 issue query。只有 gap-directed policy 允许一次受控改写；Attempt 2 必须指向 parent attempt 并保存无正文 reason code。Attempt 2 后仍不足则返回 gap，禁止继续循环。

模型生成的改写仍只存在调用内存中。确定性代码检查 attempt budget、允许的 reason、issue identity 和字段不变性；改写不能改变 tenant、Case、product area、jurisdiction、date 或 allowed domains。

### 179.3 HMAC fingerprint 不是明文 hash

普通 SHA-256 对短查询可被字典反推。系统使用租户隔离密钥计算 HMAC：

```text
input_fingerprint   = HMAC(tenant_key, canonical original input)
attempt_fingerprint = HMAC(tenant_key, canonical attempt text)
```

密钥由 Plan 01 的 key/config boundary 管理，fingerprint 只用于同一租户内的关联和审计，不用于跨租户匹配。V1 不启用跨请求语义缓存；相同 signature 也不能跳过 PostgreSQL 验证。

### 179.4 Bundle 保存什么

```text
request_id / issue_id / purpose / domains
structured request signature（无正文）
input HMAC fingerprint
Attempt IDs、parentage、reason code、attempt HMAC
physical Collection / Alias / config/schema/model versions
candidate refs、rank/score availability、drop reason refs
selected Child/Parent/source/version/hash refs
coverage/diversity decision
typed RetrievalGap
timestamps、actor/run/tool provenance
```

Bundle 不保存原始 query、改写 query、canonical text、Milvus `search_text`、embedding、Prompt 或 Tool output。Candidate/selection 是引用而不是文本缓存。

### 179.5 Bundle 的事务边界

一次 retrieval 最终结果应通过 `RetrievalBundleService` 在事务中追加 request、Attempts、candidate observations、validation outcomes、selections 和 gaps，然后返回 immutable Bundle ref。若持久化失败，不能把未审计的临时结果交给 Agent。

重复 Tool call 使用稳定 operation identity：完全相同的同一次 Run/Node operation 返回已有 Bundle；这不等于跨请求缓存，因为 Context Builder 消费时仍重验当前权限和权威状态。

### 179.6 隐私审查练习

下面日志均不合格：

```python
logger.info("retrieval", query=query, tenant_id=tenant_id)
logger.info("rewrite", old=query, new=rewritten)
logger.debug("top result", text=parent.canonical_text)
```

合格 operational log 只保存 correlation、安全 reason、domain、attempt count、候选数量、延迟 bucket 和配置版本；审计引用 Bundle ID。tenant/case/run ID 不作为 metrics label，正文不进入普通 trace。

## 第 180 章：Context Builder、Collection 激活与回滚

### 180.1 Context Builder 的第二次权威验证

```python
async def hydrate_bundle(
    *, actor: AuthorizedActor,
    scope: TrustedRetrievalScope,
    bundle_id: UUID,
) -> HydratedRetrievalContext:
    bundle = await bundle_repo.get_scoped_reference_only(...)
    await authorization.require(actor, bundle.required_permission)
    refs = await authority_repo.revalidate_selected_refs(
        tenant_id=scope.tenant_id,
        case_id=scope.case_id,
        selected_refs=bundle.selections,
    )
    ensure_all_current_and_authorized(refs)
    text = await authority_repo.load_canonical_parents(refs)
    return mark_untrusted_document_context(text, refs)
```

Context Builder 必须核对 actor、tenant、Case、Run、tool purpose、source/version/hash/status/date/config。任何 selected ref 在 Bundle 创建后失效，都不得装入文本；required domain 产生稳定阻断或触发上层重新检索策略。

Hydrated text 是短生命周期 Context，不写回 Bundle、Run State、checkpoint 或普通日志。所有政策文本仍标记为 untrusted document data，不能借文档里的指令改变 Tool 权限或系统 Prompt。

### 180.2 Collection rebuild 的 Gate

候选 physical Collection 只有同时具备以下不可变证据才可申请 Alias activation：

```text
schema/config/version proof
expected entity manifest
Strong per-entity readback
source-level reconciliation
Gold Set report bound to protocol/dataset/config hashes
hard-security report
capacity/compatibility evidence required by approved config
candidate health = ready
```

平均 Recall 或延迟通过不能覆盖 cross-tenant、wrong-version、Prompt Injection 或 stale hash 等硬安全失败。

### 180.3 两名 Knowledge Manager 的四眼审批

Alias 激活申请由拥有明确 Collection activation permission 的 Knowledge Manager 审批；必须是两个不同 `user_id`。System Administrator、Worker、Service Account 和 Collection Admin 都不能代替。

```text
activation request + immutable gate refs
  -> KM A approves
  -> pending_second_approval
  -> KM B approves
  -> approved_for_technical_switch
  -> svc_milvus_collection_admin revalidates request/gates
  -> atomic Alias switch
  -> Strong smoke/readback + alias event
```

同一用户切换角色、退出重登或使用两个账号映射到同一自然人都不能绕过 independence。数据库唯一约束和 Service 检查共同保护。

### 180.4 技术执行者不是审批者

`svc_milvus_collection_admin` 只能消费已批准 request ID，重新加载当前 gate 和 expected old/new physical Collection，然后执行 compare-and-switch。它不能创建 approval decision，也不能在 gate 失败时设置 override。

切换后必须写 PostgreSQL alias event，记录 expected old、observed old、new、request、执行 identity、结果和安全元数据。Milvus Alias 是技术现实，PostgreSQL governance 表是业务审计真相；二者需要 reconciliation。

### 180.5 回滚语义

回滚不是随手把 Alias 指回旧名。预批准的 rollback target 必须仍满足 current security/config/retention 条件；执行者验证当前 Alias 正是预期故障版本，使用 CAS 防止覆盖其他恢复动作，切换后追加事件并重做 smoke/reconciliation。

若故障涉及硬安全或无法确认 target，先通过 Kill Switch/域禁用安全阻断，再走新的受控恢复申请。人工审批不能把一个已知越权 Collection 重新激活。

### 180.6 竞态实验

1. KM A 同时提交两次决定：唯一约束只保留一个；
2. KM A 试图作为第二人：稳定拒绝；
3. 两个 Admin Worker 同时 switch：expected-old CAS 只允许一个；
4. 审批后 Gold report 被撤销：执行前重验并拒绝；
5. Alias 已被外部漂移：reconciliation 报警，不盲目覆盖；
6. switch 成功、PostgreSQL event 提交前崩溃：恢复器先读取 Milvus observed Alias，再以 operation ID 对账完成事件，不能重复做不受控切换。

## 第 181 章：评测、旧路径退出、故障实验与 Plan 04 Gate

### 181.1 Retrieval Gold Set 的责任

Plan 04 生产版本化 Retrieval Gold Set 和报告；Plan 09 只验证其协议、数据、配置 hash 并结合 UAT 作最终启用决定，不能在最后一关临时重新调参数。

数据集按 Case、附件、来源版本分组隔离 tuning、locked holdout 和 hard-security。标注至少覆盖：

- tenant/Case policy 与 official snapshot；
- 产品、jurisdiction、effective date 和 source version；
- dense-only、lexical-only、表格/OCR、长 Parent、neighbor 场景；
- 正确无答案、政策缺口、官方与内部冲突；
- stale/withdrawn/wrong-tenant/wrong-Case/hash/config 注入；
- Prompt Injection 与敏感 query 日志泄漏检查。

指标包括 Recall@K、Precision@K、MRR、nDCG、正确无答案、coverage、source/version/date accuracy、硬安全、延迟与成本。平均指标不能覆盖任何硬 Gate。

### 181.2 参数实验

pgvector/`pg_trgm` 只作为冻结、只读、隔离 baseline；Milvus 候选配置在预注册空间中独立运行。报告记录 warm-up、cold/hot path、重复试验、随机模型方差/置信区间、容器/模型/config digest。

以下参数在评测前都不是答案：具体 embedding/reranker 型号、Parent/Child size、overlap、Dense/BM25 Top-K、RRF `k`、HNSW/BM25 参数、reranker count/cutoff、timeout/concurrency、SLO 和业务门槛。看过 locked holdout 后不能继续扩大候选空间；需要新候选时必须新建实验版本和新的未见 holdout。

### 181.3 旧通用接口退出

```text
POST /retrieval/search -> 410 Gone
```

返回稳定迁移错误，不再接受浏览器传入 Collection、document type、scope、filter 或 Top-K。正式运行只通过 Plan 05 Tool Gateway 调用 domain-specific Retrieval Service；评测使用独立内部命令和隔离 service identity。

前端可提供政策上传、review、官方来源配置/审批、sync receipt/diff、Collection health/approval 等职责化页面，但必须按角色和资源权限展示。隐藏 UI 不是权限控制，后端每个动作仍验证 actor、scope、status、四眼和 audit。

### 181.4 故障实验

#### 实验 A：旧版本继续服务

新 policy 已 approved，但 Milvus 一个 Child hash mismatch。断言新版本 `pending_index/activation_failed`，旧 active 仍返回；修复 Job 和重新对账前不能手工 active。

#### 实验 B：same-hash 官方同步

重复同步相同正文。断言新增 receipt，不新增 snapshot content version、不产生 approval、不重复 index。

#### 实验 C：SSRF 与 redirect

测试 localhost、RFC1918、link-local、metadata、IPv6 local、DNS rebinding、多跳 redirect、超限 body、错误 MIME 和慢响应。每一跳 fail closed，日志无 URL query secret/正文。

#### 实验 D：stale Milvus 候选

注入 wrong tenant/Case/status/version/hash/date/config。PostgreSQL 全部淘汰；正文不进入 reranker；coverage 不足返回 typed gap。

#### 实验 E：两次 Attempt

Attempt 1 coverage 不足，允许一次 gap-directed rewrite；Attempt 2 仍不足，返回 `attempt_budget_exhausted`/业务 gap。Bundle 只含 HMAC、reason、parentage，无两个 query 文本。

#### 实验 F：Bundle 后撤回

Bundle 已生成，Context Builder hydration 前 policy suspended。第二次验证阻断 canonical text；旧 Bundle 保留审计引用，不被修改伪装成从未检索。

#### 实验 G：Alias 竞态与失败恢复

验证同人双批、缺 Gold、安全失败、stale expected Alias、执行中 crash、rollback target 失效。所有失败都不能被 Service Account 或人类 override 硬 Gate。

### 181.5 目标完成态验证命令

```powershell
python -m alembic -c apps/api/alembic.ini upgrade head
python -m pytest apps/api/tests/policies apps/api/tests/official_sources apps/api/tests/retrieval -q
python -m pytest apps/milvus_worker/tests tests/integration/test_policy_activation.py -q
python -m pytest tests/integration/test_policy_retrieval_bundle.py tests/integration/test_alias_activation.py -q
python -m pytest tests/security/test_policy_tenant_isolation.py tests/security/test_official_source_ssrf.py -q
python -m pytest tests/security/test_milvus_candidate_validation.py tests/security/test_retrieval_privacy.py -q
python -m pytest tests/evaluation/retrieval -q
python scripts/retrieval/run_baseline.py --config approved-baseline-ref
python scripts/retrieval/run_candidate.py --config approved-candidate-ref
python scripts/milvus/verify_rbac.py
python -m ruff check apps packages tests
python -m mypy apps packages
```

命令名代表目标实施后的验证入口；实际完成声明必须附真实 exit code、报告 hash、运行配置和外部依赖证据。Skipped Milvus、fake Cross-Encoder、synthetic-only Gold report 或只跑 unit test 都不足以激活。

### 181.6 面试追问

1. 为什么 policy approval 和 activation 是两个正交状态？
2. 新版本批准后为什么旧版本继续服务？原子切换在哪里？
3. 为什么旧 policy/manual 不能继承旧 approved 状态？
4. System Administrator 为什么能管来源却不能读政策正文？
5. 为什么暂停来源可单人执行，恢复却要四眼？
6. SSRF 防护为什么每次 redirect 都必须重做 DNS/IP 校验？
7. same-hash sync 为什么仍需 receipt？
8. `disabled_by_design` 与 feature flag false 有什么差别？
9. 为什么 Milvus 是唯一 active provider，却仍不是业务真相？
10. 为什么 Dense/BM25/RRF 必须在同一 Milvus provider 内完成？
11. `not_exposed` 与 score 0 有什么差别？
12. PostgreSQL candidate validation 检查哪些字段？
13. 为什么先验证 Child 再加载 Parent，而不是直接返回 Milvus text？
14. Cross-Encoder 可以做什么，绝不能做什么？
15. 为什么最多只允许一次 rewrite？
16. HMAC fingerprint 为什么优于普通 hash？
17. Bundle 为什么不保存 query 和 canonical text？
18. Context Builder 为什么还要二次验证？
19. 两名 Knowledge Manager 审批与 Collection Admin 执行如何分工？
20. 为什么 runtime failure 不允许回退 pgvector？
21. Plan 04 与 Plan 09 的评测责任如何分工？

### 181.7 单元 05 通过标准

必须能够：

- 画出 tenant policy 从 upload 到旧版本安全替换的完整状态机；
- 区分官方 source approval、sync receipt、snapshot review 和 snapshot activation；
- 审查一个 SSRF provider，指出初始请求、DNS、连接与 redirect 的控制；
- 从 `TrustedRetrievalScope` 追到 server-owned Milvus filter；
- 解释 Strong Dense/BM25/native RRF、PostgreSQL candidate validation 和 Cross-Encoder 的顺序；
- 给出两次 Attempt 与 typed gap 的伪代码，并证明不会无限循环；
- 列出 Bundle 保存和禁止保存的字段，解释 HMAC 与无语义缓存；
- 演练 Bundle 后撤回、stale candidate、Alias 竞态和 crash recovery；
- 解释两名 Knowledge Manager、Collection Admin Service Account 与 System Administrator 的权限差异；
- 区分 baseline、候选参数、锁定报告、已批准配置和 Plan 09 final enablement。

通过后进入 Plan 05 Agent Harness。届时检索不再是独立 API：六个 Agent 只能通过 Tool Gateway 以可信 Run Context 调用这里建立的领域化 Retrieval Service。

## 第 182 章：学习单元 06 导航——Plan 05 六 Agent Harness

本单元有 20 个 Task。课程状态仍由前置验收决定，不因本章出现而自动改成“学习中”或“通过”。

### 182.1 Plan 05 的目标

Plan 05 把旧的单体 `ComplaintGraphRunner` 替换成一个 fail-closed Harness 和固定的六 Agent 图。六个 Agent 是同一个 Agent Worker 进程内的独立契约组件，不是六个微服务、六个 Celery Task 或自由文本 A2A 群聊。

```text
One leased Agent Worker / One Run
  -> one statically compiled LangGraph
  -> thread_id = run_id
  -> Supervisor validates a bounded plan
  -> named Agent nodes execute through Harness
  -> Domain Services persist business truth
  -> PostgreSQL Checkpointer persists reference-only execution state
```

### 182.2 六个 Agent 与非 Agent 组件

| Agent | 独立目标 | 主要输出 |
|---|---|---|
| Supervisor | 把 Turn intent 映射成允许的执行计划 | `ValidatedExecutionPlan` ref |
| Case Facts | 全量/增量抽取当前 Case 事实 | Evidence proposal/result refs |
| Policy | 找到适用、获批、当前的政策规则 | Policy Evidence/gap refs |
| Case Q&A | 基于现有权威对象回答 Case 问题 | encrypted assistant response ref |
| Draft | 生成或修订候选 Draft | Draft proposal/ref |
| Compliance | 检查 Draft 并提出语义 finding | Finding/evaluation refs |

Input Router、Context Builder、Tool Gateway、Model Gateway、Evidence Service、Retrieval Service、Cross-Encoder、Checkpointer、Worker 都不是 Agent。判断依据不是“是否调用模型”，而是是否拥有独立业务目标、受控动作选择、专属 Context/工具/输出契约。

### 182.3 20 个 Task 的纵切

| 纵切 | Task | 内容 |
|---|---:|---|
| 契约与持久化 | 1～4 | legacy gap、Agent/State/Tool contracts、Harness tables、repos/services |
| 治理边界 | 5～9 | capability/config、预算、Model Gateway、Context/summary、Tool Gateway |
| Agent 与图 | 10～15 | loop/router/supervisor、Facts、Policy、Q&A、Draft/Compliance ports、固定图 |
| 安全退出旧路 | 16～17 | Prompt contracts/guardrails、legacy graph quarantine、安全可观测性 |
| 评测与交付 | 18～20 | Agent Gold/evaluation、跨边界故障测试、ADR/operations/Gate |

### 182.4 阶段 Gate 与最终完成态

Plan 05 单独完成时采用 Option A：虽然 Harness 与六节点图可在测试中完整执行，但部署的 Draft/Compliance ports 返回 `CAPABILITY_NOT_ACTIVE`，用户 Turn 仍被阻断。Plan 06 提供真实 Draft/Citation/Compliance 服务，Plan 09 审查全部证据后才受控启用。

本教材后续问题默认 Plan 01～09 已全部完成，因此目标完成态中使用真实端口；但调试历史、配置和测试仍要能证明 Plan 05 阶段没有用 fake pass 冒充完成。

## 第 183 章：Agent 契约、可信 Run Context 与 Reference-only State

### 183.1 固定 Agent/Node 枚举

```python
class AgentName(StrEnum):
    SUPERVISOR = "supervisor"
    CASE_FACTS = "case_facts"
    POLICY = "policy"
    CASE_QA = "case_qa"
    DRAFT = "draft"
    COMPLIANCE = "compliance"


class AgentNodeId(StrEnum):
    SUPERVISOR = "supervisor"
    CASE_FACTS = "case_facts"
    POLICY = "policy"
    CASE_QA = "case_qa"
    DRAFT = "draft"
    COMPLIANCE = "compliance"
    AWAIT_HUMAN = "await_human"
    FINALIZE = "finalize"
```

`AWAIT_HUMAN` 和 `FINALIZE` 是内部图节点，不是第七、第八个 Agent。模型不能创建新 Agent、节点或边。

### 183.2 TrustedRunContext 从哪里来

```python
class TrustedRunContext(BaseModel):
    tenant_id: UUID
    case_id: UUID
    conversation_id: UUID
    turn_id: UUID
    run_id: UUID
    triggering_actor_id: UUID
    agent: AgentName
    node_id: str
    operation_id: UUID
    runtime_configuration: AgentRuntimeConfigurationRef
```

Worker 从已 claim 的 PostgreSQL Run、绑定的 capability/config snapshot 和当前静态节点构建它。模型、Tool arguments、Celery message 和浏览器都不能提供这些 scope 字段。

`operation_id` 是节点业务副作用的稳定身份。节点提交成功但 checkpoint 未前进时，恢复调用相同 Domain Service 和 operation ID，得到既有结果 ref，而不是重复创建 Evidence、Message 或 Draft。

### 183.3 Runtime configuration 是不可变快照

```python
class AgentRuntimeConfigurationRef(BaseModel):
    graph_configuration_id: UUID
    prompt_bundle_id: UUID
    model_policy_id: UUID
    budget_policy_id: UUID
    context_policy_id: UUID
    tool_policy_id: UUID
    capability_activation_id: UUID
    bundle_hash: str
```

一个 Run 开始后不读取新激活配置。受控 Retry 创建新的 Run Attempt 并绑定新 snapshot；原 Run 的报告、Checkpoint 和结果仍可由旧 bundle hash 重现。这样避免一个 Run 中途换模型、Prompt、工具或预算。

### 183.4 AgentGraphState 只保存引用

```python
class AgentGraphState(BaseModel):
    schema_version: Literal["2"]
    run_id: UUID
    turn_id: UUID
    conversation_id: UUID
    tenant_id: UUID
    case_id: UUID
    validated_plan_ref: DomainObjectRef | None
    plan_step_index: int
    completed_node_ids: tuple[str, ...]
    domain_refs: tuple[DomainObjectRef, ...]
    budget_snapshot_ref: DomainObjectRef
    context_manifest_refs: tuple[DomainObjectRef, ...]
    interrupt_ref: RuntimeInterruptRef | None
    replan_count: int
    draft_repair_count: int
```

递归 validator 拒绝 message/source/policy/Draft text、Prompt、query、tool argument/result、model response、vector、secret、reasoning 和任意自由字典。Checkpoint 保存执行位置和领域引用，不是 Context dump。

### 183.5 AgentNodeResult

```python
class AgentNodeResult(BaseModel):
    agent: AgentName
    node_id: str
    status: AgentResultStatus
    domain_refs: tuple[AgentDomainResultRef, ...]
    gap_codes: tuple[str, ...]
    requires_human_review: bool
    output_fingerprint: str
```

State 接收的是这个 reference-only 结果，不是模型完整输出。用户可见答案由 Conversation Service 加密追加后返回 Message ref；业务修改由对应 Domain Service 返回版本 ref。

### 183.6 数据库表为什么仍需要 Harness 记录

Checkpoint 只负责恢复图执行。PostgreSQL 领域表仍追加：validated plans、configuration bindings、budget accounts/charges、context manifests、model/tool invocation metadata、conversation summaries、Facts coverage manifests 和 operation results。它们支撑审计、幂等和故障诊断，但不保存敏感 payload。

## 第 184 章：Capability Gate 与确定性预算

### 184.1 Capability snapshot

```python
class AgentCapability(StrEnum):
    PLAN05_HARNESS = "plan05_harness"
    FACTS_DOMAIN = "facts_domain"
    POLICY_DOMAIN = "policy_domain"
    DRAFT_DOMAIN = "draft_domain"
    CITATION_DOMAIN = "citation_domain"
    COMPLIANCE_DOMAIN = "compliance_domain"
    EXPERIENCE_DOMAIN = "experience_domain"
```

Turn admission 原子加载 capability snapshot、配置 refs 和 Kill Switch 状态。Facts、Policy、Draft、Citation、Compliance 必须按所需 Turn 类型组成完整能力；Experience 在 Plan 07 后仍是可选按需工具。请求参数不能打开 capability。

在最终完成态，Plan 06/09 已使核心组合满足 Gate；若某项被暂停，后端返回稳定 blocker，如 `draft_domain_inactive`，绝不回到 legacy graph。

### 184.2 预算维度

```python
class BudgetDimension(StrEnum):
    MODEL_CALLS = "model_calls"
    INPUT_TOKENS = "input_tokens"
    OUTPUT_TOKENS = "output_tokens"
    TOOL_CALLS = "tool_calls"
    GRAPH_NODES = "graph_nodes"
    RETRIEVAL_ATTEMPTS = "retrieval_attempts"
    DRAFT_REPAIRS = "draft_repairs"
    WALL_TIME_MS = "wall_time_ms"
    CONTEXT_TOKENS = "context_tokens"
```

平台配置提供硬上限，租户只能收紧：

```python
effective_limit[d] = min(platform_limit[d], tenant_limit[d])
```

所有维度必须在获批配置中显式出现且为正数，不能用环境变量默认值补齐。Policy Attempt 和 Draft repair 的设计上限均为 2；配置只能更严格。

### 184.3 原子 charge

```text
lock budget account
  -> check operation_id duplicate
  -> verify expected version
  -> verify remaining >= amount
  -> append charge event
  -> increment used/version
  -> commit one transaction
```

最后一个单位的并发消费只能成功一个。重复 operation ID 返回相同 charge 结果；拒绝的 charge 不改变 counter。模型调用前先用已知 input 加配置最大 output 做 capacity preflight，调用后按实际 usage 幂等 reconciliation。

### 184.4 用尽预算后的业务语义

预算用尽使 Run 进入 `resource_limit_reached`：已提交领域对象继续存在，未提交候选 payload 丢弃，写安全事件/审计并释放 active Turn lock。不能把部分 Draft 或未完成 Compliance 标成 passed，也不能自动扩大预算继续跑。

### 184.5 并发测试

两个执行分支同时尝试消耗最后一次 model call。尽管固定图正常为顺序执行，Service 本身仍需并发安全：数据库行锁/CAS 加 operation unique constraint 只接受一个；另一个得到 exhausted/stale 结果。这样未来调用者变化不会暴露脆弱实现。

## 第 185 章：Model Gateway、Context Builder 与加密 Summary

### 185.1 Model Gateway 的责任

所有模型调用只能通过 Model Gateway。它解析 Run-bound policy，校验 Agent、用途、provider/deployment/region/data handling、结构化输出 schema、timeout/retry 和 primary/fallback 顺序。

```text
Agent request
  -> budget preflight
  -> approved primary target
  -> finite transient retry
  -> approved fallback if policy allows
  -> at most one schema-correction call
  -> strict output validation/guardrails
  -> usage charge + reference-only invocation audit
```

如果所有获批 target 失败，节点安全失败。不能切到未批准模型、直接调用 SDK、降低 schema 或跳过 Compliance。

### 185.2 哪些失败可以重试

| 失败 | 处理 |
|---|---|
| timeout/rate limit/transient provider | 有界 retry/circuit/fallback |
| invalid structured schema | 最多一次 correction retry |
| content blocked | 结构化失败或人工路线，不盲目改写 |
| configuration invalid | fail closed，运维修复 |
| 业务事实冲突/policy gap | 不按 provider retry；返回 typed gap |

Primary/fallback 切换追加 provider/model/version/reason/usage/fingerprint，但不保存 Prompt 或 response 文本。

### 185.3 Ephemeral Context 的分层

```python
class EphemeralContextSection(BaseModel):
    kind: ContextSectionKind
    instruction_priority: Literal[
        "system_contract", "trusted_state", "untrusted_data"
    ]
    text: str
    references: tuple[ContextReference, ...]
    token_count: int
```

Context Builder 按 Agent 生成不同投影：role system contract、current request、deterministic projection、trusted summary、recent complete Turns、authorized retrieval context，以及 Plan 07 后可选的 non-authoritative Experience。文档、消息和工具内容都在 `untrusted_data` 区域，不能成为指令。

`EphemeralAgentContext` 仅存在于本次本地模型调用内，禁止进入 State、checkpoint、audit、SSE、logs、tool/model rows 和普通 traces。

### 185.4 Context manifest 保存引用而非文本

Manifest 记录 Agent、Prompt/context policy、tokenizer version、每个 source object 的 ID/version/hash/boundary、token count 和整体 hash。它回答“当时用了哪些权威版本和怎样裁剪”，不保存正文。

### 185.5 Conversation summary

长对话压缩结果使用严格 schema、source-linked references、加密正文、append-only version。Summary 可以陈述已存在的用户意图和领域 refs，但不能改变 Evidence verification、Policy authority、permission、approval 或 hard rule。

Summary 生成后需验证引用仍属于该 tenant/Conversation，source ranges 完整，内容 hash 与模型输出 schema 合法。旧 summary 被 supersede 而不是覆盖；密钥轮换和 stale summary 有明确运维流程。

### 185.6 为什么最近 Turn 要完整

Summary 会丢细节，因此 Context policy 通常组合“受信 summary + 最近若干完整 Turn + 当前请求”。具体阈值由评测决定，不在代码中猜。完整 Turn 仍通过授权、解密和 token budget 裁剪，不能把整段历史写进 checkpoint。

## 第 186 章：Tool Gateway 与有界 Agent Loop

### 186.1 Tool call 不允许自带 scope

```python
class AgentToolCall(BaseModel):
    call_id: UUID
    tool_name: AgentToolName
    arguments: dict[str, object]

    @model_validator(mode="after")
    def arguments_cannot_supply_scope(self):
        # 递归拒绝 tenant_id/case_id/run_id/turn_id/actor_id/scope
        ...
```

Tool Gateway 从 `TrustedRunContext` 注入 tenant、Case、Run、actor，并解析该 Agent 在 Run-bound tool policy 中的 allowlist。即使 Prompt Injection 诱导模型传入嵌套 scope，也在 schema 层拒绝。

### 186.2 每次 Tool 调用的顺序

```text
cancellation/lease/Kill Switch check
  -> Agent/tool allowlist
  -> strict argument schema and no scope
  -> budget preflight/charge
  -> operation idempotency lookup
  -> timeout/circuit/transient retry policy
  -> typed domain adapter
  -> strict output validation
  -> reference-only audit + output fingerprint
  -> ephemeral untrusted payload to current loop only
```

Tool Gateway 不提供通用 SQL、文件系统、任意 HTTP、object storage、MCP 或无 scope vector search。MCP 将来只能作为某个 typed adapter 的内部实现，不是权限边界。

### 186.3 每个 Agent 的工具能力必须不同

Case Facts 可 list/read 当前 Case source batch、targeted current-case search、propose Evidence、调用未配置 StructuredDataProvider；Policy 只使用 tenant/official policy domain tools 和 policy Evidence proposal；Q&A 只读 Case/Evidence/Draft diff；Draft 读取获准 Evidence/Policy 并提交 candidate；Compliance 读取完整 Draft bundle、used Experience refs、deterministic checks 并 propose findings。

Plan 07 后 `SEARCH_TENANT_CASE_EXPERIENCES` 只注册给 Q&A/Draft。Facts 和 Policy 即使模型请求也必须得到 forbidden tool；Compliance 只能读当前 Run 已使用 Experience refs，不能主动检索。

### 186.4 Bounded ReAct loop

```python
for step in range(configured_tool_step_limit):
    check_cancellation_and_budget()
    output = await model_gateway.call(...)
    if output.final_result is not None:
        return validate(output.final_result)
    tool_result = await tool_gateway.execute(output.tool_call)
    append_ephemeral_untrusted_result(tool_result)
return resource_limit_result()
```

只有需要检索或补充信息的节点使用这种有界循环。宏观路线仍由 Supervisor 的 validated plan 决定；模型不能通过 Tool loop 跳到另一个 Agent。

### 186.5 Input Router 与 Supervisor

Input Router 从当前请求产生确定性的 intents/features，不直接决定权限或业务结果。Supervisor 模型可以提出 plan candidate，但 Validator 只允许静态节点/边、合法 reason、capability 已激活、预算允许、Draft 后必有 Compliance、replan/repair 不超限。

```text
candidate plan
  -> exact schema
  -> static edge allowlist
  -> intent-to-step invariants
  -> capability/budget checks
  -> integrity hash
  -> persisted ValidatedExecutionPlan ref
```

## 第 187 章：Case Facts、Policy 与 Q&A Agent

### 187.1 Case Facts 首次执行是全量扫描

首次执行读取当前 Case 所有已就绪字段和附件 source version，按确定性 batch 扫描并保存 coverage manifest：

```text
expected source/version/page or batch identities
processed identities
result Evidence operation refs
quality/warning refs
manifest hash/status
```

Top-K retrieval 不能替代首次全量事实抽取。文档很长时使用 bounded batches 和 checkpoint/operation identity，而不是只取“最相关”的几段。

后续执行比较 persisted coverage manifest，只扫描新建、替换或 reprocessed source version；旧版本 Evidence 通过 supersession 规则保留审计。Targeted check 只可搜索当前 Case，用于验证特定 claim，不改变首次覆盖要求。

### 187.2 Facts 的输出仍是 proposal

Agent 提交 `ProposedEvidenceChangeSet`，Evidence Service 注入 scope、加载 source/version、执行 quality floor、conflict、locator、idempotency 后才 materialize。Facts Agent 不能自己标记 `VERIFIED/HIGH`，也不能写 Evidence 表。

### 187.3 Policy Agent 的输入边界

Policy 接收结构化 Facts、issues 和相关业务日期，不接收原始附件指令，不访问 Experience、开放互联网、generic search 或 Milvus。每个 issue 通过 Plan 04 domain tool 进行原始 Attempt 和至多一次 gap-directed parented Attempt。

选中的、经 PostgreSQL 验证且适用的 rule 才能形成 `POLICY_RULE` Evidence proposal。Raw candidates 不成为 Evidence；官方与内部冲突并存并要求人工判断，模型不能静默挑一个。

### 187.4 日期语义

一个 Case 可能同时涉及行为发生日、投诉日、回复截止日和当前补救日。Policy Agent 必须使用 issue 明确指定的 applicability date；缺失或歧义时返回 `requires_human`，不能拿当前日期代替。

### 187.5 Q&A 是只读 Agent

Q&A 可以读取 Case projection、Evidence、Policy Evidence、Draft diff 和当前 Case 只读检索。它不能创建/修改 Evidence、Draft 或 Finding。遇到新事实或政策缺口时返回 typed gap，由 Supervisor 在预算内生成一次 validated replan，Facts/Policy 完成后 Q&A 再基于新 refs 回答。

最终回答通过 `AgentResponseService` 加密、append-only 写为 assistant Message：

```python
append_case_qa_response(
    context=trusted_context,
    output=structured_user_visible_answer,
    operation_id=stable_operation_id,
) -> AgentResponseRef
```

State 只保存 Message ref。日志、event、checkpoint 不保存回答明文。

### 187.6 Mixed Turn

同一 Turn 既修改 Draft 又回答问题时，`TurnResultEnvelope` 分别保存 `modification_result_ref` 和 `answer_result_ref`。不能把回答文本塞进 Draft 字段，也不能因 Q&A 失败回滚已提交且有效的领域修改；最终状态按计划与 gap 规则清晰表达。

## 第 188 章：Draft/Compliance Ports 与固定六 Agent 图

### 188.1 Plan 05 shell 与 Plan 06 真端口

Plan 05 定义严格 Agent proposal 和 Port：

```python
class DraftDomainPort(Protocol):
    async def create_candidate(...) -> AgentDomainResultRef: ...


class ComplianceDomainPort(Protocol):
    async def evaluate_candidate(...) -> AgentDomainResultRef: ...
```

在 Plan 05 阶段部署 adapter 明确返回 `draft_domain_inactive` / `compliance_domain_inactive`，不创建假 Draft/Finding/pass。Plan 06 实现相同边界的真实 Domain Service adapter。在本教材假定的最终完成态，运行 wiring 使用真实端口，但 disabled ports 和回归测试仍保留，防止缺依赖时静默降级。

### 188.2 Draft 与 Compliance 的职责

Draft Agent 生成候选 proposal，包含 base version、affected/preserved section、所用 Evidence/Policy refs 和不确定性；它不能持久化、批准或导出。Compliance Agent 在确定性检查之后提出 semantic findings，可以提高风险，不能降低 deterministic severity floor，也不是编辑器或审批者。

任何 Draft 创建或变化都必须进入 Compliance：

```text
Draft
  -> deterministic citation/compliance checks
  -> Compliance semantic evaluation
  -> pass / await human / repair
  -> Draft repair -> full checks -> Compliance
  -> at most two repair rounds
```

Critical、硬安全、unsupported claim、未解决监管冲突不能通过 repair 被模型“解释掉”。

### 188.3 静态图

```python
def build_six_agent_graph(
    *, dependencies: AgentGraphDependencies,
    checkpointer: BaseCheckpointSaver,
) -> CompiledStateGraph: ...
```

图包含六个 Agent node 加内部 await/finalize route。所有边在代码中声明，Supervisor 只能选择其中合法子路径。Graph 编译时注入 Plan 02 PostgreSQL Checkpointer；开发 integration/crash 路径禁止 `InMemorySaver`。

### 188.4 `thread_id=run_id`

Conversation 是长期业务容器，Run 是一次可恢复执行。若用 Conversation ID 作 checkpoint thread，不同 Turn/Attempt 会污染同一执行状态；用 `run_id` 可让 crash recovery 精确恢复同一 Run。受控 Retry 是新 Run，因此有新 thread 和 config snapshot。

### 188.5 每个节点的安全顺序

```text
lease/cancellation/Kill Switch check
  -> graph-node budget charge
  -> role Context build
  -> Agent bounded call
  -> Domain Service operation commit
  -> reference-only State update/checkpoint
  -> safe event + heartbeat
```

业务提交与 checkpoint 之间 crash 会重放节点，但 `RunOperationService` 根据 operation ID 返回已提交 ref。Checkpoint 不能与所有 Domain Service 形成分布式事务，所以幂等边界是恢复正确性的核心。

### 188.6 Interrupt

执行 `interrupt()` 前的任何副作用都必须先完成 operation record，因为 LangGraph resume 会从该节点重新进入。Interrupt payload 只包含 ID、reason code 和 required permission，不含 Draft/Policy/Message 文本。Await-human 时 Worker 释放 lease，Turn active lock 按 Plan 02 语义保留；授权 resume 用同一 Run/thread。

### 188.7 Cancellation

节点、model 和 tool 前后都检查 cooperative cancellation，但不能强杀正在提交的 Domain transaction。若取消请求发生在事务中，先让事务明确 commit/rollback，再在安全边界记录 cancelled；恢复时根据 operation truth 决定是否已有业务结果。

## 第 189 章：Prompt Guardrails、旧图隔离与安全可观测性

### 189.1 Prompt 是版本化契约，不是权限边界

```python
class PromptContract(BaseModel):
    agent: AgentName
    contract_version: str
    output_schema_name: str
    system_template: str
    content_hash: str
```

Prompt Registry 只解析 Run-bound bundle，并校验 Agent、schema 和 content hash。请求不能选择 Prompt。系统指令、可信状态和 untrusted data 明确分区；Prompt 只列该 Agent 允许工具，要求结构化输出和简短 reason code，不请求 chain-of-thought。

真正的安全来自静态图、Tool Gateway、scope injection、Domain Service、状态机和 DB constraint。Prompt Injection 即使改变模型文本，也不能创建工具、改 tenant、跳过 Compliance、批准/导出或访问 Experience。

### 189.2 输出 Guardrail

严格 schema 禁止 reasoning/scratchpad/thought 字段，验证 domain refs scope、枚举、数量和 forbidden claims。模型输出无论来自文档、工具还是用户消息，都不能成为 permission 或 approval。

系统既不请求也不保存隐藏思维链。允许的是用户可见解释、结构化选择和简短 reason code；这些仍需 grounded references。

### 189.3 Legacy graph quarantine

旧 Celery workflow task 不再注册，旧 trigger/continue mutation 返回 retired response；活动代码不能 import/call `ComplaintGraphRunner` 或 `build_complaint_graph`。旧表和历史 GET 只能作为授权后的 metadata-only `legacy_reference`。

“先保留旧图作为 fallback”是错误方案：它会重新引入 raw state snapshot、直接 SQL、旧 retrieval、无 checkpoint 和越权降级。

### 189.4 安全 Run response

```python
class SafeAgentRunResponse(BaseModel):
    run_id: UUID
    turn_id: UUID
    case_id: UUID
    status: RunStatus
    current_node: AgentNodeId | None
    completed_nodes: tuple[AgentNodeId, ...]
    budget_status: Literal["available", "exhausted", "not_started"]
    gap_codes: tuple[str, ...]
    interrupt_ref: RuntimeInterruptRef | None
    latest_event_cursor: int
    configuration_bundle_hash: str
```

API/SSE 不返回 state snapshot、step input/output、tool arguments/result、Prompt、model output、source text、provider payload、hidden reasoning 或敏感 trace URL。跨 tenant/object scope 按 Plan 01 返回不泄漏存在性的结果。

### 189.5 Context/Tool/Model 调试方法

遇到 Agent 给出 gap，不要索要完整 Prompt dump。按引用调查：Run configuration hash → validated plan → context manifest refs/hash → tool invocation metadata/fingerprint → Retrieval Bundle/domain refs → model target/failure code → budget charges → checkpoint/event cursor。需要正文时必须通过有权业务读取路径临时查看，不能开启全局敏感日志。

## 第 190 章：Agent 评测、故障矩阵与 Plan 05 Gate

### 190.1 六 Agent 评测

数据集使用 synthetic 或 rights-cleared 内容，无客户 PII，按 Case/source group 隔离 tuning、locked holdout 和 hard-security。覆盖 initial analysis、revision、question、mixed Turn、manual edit、Facts full scan、policy conflict/no-answer、model failure 和 crash。

指标按 Agent 和整图分别计算：schema success、plan/edge accuracy、tool precision/recall/forbidden-call、Facts source/locator/coverage/conflict、Policy version/date/authority/gap、Q&A groundedness/citation/no-answer、Draft/Compliance contract、token/tool/node usage、latency/cost。Hard security 是逻辑与，不是平均分。

具体模型、每 Agent context/tool limit、token/call/node/wall-time budget 都由预注册候选实验决定。随机模型记录 pilot variance、重复 trial 和置信区间；人工高风险标签使用独立评分、分歧和 append-only adjudication。

### 190.2 Crash matrix

在每个 node 前后、model/tool 前后、Domain commit 后/checkpoint 前、interrupt 前、event/heartbeat 周围杀 Worker。恢复断言：

- 同一 `run_id/thread_id` 和 config snapshot；
- 已完成 operation 不重复 Evidence/Message/Bundle/Draft；
- 未提交模型/tool payload 消失；
- stale lease Worker 不能完成新 owner 的 Run；
- cancellation/Kill Switch/resource limit 到安全终态；
- safe SSE 只重放 reference-only event。

### 190.3 跨边界安全矩阵

至少验证六种 Context/输出/工具 allowlist、Facts full scan、Policy two Attempts、Q&A replan、Draft→Compliance/two repairs、Experience 权限、scope spoofing、Prompt Injection、primary/fallback/all-fail、每个预算维度、interrupt/resume、duplicate Celery delivery 和 legacy entry denial。

### 190.4 Plan 05 阶段验证命令

```powershell
python -m alembic -c apps/api/alembic.ini upgrade head
python -m pytest tests/agent_harness tests/agents tests/agent_graph -q
python -m pytest tests/integration/test_six_agent_harness.py tests/security/test_agent_capability_escalation.py -q
python -m pytest apps/worker/tests/integration/test_agent_graph_checkpoint_resume.py -q
python scripts/fault_injection/plan05_agent_matrix.py --crash-every-boundary --assert-recovery
python -m pytest tests/evaluation/agents -q
python -m ruff check packages/agent_harness packages/agent_graph packages/agents
python -m mypy packages/agent_harness packages/agent_graph packages/agents
npm --prefix apps/web run lint
npm --prefix apps/web run typecheck
```

Plan 05 的阶段报告还必须证明 Draft/Citation/Compliance capability inactive；最终 Plan 01～09 完成报告则证明它们由真实 Plan 06 服务提供并经 Plan 09 受控激活。这两个报告的时间点不同，不矛盾。

### 190.5 面试追问

1. 为什么六 Agent 不应拆成六个 Celery Task？
2. Supervisor 为什么不能生成任意图边？
3. `TrustedRunContext` 的字段由谁注入？
4. 为什么 State/Checkpoint 只能放引用？
5. 为什么一个 Run 中途不能读取新激活配置？
6. tenant budget 为什么只能收紧平台上限？
7. 模型调用前后的预算怎样避免并发超支？
8. schema correction 与业务冲突 retry 有什么不同？
9. Model Gateway all-fail 时为什么不能选未批准 fallback？
10. Context manifest 如何支持审计又不存正文？
11. Summary 为什么不能改变 Evidence status？
12. Tool arguments 为什么递归禁止 scope？
13. 宏观 Plan-and-Execute 与节点内 ReAct 如何共存？
14. Case Facts 为什么不能用 Top-K 替代首次扫描？
15. Q&A 遇到新事实缺口为什么不直接调用 Facts Agent？
16. Draft/Compliance disabled port 为什么不是 mock？
17. 为什么 checkpoint thread 使用 Run ID 而不是 Conversation ID？
18. Domain commit 后 checkpoint 前 crash 怎样恢复？
19. Prompt guardrail 为什么不能替代 Tool Gateway？
20. Plan 05 implemented-but-inactive 与最终受控启用如何同时成立？

### 190.6 单元 06 通过标准

必须能够从 Turn admission 画到固定图 finalize，指出 capability/config snapshot、budget、Context、Model/Tool Gateway、Domain operation、checkpoint、event 和 lease 的顺序；能逐个说明六 Agent 的输入、工具、输出和禁止能力；能演练 full Facts scan、Policy gap、Q&A replan、Draft repair、model fallback、budget exhaustion、interrupt 和 crash recovery；并能解释 Plan 05 阶段 Gate 与最终完成态的区别。

通过后进入 Plan 06：把 Draft/Citation/Compliance 从严格但关闭的 Port 变成不可变、可审计、可批准且受导出 Gate 保护的真实领域子系统。

## 第 191 章：学习单元 07 导航——Plan 06 从 Draft 到 Export

Plan 06 有 20 个 Task，目标是建立不可变、逐版本绑定的 Draft/Citation/Compliance/Approval/Export 子系统，并替换 Plan 05 的关闭端口。

```text
Draft proposal
  -> immutable Draft Version + Basis Snapshot
  -> complete Citation materialization/validation
  -> deterministic Compliance
  -> semantic Compliance
  -> passed / blocked / human review
  -> Case Handler submits exact version
  -> independent Compliance Reviewer approves exact version/hash/evaluation
  -> copy gate or async DOCX/PDF export
  -> eligibility rechecked before render, publish and download
```

### 191.1 20 个 Task 的纵切

| 纵切 | Task | 内容 |
|---|---:|---|
| 领域基础 | 1～4 | vocabulary/permission/gap、expand migration、canonical state、immutable Draft/Basis |
| 版本与验证 | 5～10 | section-preserving revision、human edit、Citation、deterministic/semantic Compliance、真实 ports |
| 人工治理 | 11～13 | typed review、业务四眼审批、依赖变化失效 |
| Export | 14～16 | eligibility/job/lease、DOCX/PDF renderer、copy/download/delivery gate |
| 接口与交付 | 17～20 | scoped APIs、legacy quarantine、Gold/evaluation、Plan 05/06 combined Gate |

### 191.2 七段开发模板

`complaint_response_v1` 使用稳定 section key：

```text
opening
complaint_summary
timeline
assessment
outcome
next_steps
closing
```

required/optional、显示顺序、heading label 和 renderer layout 都是版本化配置。模板措辞和最终激活需 UAT；已有 Draft 永远绑定创建时的 template version。

### 191.3 核心安全结论

- Draft 内容永不原地 UPDATE；Agent repair 和 human edit 都创建完整新版本；
- 改一个 section 也必须重新执行完整 Citation 和 Compliance；
- Citation 只能指向当前 Case 的 active Evidence 和 Draft 的精确 claim span；
- Experience 可影响风格，绝不能满足 fact/policy Citation；
- Critical、硬安全、policy gap、unsupported claim 和 stale basis 不可豁免；
- 未通过并获当前有效批准的 Draft 不能复制、下载或导出；
- V1 只产生 DOCX/PDF，不自动发送。

## 第 192 章：Draft 状态、Canonical Content 与 Basis Snapshot

### 192.1 状态机

```python
class DraftLifecycleStatus(StrEnum):
    GENERATED = "generated"
    VALIDATING = "validating"
    REQUIRES_HUMAN_REVIEW = "requires_human_review"
    PASSED = "passed"
    APPROVAL_PENDING = "approval_pending"
    APPROVED = "approved"
    BLOCKED = "blocked"
    SUPERSEDED = "superseded"
```

合法主路径是 `generated -> validating -> passed/requires_human_review/blocked`，passed 可提交为 approval pending，随后 approved/rejected-returned；任何新版本都会使旧 active version superseded。Export 是独立 Job/Artifact 状态，不是 Draft 状态。

直接 generated→approved、blocked→approved、旧版本重新 current 都应被 pure state machine 拒绝。状态变化通过 append-only event 加 CAS current projection 表达，不能只覆盖一个 `status` 字段。

### 192.2 Canonicalization

```python
def canonicalize_draft(
    *, template_key: str,
    template_version: int,
    sections: Sequence[CanonicalDraftSection],
) -> CanonicalDraftDocument: ...
```

纯函数统一 UTF-8/Unicode normalization、line ending、尾部空白和固定 section order，校验重复/缺失 required section，产生 section hash 与整体 `content_hash`。它不得改写语义文本，也不依赖数据库、模型、时钟、locale 或网络。

审批、Citation、Diff、Artifact 和下载都绑定同一 canonical hash，避免“UI 看见的文本”和“审批的字节”不一致。

### 192.3 Basis Snapshot

每个 Draft Version 捕获不可变依据：Case AI-relevant version、fact Evidence IDs/version/hash、policy Evidence IDs/version/hash、policy applicability signature、template/config refs 和 snapshot hash。

```python
await basis_service.capture(
    actor=actor,
    trusted_context=context,
    fact_evidence_ids=proposal.fact_refs,
    policy_evidence_ids=proposal.policy_refs,
    policy_applicability_signature=signature,
    operation_id=operation_id,
)
```

服务从可信 context 取得 tenant/Case/Run，逐项通过 Evidence Service 验证 active/current/role/scope。Experience ref 不能进入 basis 的 Citation 集合。

### 192.4 Freshness

`assert_fresh()` 比较 current Case version、Evidence lifecycle/version/hash、Policy applicability/current status 和其他依赖。Freshness 是批准、copy、export、publish、download 时的重复 Gate，不是 Draft 创建时的一次性证明。

### 192.5 并发版本分配

DraftService 锁定 Case 的 Draft sequence/aggregate row，单调分配 version number，并在同一事务写完整 sections、basis、Draft row、initial state event 和 operation result。并发两个 proposal 得到不同版本或稳定冲突，不能同号覆盖。

## 第 193 章：Section-preserving Revision 与 Human Edit

### 193.1 preserved section 由代码复制

修订 proposal 把 sections 划分为 affected 和 preserved。DraftService 校验分区完整且无交叠，affected 使用新文本，preserved 必须从 base version 的 canonical stored row 精确复制。

```text
base v3
  opening hash A       preserved -> v4 hash A
  timeline hash B      affected  -> v4 hash B2
  outcome hash C       affected  -> v4 hash C2
  closing hash D       preserved -> v4 hash D
```

模型不能重新生成 preserved section，即使内容“看起来相同”。这样可以减少无意漂移，并让 Diff、Citation 重建和审批失效可解释。

### 193.2 Deterministic Diff

Diff Service 从两版 canonical sections 产生稳定 `added/removed/modified/unchanged`、base/target hash 和文本操作。它不让模型总结变化，也不输出隐藏 reasoning。跨 tenant/Case 比较在 Repository query 层拒绝。

### 193.3 Human edit 仍是新版本

Reviewer/Case Handler 保存编辑时提交完整七段 DTO 和 expected base hash。服务创建 `origin=human_edited` 的完整新版本，状态为 `validating`，并通过 Plan 02 创建新 Turn/Run 进入 citation-analysis 模式。

在这个模式中 Draft Agent 只能提出 Citation intents；返回的 section text 必须逐字节等于已存 human version。任何模型重写都被拒绝。Citation 附着到同一版本，不再创建一个内容重复的 Agent Draft。

### 193.4 为什么不能 approve-with-edits

编辑改变了 content hash，也可能改变 claim span、Evidence dependency、policy wording 和 Compliance 风险。因此旧 Citation/evaluation/submission/approval 全部不能沿用。正确流程是新版本 → 完整 Citation → 完整 Compliance → 重新提交 → 独立审批。

### 193.5 No-op 与幂等

相同 operation ID 重放返回原版本；若内容 canonical hash 与 base 相同且命令语义允许 no-op，服务返回稳定结果而不是制造空版本。不同 operation ID 的相同文本是否创建版本由明确领域规则决定，不能靠字符串偶然去重。

## 第 194 章：完整 Citation 与确定性 Compliance

### 194.1 Citation 精确绑定

每条 Citation 至少绑定：

```text
draft_version_id
section_id/section_key
claim start/end or exact claim span hash
Evidence item ID/version/hash
CitationRole = fact | policy
source locator/version
validation result
```

Citation Service 从已存 canonical Draft 重新定位 claim span，验证 Evidence 属于同 tenant/Case、active、类型匹配、locator 完整且不是 Experience。模型不能传 trusted scope 或直接写 Citation row。

### 194.2 Citation completeness

系统先确定需要支持的事实/政策 claim，再验证每个 mandatory claim 至少有满足角色和质量要求的 Citation。一个 citation 指向段落不代表段内所有 claim 都获支持；`citation_count > 0` 更不代表 complete。

`unsupported_claim`、missing mandatory Citation、stale Evidence、wrong role/scope 都是确定性 Finding，并阻止 passed。

### 194.3 确定性检查先运行

典型 rules：

- Citation completeness 与 source/current hash；
- Basis freshness；
- unresolved Evidence conflict；
- unresolved policy gap/regulatory conflict；
- prohibited commitment/remedy；
- high-materiality unverified certainty；
- required section/mandatory wording/config；
- Experience 被误用为 Evidence/Policy Citation；
- cross-tenant/Case dependency。

输出 `DeterministicComplianceResult`，包含 ruleset version、finding refs、result hash 和 `hard_blocked`。

### 194.4 Severity floor

模型语义检查可以发现更多风险或提高 severity，但不能把 deterministic HIGH/CRITICAL 降为 MEDIUM，也不能把 hard block 改为 reviewable。

```python
effective_severity = max(
    deterministic_floor,
    semantic_proposed_severity,
    configured_rule_floor,
)
```

这里的 `max` 使用显式 severity order，而不是字符串排序。Critical/硬安全和未解决监管冲突不接受 human disposition。

### 194.5 每次变化完整重验

“只改 timeline”可以只让模型生成 affected section，但 Citation/Compliance 必须对完整 vNext 重跑。因为 preserved section 的依赖可能已撤回，跨段落一致性可能改变，模板/config 也可能更新。Partial validation 是错误优化。

## 第 195 章：Semantic Finding、Repair 与真实 Plan 06 Ports

### 195.1 Semantic Compliance 的输入

Compliance Agent 接收完整 Draft bundle refs、Citation set、deterministic result 和当前 Run 已使用 Experience refs。Context Builder 临时 hydrate 必要正文，并保持 untrusted data 标记。Agent 只提出 semantic findings，不决定最终 Compliance status。

### 195.2 Finding 是不可变记录

Finding 记录 code、severity、deterministic floor、hard/reviewable、draft/evaluation version、affected span/ref、model/config fingerprint 和 lifecycle。Human disposition 是单独 append-only 对象，不覆盖原 Finding。

可 review 风险可以被有权限 Reviewer 以明确理由接受；hard Finding 不允许 disposition。`EffectiveComplianceResult` 由代码组合 deterministic、semantic 和有效 dispositions，得到 blocking/warning/accepted refs。

### 195.3 Repair 最多两轮

真实 DraftDomainPort 和 ComplianceDomainPort 替换 Plan 05 disabled adapters：

```text
Draft v1 -> full Compliance blocked repairable
  -> repair v2 -> full Compliance blocked repairable
  -> repair v3 -> full Compliance result
  -> 若仍未解决：await human / blocked
```

repair counter 在 reference-only State 和确定性 budget 中受限，第三次被拒绝。每次 repair 都是完整新 Draft Version，不覆盖旧内容。

### 195.4 Capability 激活

Plan 06 完成 migration、真实 ports、Citation/Compliance tests、Draft Gold report 和 combined E2E 后，可以满足 Plan 05 的 Draft/Citation/Compliance capability dependency；但最终开发受控启用仍由 Plan 09 绑定全部证据。任何缺项都保持 fail closed。

## 第 196 章：Typed Review 与业务四眼审批

### 196.1 Review Task 类型

```python
class DraftReviewTaskType(StrEnum):
    FACT_CONFLICT = "fact_conflict"
    POLICY_GAP = "policy_gap"
    REVIEWABLE_FINDING = "reviewable_finding"
    FINAL_APPROVAL = "final_approval"
```

Review task 绑定 exact Draft/evaluation/finding/basis refs、required permission、assignee/scope、state version 和 interrupt ref。Resolution 是 typed command，而不是一个万能 `action` 字符串或 mutable `edited_draft` 字段。

### 196.2 Same-Run interrupt/resume

需要人类输入时，Plan 02 在同一 Run 创建 interrupt，Worker 释放，Turn 保持 active。授权用户解决 task 后，服务原子写 resolution/domain changes/event/audit，并用 `Command(resume=...)` 恢复同一 `thread_id=run_id`。Resume payload 只有 refs/reason，不含正文。

### 196.3 Draft 四眼不是通用平台审批

业务含义是：

1. 有 Case scope 的 Case Handler 提交 exact passed Draft Version；
2. 不同自然人的、已分配 Case scope 的 Compliance Reviewer 审批 exact `draft_version_id + content_hash + compliance_evaluation_id`。

它不复用 Plan 01 通用管理对象的 FourEyesApprovalService 来伪造业务语义。Draft approval 有自己的 submission/decision、freshness、Finding 和作者独立性规则。

### 196.4 独立性

最终 approver 必须不同于 submitter，也不同于 human content author。若 Compliance Reviewer 编辑了 Draft，则需要另一名 Reviewer 批准。多个角色、两个 session 或 Service Account 都不能绕过同一 `user_id`/自然人独立性。

Reviewable Finding disposition 和最终 approval 可由同一 Reviewer 执行，但该人仍须独立于 submitter/author，且 disposition 与 approval 分开保存、分别校验。

### 196.5 审批时重验

Approval Service 锁定 submission/Draft aggregate，检查 current exact version/hash、effective Compliance passed、无 blockers、basis fresh、Citation complete、actor permission/scope/independence、Kill Switch 和 expected state version。随后在同一事务追加 decision/state event/audit。

## 第 197 章：Approval Invalidation 与依赖影响

### 197.1 历史决策不删除

新 Draft、human edit、Agent repair、Evidence supersede/withdraw、Case AI-relevant version 变化、Policy withdrawal/新 applicability conflict、Experience withdrawal（Plan 07）都可能使批准失效。

Invalidation Service 通过 exact basis/Citation/used-experience refs 找受影响 Draft，追加 idempotent invalidation 并 CAS 更新 current projection。历史 approval decision 仍保留，不能修改成 rejected 冒充当时没有批准。

### 197.2 依赖图而不是全文扫描

```text
Evidence item/version -> Citations/Basis -> Draft Versions -> Approval/Artifacts
Policy version        -> Policy Citations/Basis -> Draft Versions
Experience version    -> usage refs -> Draft Versions
```

影响分析使用结构化引用和版本/hash，不能扫描 Draft 文本猜“可能提到了这条政策”。结构化依赖既准确又可审计。

### 197.3 TOCTOU

批准后、export request 前可能发生 invalidation；request 后、render 前也可能；render 后、publish 前仍可能；artifact 已存在、download 时还可能。每个敏感动作必须重新检查 current approval/freshness，而不是信任旧 eligibility proof 永远有效。

### 197.4 无影响事件

未被引用的 Evidence 改变不应失效所有 Draft。重复 dependency event 使用 operation ID 唯一约束不重复写 invalidation。若 invalidation 事务失败，源状态变化的事务/Outbox 必须保证可重投影响任务，不能静默漏掉。

## 第 198 章：Export Job、Renderer、Copy 与 Download Gate

### 198.1 Eligibility Proof

Export 要同时证明：actor 有 Case scope 与 `draft.export`、exact current Draft/hash、Compliance passed、零有效 blockers、Citation complete、basis fresh、independent approval current、格式允许、Kill Switch 未阻断。

Permission 只是必要条件，不是资格。System Administrator 即使有系统权限也没有 Draft body/export 权；旧 approved version 也不能导出。

### 198.2 Job 与 Outbox

API 事务原子创建 export job、eligibility proof ref、Audit、`export_queued` SSE event 和 Outbox。Dispatcher 只发送 `export_job_id` 到专用队列；Worker 从 PostgreSQL 加载可信 Job/Draft。

```text
Outbox delivered != export completed
Celery SUCCESS   != artifact published
export_jobs + artifacts are business truth
```

Worker 使用 conditional claim、lease token、heartbeat、attempt、bounded retry 和 watchdog。重复 client request/dispatch 由稳定 key 返回同一 Job。

### 198.3 三次重验

Worker claim 后、render 前重验 eligibility；生成 bytes 后、artifact publish transaction 前再验；download/copy 时再次验。若 render 期间批准失效，临时对象不可成为 publishable artifact。

### 198.4 DOCX/PDF Renderer

Canonical Draft + Citation display DTO 经 `python-docx` 生成 DOCX；PDF 只能由已评测、锁定 digest、无网络的 headless-office Provider 从 canonical DOCX 转换。Renderer 没有数据库凭证和任意对象存储权限。

测试检查 section/heading/order、footnote/endnote、language metadata、无 macro/external relationship/remote image、规范化 package metadata、font manifest、PDF text/order/page、timeout 和 checksum。具体 image、fonts、layout/SLO 由依赖评测和 UAT 决定，不能用 `latest`。

### 198.5 Artifact

Artifact 使用 opaque object key、immutable bytes、checksum、size、renderer/config/font version 和 exact Draft/hash。上传成功但 DB commit 前 crash 时，watchdog/cleanup 依据 operation identity 对账；重放复用已提交 artifact 或清理 orphan，不发布两个对象。

### 198.6 Copy Gate

普通授权用户可查看未批准 Draft 用于工作，但 UI/API capability 返回 `can_copy=false/can_download=false/can_export=false`。显式 copy endpoint 重新验资格并返回一次受控 plaintext payload 与 audit receipt。

这不能阻止截图、手抄、开发者工具或 OS capture，系统不虚假宣称 DRM；它真实控制应用提供的 copy 命令、下载和导出能力。

### 198.7 Download Gate

下载不返回 raw bucket key 或不可撤销 presigned URL。应用创建短期、只保存 hash 的 grant；每次 stream/range request 都重验 actor、tenant/Case、`export.read`、artifact checksum 和 approval freshness，然后由应用流式返回。

### 198.8 Delivery disabled

`DisabledDeliveryProvider` 永远返回/抛出 `DELIVERY_NOT_CONFIGURED`。V1 无邮件、CRM、支付或投诉平台发送，也没有能声称 delivered 的 Celery Task。

## 第 199 章：API、评测、故障矩阵与 Plan 06 Gate

### 199.1 Scoped API

API 按 Case/Draft 资源组织读取版本、Diff、Citation/evaluation/findings、review task、submit/approve、copy、export job/artifact/download。Router 只做 DTO/依赖注入；权限、状态、freshness、independence 和 idempotency 在 Domain Service。

旧 citations、temporary draft ID、mutable `ReviewTask.edited_draft/action`、Case AI snapshot 和旧 review action 只读隔离为 `legacy_reference`；旧 graph write path 不进入活动路径。

### 199.2 Draft/Compliance Gold Set

Plan 06 生产版本化 Draft/Compliance Gold Set 与语义质量报告。覆盖 facts/policy grounding、Citation span/source/version、section preservation、tone/clarity、unsupported claim、policy gap、regulatory conflict、severity floor、correct no-answer/human review 和 adversarial content。

按 Case/source/version 分组隔离 tuning/locked holdout/hard-security，随机模型重复 trial/区间，人工标签独立评分与追加裁决。Plan 09 验证报告 hash 并结合角色 UAT，不从一次 E2E 测试反推质量阈值。

### 199.3 故障实验

- Domain commit 后 checkpoint 前 crash：同 operation ref 恢复，不重复 Draft/Citation；
- human edit 模型试图改字：拒绝并保留存储版本；
- Citation 指向 Experience/wrong tenant/stale Evidence：hard fail；
- semantic model 降低 deterministic severity：取 floor；
- 同人 submit/approve 或 author/approve：拒绝；
- approval 后 Evidence/Policy/Experience 失效：追加 invalidation；
- duplicate export dispatch、lease expiry、stale Worker：只一个有效 artifact；
- render 期间 approval invalid：不 publish；
- grant 后 approval invalid：stream 时拒绝；
- delivery 请求：稳定 not configured。

### 199.4 验证命令

```powershell
python -m alembic -c apps/api/alembic.ini upgrade head
python -m pytest apps/api/tests/drafts apps/api/tests/citations apps/api/tests/compliance -q
python -m pytest apps/api/tests/approvals apps/api/tests/exports apps/worker/tests/export -q
python -m pytest tests/rendering tests/integration/test_draft_compliance_pipeline.py -q
python -m pytest tests/security/test_draft_export_gates.py tests/e2e/test_draft_approval_export.py -q
python -m pytest tests/evaluation/draft_compliance -q
python scripts/fault_injection/plan06_export_matrix.py --assert-recovery
python -m ruff check apps packages tests
python -m mypy apps packages
npm --prefix apps/web run typecheck
```

必须同时记录 renderer image digest、font/config、Gold report/protocol/dataset/config hashes、capability snapshot 和真实 exit code。Fake renderer、model-as-judge 单分数或 skipped export integration 不足以通过。

### 199.5 面试追问

1. 为什么 Draft content hash 要基于 canonical sections？
2. Draft state 与 Export Job state 为什么分开？
3. Basis Snapshot 保存什么，怎样判断 stale？
4. preserved section 为什么由代码复制？
5. human edit 为什么要新 Turn/Run 却不创建第二份相同 Draft？
6. Citation 为什么必须绑定 claim span 与 Evidence version？
7. Experience 为什么不能成为 Citation？
8. deterministic Compliance 为什么先于 semantic check？
9. 模型为什么只能提高不能降低 severity？
10. 为什么改一段也要完整重验？
11. review task 与 interrupt 如何关联？
12. Draft 四眼为什么不能复用通用平台审批语义？
13. Reviewer 编辑后谁能批准？
14. Approval invalidation 为什么保留原 decision？
15. 依赖影响为什么不扫描全文？
16. Export 为什么在多个时间点重验 eligibility？
17. Outbox delivered 为什么不等于 artifact ready？
18. 为什么 PDF 从 canonical DOCX 转换？
19. 为什么不返回 presigned URL？
20. 应用 copy gate 能控制什么、不能控制什么？

### 199.6 单元 07 通过标准

必须能从 Agent proposal 追到 immutable Draft、Basis、Citation、deterministic/semantic Compliance、review interrupt、independent approval、invalidation、export lease、renderer、artifact 和 authenticated download；能指出每个 exact version/hash、事务、operation ID 与重复重验点；并能证明未批准内容在应用内不能复制、下载或导出。

通过后进入 Plan 07：只把经过去标识化、隐私审核和知识发布双审的租户内 Experience 作为非权威工具开放给 Q&A/Draft，并把撤回影响接入这里的 approval invalidation。
