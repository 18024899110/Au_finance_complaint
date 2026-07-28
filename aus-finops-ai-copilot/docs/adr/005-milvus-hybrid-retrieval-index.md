# ADR 005 — Milvus 混合检索索引与 PostgreSQL 业务真相分离

**Date:** 2026-07-28
**Status:** Accepted
**Supersedes:** ADR 003 — PostgreSQL + pgvector for Unified Relational and Vector Storage

## Context

旧系统把关系数据、权威 Chunk 和向量检索统一放在 PostgreSQL + pgvector，并用
`pg_trgm` 和应用层 RRF 实现早期混合检索。目标 Agentic RAG 需要四个严格分离的检索域、
Dense + BM25 Sparse 混合召回、可版本切换的索引、独立故障恢复和可重复检索评测。

用户明确选择 Milvus，要求它成为目标系统唯一活动检索数据库，同时不让向量数据库承担
Evidence、审批、状态机或来源版本等业务真相。当前阶段只升级开发环境；未来生产部署在
新环境中另行设计。

## Options Considered

1. **继续使用 PostgreSQL + pgvector**
   保持单数据库，沿用 `pg_trgm` 和应用层融合。

2. **PostgreSQL 业务真相 + Milvus 独立检索索引**
   PostgreSQL 保存权威文本、状态和关系；Milvus 保存可重建检索投影、Dense/Sparse
   Vector，并执行第一阶段 RRF。

3. **把权威 Chunk 和业务状态全部迁入 Milvus**
   让 Milvus 同时承担检索与主要内容存储。

## Decision

采用选项 2：PostgreSQL 保持业务真相，Milvus 成为唯一活动检索数据库。

- S3/MinIO 保存原始业务文件；
- PostgreSQL 保存权威解析正文、Child/Parent Chunk、关系、状态、来源版本、Evidence、
  Draft、审批、Retrieval Bundle、`search_index_jobs` 和 Transactional Outbox；
- Milvus 保存 Child 的 `search_text` 副本、Dense Vector、BM25 Sparse Vector 和最小
  过滤字段；
- Milvus 完成 Dense HNSW、内置 BM25 Sparse 和原生 RRF；
- 外部 Cross-Encoder 完成第二阶段重排；
- Milvus 候选经过 PostgreSQL 最终验证后才能进入 Context Builder。

ADR 003 保留为历史记录，但不再代表目标架构。

## Collection Decision

使用四个稳定逻辑 Alias：

```text
case_attachment_chunks
tenant_policy_chunks
official_policy_chunks
tenant_experience_chunks
```

前三个租户数据 Collection 使用 `tenant_id` Partition Key；当前 Case 附件还必须强制
`case_id`。官方政策是受控共享 Collection，按 authority、jurisdiction、批准状态、
版本和有效日期过滤。

Collection 使用显式 schema 并关闭 dynamic field。公共字段包括确定性 `entity_id`、
Child/Parent/Source 引用、`search_text`、Dense/Sparse Vector、`content_hash`、配置
版本、`index_visibility=staged/searchable/retired` 和索引时间。领域 Collection 只增加
检索预过滤所需的最小标量字段。

逻辑 Alias 指向版本化物理 Collection，例如：

```text
case_attachment_chunks -> case_attachment_chunks_v1
```

schema、embedding 模型或向量维度变化时构建新物理版本；完整对账、Gold Set 和安全回归
通过后切换 Alias。不同 embedding 配置不得混入同一个物理 Collection。

## Read Path

```text
Agent Node
  -> Tool Gateway（注入可信 tenant/case/run/actor）
  -> Retrieval Service
  -> Milvus Dense + BM25 + RRF
  -> PostgreSQL tenant/case/status/version/hash/date 最终验证
  -> PostgreSQL Parent/邻居扩展
  -> Cross-Encoder
  -> Context Builder
  -> LLM
```

Milvus 只返回候选 ID、分数和必要标量。Agent 不直接使用 Milvus `search_text`。
LangGraph Run State 只保存 Retrieval Bundle ID、Chunk 引用、配置版本和流程状态；本次
LLM 调用所需的 PostgreSQL 权威正文由 Context Builder 临时装入。

## Write Path and Idempotency

创建或更新可检索 Child 时，同一 PostgreSQL SQL 事务写入：

1. 权威 Chunk/Source Version；
2. `search_index_jobs`；
3. Outbox Event。

Outbox 跟踪事件投递，`search_index_jobs` 跟踪实际索引工作，两者不合并。Dispatcher
向 Celery 只发送 `job_id`。专用 Index Worker 从 PostgreSQL 加载可信任务，使用唯一
idempotency key、lease、heartbeat、有限重试、确定性 `entity_id` 和 Milvus `upsert`。

任务支持 upsert、delete、source reindex/reconcile 和 collection rebuild。重复投递、
Worker crash 或 Dispatcher 发送后崩溃不能创建重复 Milvus 实体。

## Consistency and Readiness

第一版四个 Collection 使用 Strong 一致性。Index Worker upsert 后按主键 Strong 回读，
核对 Chunk、Source Version、content hash 和 embedding config。

