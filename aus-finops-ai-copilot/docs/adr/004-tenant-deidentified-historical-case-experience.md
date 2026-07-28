# ADR 004 — 同租户脱敏历史案例经验检索

**Date:** 2026-07-27
**Status:** Accepted

## Context

目标系统需要让金融机构内部投诉处理人员在处理当前 Case 时，按需参考同一租户过去的处理经验。旧系统把 `historical_case` 当作普通知识库文档，并通过租户级通用 chunk 检索，无法证明来源、隐私处理、批准状态、撤回状态或非权威语义，也容易与当前附件和政策检索混淆。

原目标规范禁止第一版跨 Case 检索。用户现已明确修改该产品边界：允许同租户内使用经过结构化、去标识化、重新识别风险检查和双人批准的历史经验，但禁止原始 Case 检索、跨租户访问、模型训练和不透明长期记忆。

## Options Considered

1. **独立 Historical Case Experience 领域子系统**
   使用不可变经验版本、隐私评估、双人审批、生命周期事件、独立索引和使用记录；Agent 经 Tool Gateway 调用 Experience Service。

2. **扩展旧 Document/Retrieval 模块**
   继续使用 `historical_case` 文档类型和通用 chunks，通过额外字段控制状态与权限。

3. **写入 LangGraph Store 作为跨 Case 语义记忆**
   使用租户命名空间让 Agent 从长期向量记忆中读取历史信息。

## Decision

采用选项 1：建立独立 Historical Case Experience 领域子系统。

开发环境中 Experience Service 和 Tool Gateway 是同一后端代码库内的模块边界，不拆成网络微服务，不引入 MCP。未来部署拓扑可以变化，但领域和安全语义不得改变。

## Decision Details

- 统一业务名称为“脱敏案例经验记录”。
- 只处理已关闭、最终 Draft 已通过 Compliance 并经人工批准的 Case。
- 系统自动创建候选记录，但发布前必须由 Compliance Reviewer 完成隐私审核，再由不同用户身份的 Knowledge Manager 完成知识发布。
- 经验记录只保存结构化经验，不索引原始附件、原始消息或完整 Draft。
- 标识使用 Case 内局部假名；不同 Case 不建立稳定客户关联。
- 精确金额、日期、地点、年龄等准标识符默认泛化。
- 无法在保留业务意义的同时降低重新识别风险的 Case 不得发布。
- 租户功能默认关闭，由两名不同 System Administrator 完成高敏启用。
- Case Q&A 和 Draft Agent 可按需检索；Compliance Agent 只能读取当前 Run 已使用项；Case Facts 和 Policy Agent 禁止访问。
- 经验是非权威内部参考，不写入当前 Evidence Ledger，不满足事实或政策 Citation，不进入对外 Draft。
- 经验的发布、暂停、撤回、过期和 supersede 由 Experience Service 的确定性状态机执行。
- Tool Gateway 注入可信 tenant/case/run/actor，执行 Agent allowlist、schema、预算、输出和审计检查。
- PostgreSQL 保存业务状态、权威 Chunk、`search_index_jobs` 和 Transactional Outbox；经批准的检索投影写入 ADR 005 定义的 Milvus `tenant_experience_chunks`。
- Celery/Redis 只负责投递；专用 Index Worker 使用幂等键、lease、heartbeat、确定性主键、upsert、Strong 回读和对账。
- 撤回时先从 PostgreSQL 业务状态立即禁止检索，再异步清理 Milvus entity 和缓存。
- 旧 `historical_case` 标记为 `legacy_reference/quarantined`，从活动检索移除；只有重新验证来源并走完新流程后才能发布新版本。

## Rationale

- **隐私可证明**：每个发布版本都有来源快照、处理配置、隐私评估和人工决定。
- **权威等级清晰**：经验、当前 Evidence 和政策处于不同领域与检索域。
- **可撤回**：业务状态先行失效，物理索引随后清理，不依赖向量库恰好同步。
- **职责分离**：隐私审核和知识发布由不同角色、不同用户完成。
- **Agent 最小权限**：禁止 Facts/Policy 污染，并限制 Compliance 为本 Run 只读。
- **可审计**：能够追踪哪个 Run 使用了哪个不可变经验版本及其影响。
- **可重建**：向量索引是派生数据，PostgreSQL 领域状态才是业务真相。
- **不依赖模型记忆**：避免使用难以查看、删除、过期和解释的跨 Case Store。

## Consequences

- 需要新增领域表、Service、后台任务、审批 UI、独立检索域和专项评测。
- 发布延迟高于直接索引旧文档，但这是必要的隐私和治理成本。
- 某些高风险或罕见 Case 将无法进入经验库。
- 历史政策只能作为当时背景，当前 Case 仍必须重新检索现行政策。
- 具体隐私检测、泛化、检索和容量参数必须通过版本化评测确定。
- 未来若要开放全库人工浏览、跨租户基准、稳定客户关联或模型训练，必须新增设计和用户批准，不能视为本 ADR 的自然扩展。

## Required Regression Protection

- 跨租户经验访问始终拒绝；
- 原始和未批准历史 Case 不可检索；
- Facts/Policy Agent 无法调用经验工具；
- 同一用户不能完成隐私审核和知识发布；
- 经验内容变化使旧审批失效；
- suspended/withdrawn 版本立即不返回；
- 经验不能满足当前事实或政策 Citation；
- 撤回经验使受影响 Draft 的旧审批失效；
- 重复投递和 Worker crash 不产生重复活动版本或索引；
- 隐私 Critical 和高重新识别风险阻止发布。
