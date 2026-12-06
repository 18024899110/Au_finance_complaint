# AUS FinOps AI Copilot Agentic RAG 总实施路线图

> **执行约束：** 本文及其九份子计划全部经用户确认后，实施阶段必须使用
> `superpowers:executing-plans` 分批执行并在检查点停下复核。只有用户明确要求并批准
> 使用子代理时，才可改用 `superpowers:subagent-driven-development`。计划获批前不得
> 开始整套 Agentic RAG 改造。

**日期：** 2026-07-27

**最后修订：** 2026-07-31

**状态：** 九份逐文件计划及最终跨计划一致性审查已完成，等待用户最终实施批准

**设计基线：**
`docs/superpowers/specs/2026-07-26-au-finance-complaint-agentic-rag-design.md`

**关联 ADR：**

- `aus-finops-ai-copilot/docs/adr/004-tenant-deidentified-historical-case-experience.md`
- `aus-finops-ai-copilot/docs/adr/005-milvus-hybrid-retrieval-index.md`

## Goal

在当前开发环境中，把现有单次投诉分析工作流分阶段升级为 Case 级、可持续对话、
可审计、可恢复、严格租户隔离的六 Agent Agentic RAG Copilot。当前阶段只完成开发环境
代码、schema、测试、评测与本地运行能力；未来新生产环境的安装、生产数据迁移、流量切换
和回滚拓扑另行设计、批准和彩排。

## Architecture

目标链路为：

```text
Web
  → FastAPI（认证、非线性多角色 RBAC、tenant/resource scope、状态机）
  → PostgreSQL（领域真相、Run、审计、Transactional Outbox）
  → Outbox Dispatcher
  → Redis/Celery（至少一次投递）
  → 分池 Worker
  → LangGraph（单 Run checkpoint 恢复）
  → Harness（Context Builder、Tool Gateway、Model Gateway、预算、Guardrails）
  → Domain Service / Provider
  → Retrieval Service
  → Milvus（Dense HNSW + BM25 Sparse + RRF 候选）
  → PostgreSQL 最终验证 + Parent/邻居扩展
  → Cross-Encoder
```

索引写入链路独立为：

```text
PostgreSQL 同一事务（权威 Chunk + search_index_jobs + Outbox）
  → Outbox Dispatcher
  → Celery task(job_id)
  → Milvus Worker（本项目索引写入进程；lease + idempotency + upsert/delete）
  → Milvus Strong 回读
  → 来源级 count/version/hash 对账
  → ready / Alias 切换门禁
```

六个 Agent 固定为 Supervisor、Case Facts、Policy、Case Q&A、Draft、Compliance。
Agent 通过结构化 Run State 和领域对象协作，不自由文本 A2A，不直接写业务表，不拥有
通用 SQL、任意文件、任意 HTTP 或无 scope 检索工具。

## Tech Stack

- Python 3.12、FastAPI、Pydantic、SQLAlchemy 2、Alembic
- PostgreSQL（业务真相、权威 Chunk、Outbox、索引任务）
- Milvus Standalone（开发）/ Milvus Cluster-compatible Provider（未来新生产环境）
- Milvus Dense HNSW、内置 BM25 Sparse、原生 RRF
- Celery、Redis
- LangGraph、LangChain
- S3/MinIO 兼容业务对象存储；独立 Milvus 内部 MinIO
- Next.js 15、React 19、TypeScript、TanStack Query
- pytest、异步 API 测试、检索/隐私评测和端到端测试

具体 LLM、embedding、reranker、向量维度、chunk、HNSW/BM25/RRF 参数、资源预算、
Worker 数和门槛不在本路线图中预设，必须由版本化评测或容量测试决定。

## Global Constraints

1. 目标设计规范是唯一产品与架构 Source of Truth；旧 README、旧 architecture、
   `claude_code_execution_blueprint.md` 和旧工作流只表示当前或历史实现。
2. 当前只升级开发环境；不设计或执行既有生产环境原地升级。
3. 九份逐文件子计划全部编写、交叉核对并经用户批准前，不修改业务实现。
4. 每份子计划使用测试驱动的微步骤，明确测试文件、实现文件、migration、命令、预期
   失败、预期通过和阶段性提交。
5. 认证、RBAC、tenant scope、状态机、幂等、预算、审批、导出和 Kill Switch 必须由
   确定性代码执行，不能只靠 Prompt 或 UI。
6. PostgreSQL 是业务真相；Celery result backend、LangGraph checkpoint 和日志都不能
   代替领域状态。
7. Milvus 是唯一活动检索数据库和可重建副本；所有候选必须经过 PostgreSQL 最终验证，
   不得静默回退 pgvector 或混合两套 Provider 的候选。