附件只有在全部权威 Child 的 Index Job 完成，并通过 count/version/hash 来源级对账后，
才能进入 `ready`/`ready_with_warning`。Milvus 整体故障通过独立 Collection 健康门禁
阻止相关工作流，不批量篡改历史附件状态。

## Update, Withdrawal, and Recovery

- 普通更新：新版本先以 staged 索引和验证，再设为 searchable 并 Strong 回读，随后
  切换 PostgreSQL 当前版本，旧版本异步 retired/delete；
- 暂停/撤回：PostgreSQL 状态立即阻止使用，Milvus DELETE 只负责异步清理；
- 必需检索域不可用：安全阻断，不回退 pgvector，不允许 LLM 猜测；
- 历史经验域不可用：明确降级，核心流程可以继续；
- Collection 损坏：从 PostgreSQL 构建新物理版本，对账和评测通过后切换 Alias。

Milvus 是可重建副本。即使没有 Milvus 备份，也必须能从 PostgreSQL 重建；未来生产可以
使用 Milvus 备份缩短恢复时间，但不能把它变成唯一恢复来源。

## Service Identities and Development Deployment

Milvus 使用三个独立 Service Account 和 RBAC Role：

- `svc_retrieval_service` → `milvus_retrieval_reader`：Search + Query；
- `svc_search_index_worker` → `milvus_index_writer`：Upsert + Delete + Query，无 Search；
- `svc_milvus_collection_admin` → `milvus_admin`：Collection/Index/Alias 管理。

Index Writer 的 Query 只用于按确定性主键执行 Strong 回读；代码 Provider 只暴露
`get_by_entity_ids()`，不暴露任意标量 Query 或向量 Search。权限限制到受管物理
Collection。账号、Role 和运行 Worker 是三个不同概念。

Agent、前端、Dispatcher 和普通 Ingestion Worker没有 Milvus 凭证。开发环境使用
Milvus Standalone Docker Compose，包括 `milvus-standalone`、`milvus-etcd` 和独立
`milvus-minio`。Milvus 内部 MinIO 不与保存业务附件的 application MinIO 共用服务或
volume。服务只暴露必要的 localhost/私有网络入口，镜像固定经验证版本，不使用
`latest`。

未来新生产环境可以把 Provider 后端替换为 Milvus Cluster，但 Cluster 容量、备份、
升级、网络和灾难恢复拓扑不属于当前 ADR 的已批准范围。

## Evaluation and Migration

Milvus 技术路线固定，但具体 embedding、维度、chunk/overlap、Dense/BM25 Top-K、
HNSW/BM25 参数、RRF `k`、Cross-Encoder、batch、并发和 timeout 通过版本化 Gold Set、
容量测试、安全测试和 UAT 决定。

迁移期保留 pgvector 为只读 baseline。旧 Provider 与 Milvus Provider针对同一固定
数据集和查询集独立运行，不能混合候选。Milvus 通过安全、质量、版本/日期、no-answer、
延迟和成本门禁后成为唯一活动 Provider；之后退役 pgvector 向量写入、HNSW、embedding
列和旧 `pg_trgm` 活动检索。

## Rationale

- **专业检索能力**：Milvus 原生承载 Dense、BM25 Sparse 和 RRF；
- **业务边界清晰**：关系状态、Evidence 和审批仍由 PostgreSQL 确定；
- **可版本切换**：物理 Collection + Alias 支持评测、回滚和独立升级；
- **幂等可靠**：Outbox、Index Job、lease 和确定性 upsert 处理至少一次投递；
- **即时撤回**：PostgreSQL 最终验证不依赖 Milvus 删除速度；
- **可重建**：检索索引损坏不破坏原始文件和领域真相；
- **可评测迁移**：旧 pgvector baseline 与 Milvus 可以在开发环境做同集对照。

## Consequences

- 开发环境新增 Milvus、etcd、Milvus 内部 MinIO、Index Worker 和运维检查；
- 关系状态与检索副本之间存在最终同步链路，必须实现 Outbox、幂等、回读和对账；
- Strong 一致性和 PostgreSQL hydration 增加延迟，后续只能基于评测调整；
- Milvus 不可用会阻止依赖权威检索的流程，需要明确健康门禁和恢复 Runbook；
- 旧 pgvector 代码、migration 和文档必须分阶段退役，不能一次删除而失去 baseline；
- 具体模型、参数、资源和生产拓扑仍需证据，不在本 ADR 中写死。

## Required Regression Protection

- 跨租户、错误 Case 和未授权 Collection 查询被拒绝；
- 未批准、过期、撤回、excluded 或 superseded 候选最终不返回；
- Milvus 文本不能绕过 PostgreSQL 验证直接进入 Agent Context；
- 重复 Index Job/Celery 投递不创建重复实体；
- upsert 回读或来源级对账失败时附件不能 ready；
- 必需 Collection 不可用时安全阻断，经验 Collection 只允许显式降级；
- Alias 在对账、Gold Set 和硬安全测试通过前不能切换；
- pgvector baseline 与 Milvus 评测不混合候选；
- 日志、metrics 和 trace 不记录正文、向量、完整查询或不必要 PII。