8. 所有领域数据采用 append、version、supersede 或不可变事件，不用覆盖旧记录伪装更新。
9. 所有异步任务必须覆盖重复投递、幂等、lease、heartbeat、Worker crash、取消和恢复。
10. 未确定参数只进入实验方案、版本化配置和评测报告，不以默认常量冒充已确认决策。
11. 每个阶段必须保留用户现有修改；不得执行破坏性 Git 操作。

---

## 1. 当前仓库基线证据

### 1.1 Git 与目录

- 当前分支：`main`
- 相对 `origin/main`：领先 1 个设计文档提交
- 设计交接提交：`f4e4635 docs: add tenant historical case experience design`
- 业务项目根目录：`aus-finops-ai-copilot/`
- 当前只有一个 Alembic migration：
  `aus-finops-ai-copilot/apps/api/alembic/versions/0001_initial_schema.py`

本路线图创建前工作区无未提交文件；路线图草案本身是本轮唯一预期新增文件。

### 1.2 当前可实际验证的测试状态

| 检查 | 本轮结果 | 结论 |
|---|---|---|
| Python 语法编译 | `python -m compileall -q apps packages scripts`，退出码 0 | 当前 Python 文件无语法错误 |
| pytest 启动 | 失败：`No module named pytest` | 当前运行环境尚未安装后端开发依赖 |
| 前端依赖 | `apps/web/node_modules` 不存在 | 当前不能实际运行 lint/typecheck/build |
| Docker | 当前系统命令不可用 | 当前不能执行 Compose 集成测试 |
| 历史测试记录 | `bug_log.md` 记载 2026-06-19 曾有 `30 passed` | 只能作为历史证据，不能视为本轮通过 |

因此第一份子计划必须先定义可重复的隔离开发环境和基线测试命令；在依赖实际安装并输出
测试结果前，不得宣称现有测试通过。

### 1.3 当前可复用能力

以下能力有代码基础，但必须按目标边界加固后复用：

- FastAPI app factory、router、schema、service、repository 的基本分层；
- Async SQLAlchemy session 和 Alembic；
- PostgreSQL UUID、JSONB、pgvector、`pg_trgm` 基础（后两者仅作为迁移 baseline）；
- Case、Document/Version/Attachment、Chunk、旧 WorkflowRun/Step、Citation、
  ReviewTask、AuditLog 的旧模型；
- S3/MinIO 兼容上传下载客户端；
- Celery 应用和 ingestion/workflow 队列骨架；
- PDF、DOCX、TXT 解析器及基础 chunk/embed pipeline；
- pgvector + `pg_trgm` + 应用层 RRF 的早期实现；
- LangGraph `StateGraph` 和 Pydantic typed state 的早期实现；
- Next.js 页面、TanStack Query API 层和基础 UI 组件；
- API 回归测试骨架、健康检查和历史评测样例。

“可复用”不代表符合新设计；每项都要经过 scope、状态机、幂等、隐私和 contract 改造。

### 1.4 主要 migration gaps

| 领域 | 当前代码证据 | 目标差距 |
|---|---|---|
| 身份与权限 | `users.role` 单角色；`dependencies.py` 使用线性角色等级；JWT role 是主要授权真相 | 五类非线性多角色 RBAC、细粒度 permission、资源授权、职责分离、双人审批；管理员无默认 Case 正文权 |
| Case 与并发 | `cases.current_run_id` 和可变状态；无 Conversation/Turn | 一个 Case 一个主 Conversation；数据库强制单活动 Turn；AI-relevant Case 数据锁和 CAS |
| 可靠投递 | API 直接 `send_task`；无 Outbox | Run/Turn/Outbox 同一 SQL 事务，Dispatcher 至少一次投递 |
| Run 恢复 | 旧 WorkflowRun；Celery 任务携带 case/tenant/user；无 lease/checkpoint | Celery 只携带 `run_id`；Run lease/heartbeat/watchdog；PostgreSQL checkpointer |
| 工作流 | `ComplaintGraphRunner` 单体 12 节点；node 直接 SQL 和业务表写入 | 六 Agent、Supervisor 受控计划、Domain Service、Tool Gateway、interrupt/resume |
| Evidence | 只有检索 chunk 和旧 citation | Evidence Source/Item/Relation/Draft Citation 与 Evidence Service |
| 附件 | `pending/processing/indexed/failed`；无安全扫描/OCR 质量/页数总门禁 | 完整文件状态机、硬限额、安全处理、`ready` 门禁和来源版本 |
| RAG | pgvector/`pg_trgm` 混合搜索但 tenant 粗粒度；固定 `_RRF_K=60`、`_TOP_K=15`；无真正 reranker | PostgreSQL 权威 Chunk + 四个 Milvus Collection family + Dense/BM25/RRF + Cross-Encoder + PostgreSQL 最终验证 |
| 索引可靠性 | ingestion 直接写 PostgreSQL embedding；无独立任务、回读、对账或 Alias | 权威 Chunk + `search_index_jobs` + Outbox 同事务；专用 Milvus Worker、Strong 回读、来源对账、版本 Alias |
| Draft/Compliance | Draft 存在 Run snapshot/Case 可变字段；引用用临时 UUID；ReviewTask 可变 | 不可变 Draft Version、完整 Citation、Finding、版本绑定审批和导出门禁 |
| 历史经验 | 通用 `historical_case` 文档可进入活动 chunks | 先隔离旧类型；独立 Experience 领域、隐私双审、索引、撤回和使用记录 |
| Web | Case 详情单页 + 5 秒轮询；无长期对话、Draft Version、SSE 和角色工作区 | 三栏 Agent Workspace、SSE 恢复、编辑锁、审批/经验审核专用界面 |
| 配置 | 模型、chunk、并发等散落 env/default 常量 | 版本化配置、评测证据、Kill Switch 和可审计变更 |
| 基础设施 | 两套 Compose 配置不一致；无 Milvus；Terraform 是旧 AWS/pgvector 拓扑 | 当前统一开发 Compose，加入独立 Milvus/etcd/Milvus MinIO；未来生产 Cluster 拓扑明确排除 |

### 1.5 已确认的高风险旧行为

以下旧行为不能继续作为目标默认：

- `apps/api/app/dependencies.py` 的 `_ROLE_HIERARCHY`；
- 开发 bypass token 的广泛 admin 权限；
- API service 直接调用 Celery；
- Celery workflow 任务接收客户端派生的 `case_id/tenant_id/user_id`；
- LangGraph node 直接执行 SQL 和直接更新 Case、Run、Review、Citation；
- 所有 tenant chunks 混合检索，且旧 `historical_case` 未隔离；
- `packages/graph/nodes.py` 中固定 RRF/Top-K、固定模型 fallback 和正则 PII；
- ingestion 中固定 `CHUNK_SIZE=800`、`CHUNK_OVERLAP=100` 和 embedding 配置；
- 旧 citation 的临时 `draft_id` 并无对应不可变 Draft；
- `ReviewTask` 把审批结果和可编辑 Draft 混在一个可变对象；
- Web 用轮询和页面链接模拟运行、审核与 Draft 工作区；
- 未批准 Draft 没有后端复制、下载和导出统一门禁。

---

## 2. 计划套件与依赖顺序

九份子计划必须按以下顺序编写和审核；文件名固定，便于跨 Conversation 交接：

1. `docs/superpowers/plans/2026-07-27-01-platform-security-foundation.md`
2. `docs/superpowers/plans/2026-07-27-02-conversation-reliable-runtime.md`
3. `docs/superpowers/plans/2026-07-27-03-attachment-evidence-ledger.md`
4. `docs/superpowers/plans/2026-07-30-04-policy-knowledge-hybrid-retrieval.md`
5. `docs/superpowers/plans/2026-07-30-05-agent-harness-six-agent-workflow.md`
6. `docs/superpowers/plans/2026-07-27-06-draft-citation-compliance-export.md`
7. `docs/superpowers/plans/2026-07-27-07-tenant-historical-experience.md`
8. `docs/superpowers/plans/2026-07-27-08-web-workspaces-review-ui.md`
9. `docs/superpowers/plans/2026-07-31-09-system-validation-controlled-development-enablement.md`

依赖关系：

```text
01 平台与安全基础
  → 02 Conversation 与可靠运行时
    → 03 附件与 Evidence
      → 04 Policy/RAG
        → 05 Harness 与六 Agent
          → 06 Draft/Compliance/Export
            → 07 脱敏历史经验
              → 08 Web 工作区
                → 09 系统验证与开发启用
```

RBAC 被放在第一份计划，而不是设计规范第 23 节建议顺序的后段，原因是当前线性角色等级
会污染后续所有 API、Domain Service、审批和 UI contract。提前建立非线性授权基础只调整
内部实施顺序，不改变任何产品或安全语义。

---

## 3. 九份子计划的责任边界与退出门禁

### Plan 01：平台与安全基础

**目标：** 建立可重复开发环境、非线性多角色 RBAC、可信 actor/tenant context、审计、
版本化配置、Kill Switch 基础和 migration 纪律。

**主要范围：**

- 新增 tenant membership、role、permission、grant、resource scope、双人高敏授权模型；
- 移除线性 role hierarchy 作为授权依据；
- 保留旧角色映射但不自动扩大权限；
- 建立统一 authorization policy/service 和 route dependency；
- 建立审计 actor 类型，禁止 Agent/Worker/Service Account 充当审批人；
- 建立配置版本和 Kill Switch 基础；
- 建立跨计划统一实验协议、来源分组的锁定留出隔离、试验/统计/人工标注和候选选择契约；
- 统一根 Compose 为开发基线，加入 `milvus-standalone`、`milvus-etcd` 和独立
  `milvus-minio`，不与业务附件 MinIO 共用；
- 建立 Retrieval/Index/Admin 三个 Service Account 和 Milvus RBAC Role；Index Role
  为受管 Collection 的 Upsert/Delete/Query、无 Search，Query 仅用于主键 Strong 回读；
- 建立私有网络和无真实密钥的环境变量模板；
- 固定本地 Python/Node 依赖安装、migration 和基线测试命令。

**退出门禁：**

- 五类角色、多角色、无权限、跨租户和管理员无 Case 正文权测试通过；
- 同一用户不能完成同一对象双审；
- 本地依赖可从干净环境重复安装；
- Docker/WSL2/CPU/内存/磁盘前置检查有明确结果，Milvus 健康检查和最小权限可验证；
- 后续领域评测可绑定同一协议、数据/配置哈希和非自批准报告格式；
- 当前旧测试在迁移适配后有明确通过或被新测试替代的证据。

### Plan 02：Conversation 与可靠运行时

**目标：** 建立 Conversation/Message/Turn/Run、单活动 Turn、Outbox/Dispatcher、
lease/heartbeat/watchdog、SSE event 和 PostgreSQL Checkpointer。

**主要范围：**

- 一个 Case 唯一主 Conversation；
- append-only Message、Turn 和多 Run attempt；
- partial unique index/CAS 保证一个活动 Turn；
- Run/Outbox 同事务；Dispatcher 至少一次投递；
- Celery 消息只携带稳定业务引用；Agent task 是 `run_id`，索引 task 是 `job_id`；
- interactive/background/ingestion 队列契约；
- checkpoint `thread_id=run_id`；
- cancel、retry、interrupt、resume 和 SSE cursor。

**退出门禁：**

- 同 Conversation 并发请求只有一个成功，不同 Case 可并行；
- 重复 Outbox/Celery 投递不重复创建 Run；
- Worker crash 可恢复同一 Run；
- SSE 断线重连不丢业务事件；
- 取消在安全边界结束并释放活动 Turn 锁。

### Plan 03：附件与 Evidence Ledger

**目标：** 建立附件安全状态机、硬限额、权威 Child/Parent、Milvus 索引就绪门禁、
Evidence 四类核心表与 `EvidenceService`。

**已确认实现选择（2026-07-29）：**

- 开发环境实现真实、可运行的本地开源文件安全与 OCR 流水线：ClamAV daemon 执行
  恶意软件扫描；独立无网络净化容器执行文档栅格化和安全 PDF 重建；Tesseract/OCRmyPDF
  执行 OCR 并保存页级质量结果。所有组件通过 Provider contract 隔离，依赖不可用时
  fail closed，不使用假 Provider 冒充已接入；具体 OCR 质量门槛仍由版本化测试确定。
- 文件页数以安全净化后的标准 PDF 为统一口径：PDF/DOCX/TXT 都按净化或转换后的实际
  PDF 页数计算，JPG/PNG 每个图像页面计一页；该页码同时用于 300 页硬上限、OCR 结果、
  权威 Chunk locator、Citation 和人工查看。
- 新附件净化后若会使当前 Case 的活动附件总页数超过 300 页，只拒绝该新附件并记录
  确定性限额原因，不把它加入活动附件集合；原有附件及其就绪状态不受污染。
- 升级前已存在且没有新安全处理证明的附件只迁移为 `legacy_reference`，不自动建立
  Milvus 索引、不进入 Evidence，也不由 migration 自动投递重处理任务；授权用户明确
  触发后必须完整通过新流水线，才创建新的活动 Source Version 并获得就绪资格。
- 原“Search Index Worker”统一改名为“Milvus Worker”。它是本项目负责 Milvus
  索引写入、删除、Strong 回读和对账的 Worker，不是 Milvus Server。

**主要范围：**

- 文件数量、单文件、总大小和总页数平台硬上限；
- uploaded/scanning/parsing/ocr/indexing/ready/warning/quarantine/failure 状态机；
- MIME/签名、安全扫描/CDR/隐藏内容/Prompt Injection/OCR 质量 contract；
- 版本化 Document/OCR Gold Set、页级质量/表格/locator/可疑内容指标和签名报告；不要求逐词、逐块或单元格 confidence 持久化；
- Case Source 全量扫描 contract；
- PostgreSQL `canonical_text/search_text`、Child/Parent/邻居关系和 search hash；
- `search_index_jobs` 与权威 Chunk/Outbox 同事务；
- 专用 Milvus Worker 的 UPSERT/DELETE/REINDEX/RECONCILE、唯一幂等键、lease、
  heartbeat、确定性 `entity_id` 和 Milvus upsert；
- `case_attachment_chunks` 显式 schema、`tenant_id` Partition Key、强制 `case_id`；
- staged/searchable visibility、Strong 回读和附件级 count/version/hash 对账后才允许 ready；
- Evidence Source/Item/Relation/Draft Citation 基础；
- assertion/fact/inference/policy、verification、materiality、quality 和 lifecycle 规则；
- 冲突并存、supersede、Human Attestation；
- `StructuredDataProvider` + 明确 `NOT_CONFIGURED` adapter。

**退出门禁：**

- 任一附件未就绪、失败或隔离时后端不能启动首轮工作流；
- 重复索引投递不创建重复 Milvus entity，永久失败时附件保持不可启动；
- 少一个 Chunk、错误版本、hash 不一致或 Strong 回读失败时附件不能 ready；
- low-confidence OCR 不能单独验证高重要性事实；
- OCR 与可疑内容阈值有绑定统一实验协议、锁定留出集和实际引擎/配置哈希的报告；
- 冲突 Evidence 不覆盖旧记录；
- Agent 无法直接更新 Evidence 状态；
- 重复 ingestion 不重复创建活动来源或 Evidence。

### Plan 04：政策知识与检索

**目标：** 建立租户政策/官方快照生命周期和三个权威检索域，使用评测驱动的
Milvus Parent-Child Hybrid Retrieval，并完成 pgvector baseline 双跑。

**主要范围：**

- Knowledge Manager 上传、不同 Compliance Reviewer 批准；
- 政策 `approval_status` 与 `activation_status` 分离；人工审批立即审计，新版本完成
  staged 索引、Strong 回读和来源对账后才原子激活，旧活动版本在此前继续服务；
- 旧 `policy`、`product_terms`、`manual` 文档统一迁移为
  `legacy_reference/quarantined`，不自动重新处理或索引；Knowledge Manager 显式发起
  新流水线处理并由不同 Compliance Reviewer 批准后才可检索；
- 官方来源白名单通过管理界面由 System Administrator 维护；新增、修改和重新启用需要
  两名不同 System Administrator 四眼审批，单个授权管理员可以立即暂停，且白名单权限
  不授予政策正文或 Case 正文读取权；
- 官方同步内容哈希相同只记录同步收据；第一版任何正文变化都需 Compliance Reviewer
  人工批准，自动批准策略接口保留但默认禁用，未来只能根据版本化评测与 UAT 开启；
- approved + effective + tenant/date/version 强制过滤；
- 官方白名单同步 Provider 与不可变快照；
- `case_attachment_chunks`、`tenant_policy_chunks`、`official_policy_chunks`
  稳定 Alias、版本化物理 Collection、显式 schema、关闭 dynamic field；
- `SearchCollectionAdmin`、Alias 构建/对账/切换/回滚和 Collection 健康门禁；
- Alias 激活由两名不同、明确持有 Collection 激活权限的 Knowledge Manager 四眼审批；
  Collection Admin Service Account 只执行，System Administrator/Worker 不充当审批人，
  且人工审批不能覆盖对账、Gold Set 或硬安全失败；
- Milvus Dense HNSW、内置 BM25 Sparse、原生 RRF、Cross-Encoder、覆盖/多样性检查；
- Retrieval Service 返回候选 ID/分数，PostgreSQL 最终验证后扩展 Parent/邻居；
- 旧 `POST /retrieval/search` 返回 `410 Gone`；普通前端无通用搜索能力，正式检索只由
  领域化服务接收 Tool Gateway 可信 scope，评测使用独立内部命令；
- Retrieval Bundle 审计、有限补取、Context Builder hydration contract；
- Bundle 不保存原始/改写 query 文本；保存租户隔离的输入/Attempt HMAC fingerprint、
  结构化 request signature、Attempt 父子关系和改写 reason；第一版不启用跨请求语义缓存；
- policy applicability date、两轮检索上限、policy gap；
- 固定 Gold Set 上 pgvector baseline 与 Milvus 独立双跑，不混合候选；
- no-answer、tenant isolation、版本/日期、OCR、安全、延迟和成本回归评测。

**退出门禁：**

- 未批准、过期、错误租户或错误日期版本永不返回；
- Milvus 返回 stale/wrong hash 候选时 PostgreSQL 最终验证丢弃；
- 文档 Prompt Injection 不能改变检索 scope 或工具权限；
- Top-K、chunk、overlap、HNSW/BM25、RRF `k`、reranker 均有评测报告和配置版本；
- Alias 在完整对账、Gold Set 和硬安全测试通过前不能切换；
- 必需 Collection 不可用时阻断，不回退 pgvector；
- policy gap 阻断批准和导出。

### Plan 05：Harness 与六 Agent 工作流

**目标：** 用分离的六 Agent、结构化 plan/state、Tool Gateway、Context Builder、
Model Gateway 和确定性预算替换旧单体 graph。

**主要范围：**

- Supervisor 白名单 Plan-and-Execute；
- Facts 首轮全量扫描、后续增量；
- Policy、Q&A、Draft、Compliance 独立 contract；
- node 不直接写业务表；
- Tool Gateway 注入可信 scope、allowlist、schema、预算、timeout、幂等和审计；
- Model Gateway primary/fallback、安全失败和版本审计；
- deterministic projection + schema summary + recent window + rehydration；
- Run State 只保存 Retrieval Bundle/Chunk 引用，Context Builder 只装入 PostgreSQL
  验证后的权威正文；
- 有界 ReAct、最多两轮 Policy 和最多两轮 Draft repair；
- 不记录隐藏思维链。

**退出门禁：**

- 六个 Agent 的输入投影、工具白名单和输出 schema contract 测试通过；
- Facts/Policy/Q&A/Draft/Compliance 不能越权调用工具；
- 任意 node crash 后不会重复写领域对象；
- 预算耗尽进入明确终态，不把部分结果标为通过；
- 所有旧 graph 入口被兼容层隔离或退出活动路径。

### Plan 06：Draft、Citation、Compliance、审批与导出

**目标：** 建立不可变 Draft Version、确定性 Diff、完整 Citation/Compliance、
四眼审批和 DOCX/PDF 导出门禁。

**主要范围：**

- Draft Version、section、snapshot、content hash 和 parent；
- 只重写受影响 section，未变化 section 确定性复制；
- 人工编辑创建新版本；
- 每次 Draft 改变后完整 Citation 和 Compliance；
- Finding severity floor、reviewable 与不可豁免 hard block；
- 版本化 Draft/Compliance Gold Set、支持/不支持 claim、Citation、政策有效性、Finding、
  修复漂移指标和独立签名报告；
- 审批绑定 version/hash/actor/权限/理由；
- 未批准内容的复制、下载、导出后端门禁；
- DOCX/PDF export artifact、审计和 `DeliveryProvider` disabled adapter。

**退出门禁：**

- unsupported claim、policy gap、hard block 阻止批准/导出；
- Draft 任何改变使旧审批失效；
- Draft/Compliance 语义质量报告绑定准确 Plan 05/06 配置、统一实验协议和业务 UAT；
- 同一提交者不能批准自己的 Draft；
- 只有 passed + 当前审批 + 当前 snapshot 的版本可导出；
- 不存在自动发送给投诉人的实现。

### Plan 07：租户内脱敏历史经验

**目标：** 隔离旧 `historical_case`，实现独立 Experience 领域、隐私流水线、
Compliance/Knowledge 双审、独立索引和受限 Tool Gateway 检索。

**主要范围：**

- `HistoricalCaseExperience`、不可变 Version、Assessment、Approval、Event、
  IndexItem、Usage、Exclusion 和 tenant feature config；
- candidate eligibility、隐私处理、双审、发布、暂停、撤回、过期、supersede；
- 临时加密假名映射的隔离和删除；
- `tenant_experience_chunks` 显式 schema、tenant Partition Key、版本 Alias 和
  `NON_AUTHORITATIVE_TENANT_EXPERIENCE` context；
- Experience Version + `search_index_jobs` + Outbox 同事务，Milvus Worker Strong
  回读和来源对账后才能 `published + active`；
- 只有 Q&A/Draft 可检索，Compliance 只读本 Run 已用项；
- Facts/Policy 明确拒绝；
- 撤回先数据库阻断，再异步物理清理，并使相关 Draft 审批失效；
- feature 默认关闭、双管理员启用和独立 Kill Switch。

**退出门禁：**

- 旧 `historical_case` chunks/embedding/cache 退出活动检索；
- PII、准标识符和重新识别硬安全集通过；
- 同一用户不能完成隐私审核和知识发布；
- suspended/withdrawn/superseded 立即不可检索；
- 撤回后即使 Milvus entity 尚未删除，PostgreSQL 最终验证也必须拒绝；
- 经验不进入 Evidence、政策 Citation 或外部 Draft；
- 没有安全脱敏方案的 Case 自动排除。

### Plan 08：Web 工作区与审核界面

**目标：** 用角色化三栏工作区、SSE、对话输入锁、Draft/Evidence/Compliance 面板和
经验双审界面替换旧 Case 详情页与轮询流程。

**主要范围：**

- Agent Workspace 左/中/右栏；
- Conversation/Turn/SSE reconnect；
- 活动 Turn 输入禁用、无消息排队、取消/重试；
- Attachment readiness 和工作流门禁；
- Draft Version、Diff、Citation、Finding、审批和导出；
- Reviewer、Knowledge Manager、Admin、Audit 的最小角色工作区；
- System Administrator 页面不请求或显示 Case 正文；
- 经验内部参考与对外 Draft 显示/复制边界；
- 错误、空状态、降级和可访问性。

**退出门禁：**

- 前端限制与后端权限/状态一致；
- 刷新和 SSE 断线后能恢复；
- 未批准 Draft 无复制/下载/导出入口且后端也拒绝；
- 各角色页面不请求无权数据；
- 核心浏览器端到端场景通过。

### Plan 09：系统验证与开发环境受控启用

**目标：** 汇总全系统测试、评测、容量、安全、迁移演练、文档和开发 Kill Switch，
形成“可在开发环境受控启用”的证据包。

**主要范围：**

- 单元、contract、graph、integration、security、reliability、retrieval、
  privacy、load、E2E 和 UAT 清单；
- 合成数据和治理批准测试样本；
- legacy open/closed Case 兼容与 lazy migration 开发演练；
- Outbox/Worker crash/lease expiry/SSE reconnect 演练；
- Kill Switch 和前滚/回退配置演练；
- Milvus 全量/分 Collection 重建、Alias 回滚、必需域阻断和经验域降级演练；
- pgvector 与 Milvus 同 Gold Set 双跑证据；Milvus 通过后退役 pgvector 活动 Provider、
  embedding 写入/HNSW/旧 `pg_trgm` 检索；
- runbook、README、architecture、ADR、评测报告和已知不足同步；
- 移除或明确标记旧文档中的错误“已实现”声明；
- 开发环境 feature flags 默认关闭，按门禁受控开启。

**退出门禁：**

- 所有已定义硬安全用例通过；
- 所有未确定参数都有评测/容量/UAT 证据或保持功能关闭；
- 不存在以 mock/fake 冒充真实外部系统接入；
- 开发环境完整安装和演练可重复；
- Milvus 可由 PostgreSQL 权威 Chunk 重建，且没有静默 pgvector fallback；
- 用户审核证据后才允许启用对应开发 feature；
- 文档明确未来生产上线仍需单独计划。

---

## 4. 未确定参数的决策计划

这些参数不在逐文件计划中写死。子计划必须实现配置、实验和报告结构，并在对应阶段由用户
审核证据：

Plan 01 先建立所有后续评测共用的实验协议：来源分组的 tuning/locked-holdout/硬安全/
容量/UAT 数据角色、预注册候选空间与主次指标、随机性试验和置信区间、延迟预热与重复、
人工标签分歧裁决、硬门禁以及 Pareto/平局规则。Plan 03–07 生产领域报告，Plan 09 只汇总
并验证这些早期证据，不在最后阶段重新定义实验方法。

| 参数组 | 由哪份计划建立实验 | 证据要求 |
|---|---|---|
| LLM primary/fallback | Plan 05 | Agent contract、schema 成功率、事实/政策质量、延迟、成本、安全失败 |
| embedding/维度/reranker | Plan 04 | 检索 Gold Set 的 Recall/Precision/MRR/nDCG、no-answer、版本日期、延迟成本 |
| child/parent/overlap | Plan 04 | 条款、定义/例外、表格、OCR、边界污染对比 |
| OCR 页级质量与可疑文档分类阈值 | Plan 03 | 页级质量分类、页面/表格/定位准确率、CER/WER、可选诊断 score 校准、低质量页与 Prompt Injection 切片、硬安全；不持久化逐词/逐块/单元格 confidence |
| Dense/BM25 Top-K、HNSW/BM25、RRF `k`、cutoff | Plan 04 | 同一版本数据集上的参数扫描和回归报告 |
| Milvus/PyMilvus 版本、batch/timeout/concurrency | Plan 01、03、04、09 | 官方兼容矩阵、契约测试、容量、故障恢复和资源报告 |
| Agent token/call/tool/node/wall-time | Plan 05、09 | 正确性、预算耗尽行为、延迟和成本 |
| Worker pool/autoscaling | Plan 02、09 | 交互/后台/ingestion 容量、租户公平、积压恢复 |
| SLO/业务质量门槛 | Plan 09 | 旧系统 baseline、业务 UAT、风险分层 |
| Draft/Compliance 语义质量 | Plan 06、09 | 支持/不支持 claim、Citation、有效政策、Finding 严重度、修复漂移、人工 UAT |
| retention/quota | Plan 01、09 | 隐私/法务/容量决策和 legal hold 行为 |
| 隐私检测与风险阈值 | Plan 07 | 人工标注澳洲金融隐私集的召回、误报、重新识别和语义保真 |
| 准标识符泛化 | Plan 07 | 隐私风险与业务语义保真的对比 |
| 假名映射时限/重扫周期 | Plan 07、09 | 治理要求、恢复测试、存储风险 |
| 候选等待期/经验容量/多样性 | Plan 07、09 | Gold Set、正确无答案、成本、租户容量和 UAT |
| 官方资料小变更自动批准 | V1 禁用 | 记录 `disabled_by_design`；未来需单独设计、变化 Gold Set、漏判/绕过测试和 Reviewer UAT |

若证据尚未达到用户认可的门槛，对应功能保持关闭；不得用“常见默认值”代替决定。

---

## 5. 子计划编写标准

每份子计划必须包含：

1. Goal、Architecture、Tech Stack、Global Constraints；
2. 当前代码证据和需要保留/迁移/隔离的行为；
3. 新增、修改和删除/退役文件的精确路径；
4. migration 表、字段、约束、索引、幂等键和前滚/回退策略；
5. Pydantic/TypeScript/Domain Service/Provider/Tool schema 的精确签名；
6. 每个任务的测试文件、先失败命令、最小实现、再通过命令；
7. 单元、集成、安全、可靠性、评测或 E2E 中与风险匹配的验证；
8. 兼容层和旧入口退出条件；
9. 每个小批次的提交建议；
10. 阶段退出门禁、仍未实现项和下一阶段依赖。
11. 代码风格检查：准确领域命名、单一职责、复用既有边界、清理无价值包装/重复分支，
    同时证明没有以“简洁”为由省略安全、事务、审计、恢复或测试语义。

不得出现没有行为定义的占位符或省略式任务。确实尚未确定的数值必须改写为具体评测任务
和功能关闭条件。

---

## 6. 总体测试保护矩阵

九份计划共同维护以下不可回退场景：

- 同一 Conversation 并发 Turn 只有一个成功，不同 Case 可并行；
- 活动 Turn 期间不能修改影响 AI 结论的 Case 数据；
- 附件未就绪不能启动；
- 跨租户和未授权资源访问被拒绝；
- System Administrator 无默认 Case 正文权；
- 同一用户不能完成同一对象两步审批；
- 文档 Prompt Injection 不能改变工具权限、scope 或审批；
- low-confidence OCR 不能单独验证 high materiality fact；
- 冲突证据并存为 disputed，不覆盖旧记录；
- Draft 修改后旧审批失效；
- unsupported claim、policy gap 和 hard block 阻断批准/导出；
- Celery 重复投递不重复写 Evidence、Draft、Approval 或 Experience；
- 重复索引投递不在 Milvus 创建重复实体；
- Milvus Strong 回读、来源级 count/version/hash 未通过时附件不能 ready；
- Milvus stale、撤回、错误 tenant/case/hash 候选被 PostgreSQL 最终验证丢弃；
- Alias 在完整对账、Gold Set 和安全集通过前不能切换；
- 必需 Collection 不可用时安全阻断，经验 Collection 只显式降级；
- Worker crash 从同一 Run checkpoint 恢复；
- 未批准 Draft 不能复制、下载或导出；
- 旧 LLM 输出只能作为 `legacy_reference`；
- 原始、未批准、暂停、撤回、排除或 superseded 经验不能检索；
- 只有 Q&A/Draft 可按需检索经验；
- 经验不能成为当前 Evidence、政策 Citation 或外部案例引用；
- 经验撤回立即停止返回，并使受影响 Draft 旧审批失效；
- Kill Switch 停止新 Run，并让活动 Run 在安全边界停止；
- 日志、SSE、通知和普通追踪不泄漏不必要 PII 或隐藏思维链。

---

## 7. 开发环境与未来生产边界

本套计划允许：

- 在当前 workspace 创建新 schema migration、代码、测试、合成数据和开发配置；
- 对本地/隔离开发数据库进行可重建、可重复的 migration 演练；
- 在本地 Compose 运行 Milvus Standalone、独立 etcd/Milvus MinIO 和专用 Milvus Worker；
- 使用合成数据或治理批准的测试样本做隐私、检索、安全和 UAT；
- 以 feature flag 默认关闭方式逐步接入新路径；
- 在开发环境演练 Kill Switch、恢复和兼容迁移。
- 在固定 Gold Set 上独立运行 pgvector baseline 和 Milvus 候选，不混合结果；
- 在开发环境演练 Milvus Collection 重建、Alias 回滚和索引健康门禁。

本套计划不允许或不覆盖：

- 直接修改既有生产环境；
- 把生产客户数据复制到普通开发环境；
- 设计或执行生产数据原地迁移；
- 生产流量切换、DNS、证书、蓝绿/金丝雀拓扑；
- 把现有 Terraform 当成已批准的新生产拓扑；
- 把开发 Milvus Standalone 配置直接当成已批准生产 Cluster 拓扑；
- 自动向投诉人发送 Draft。

未来生产上线必须单独形成新的部署、数据迁移、隐私治理、流量切换和回滚计划。

---

## 8. 审核与执行控制

1. 用户先审核本总路线图；
2. 总路线图确认后，从 Plan 01 开始逐份编写；
3. 每份子计划写完后先做规范覆盖、文件路径、类型、migration 和占位符自检；
4. 用户逐份确认；有疑问时只修订计划，不实现业务代码；
5. 九份子计划全部确认后，做一次跨计划接口、依赖、命名和测试覆盖总审；
6. 用户再次明确批准执行后，才进入 Plan 01 实施；
7. 每个 Plan 按小批次执行，在退出门禁处停下并报告实际测试输出；
8. 任一实际代码冲突若会改变 Agent 职责、数据状态、权限、审批、检索、并发或安全
   语义，先更新设计/ADR并取得用户确认，再继续。

本路线图不构成实现批准。
