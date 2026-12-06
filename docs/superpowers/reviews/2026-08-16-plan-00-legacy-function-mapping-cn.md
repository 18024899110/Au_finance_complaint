# Plan 00：旧功能映射审核表

**日期：** 2026-08-16  
**状态：** 待用户确认。  
**范围：** 只读盘点 `aus-finops-ai-copilot/` 的旧基线可见功能；Greenfield 不复制其代码、Schema、迁移、测试、Compose 或凭据。目标设计规范优先于此表。

## 证据与判定方法

- 旧基线证据取自 Git `HEAD`，避免把旧项目工作区内尚未提交的升级试验误记为原有功能。
- 工作区当前包含大量旧项目未提交改动；它们被保留为历史证据，不构成 Greenfield 的复用来源。
- `保留并重建` 表示保留用户可见业务结果，以目标设计的模型和安全边界从零实现；不等于复制旧实现。
- `替代`、`按设计排除` 和 `待决定` 均必须在 Greenfield 的需求/验收清单中显式追踪。

## 功能映射

| 旧功能（基线证据） | 旧项目可见行为 | Greenfield 决定 | Greenfield 对应能力 / 原因 |
| --- | --- | --- | --- |
| Case 新建、列表、详情、更新、指派、事件时间线、启动工作流（`apps/api/app/routers/cases.py`；`apps/api/app/services/case_service.py`；`apps/web/src/app/cases/`） | 投诉录入、筛选、查看、修改元数据、指派和查看时间线。 | 保留并重建 | Plan 02/08 的 Case、长期 Conversation、Turn/Run、Case Handler 工作区。字段和状态机以目标设计为准，旧表不能直接沿用。 |
| 投诉分类、风险评分、脆弱客户/困难标记（`apps/api/app/models/case.py`；`packages/graph/nodes.py`；`apps/web/src/app/cases/[id]/page.tsx`） | 单图流程给出分类、风险与人工审核需求。 | 保留并重建 | Plan 05/06 由 Case Facts、Compliance 与确定性规则共同实现；风险和硬阻断不能只由 LLM 判断。 |
| Case 附件上传与读取（`apps/api/app/routers/documents.py`；`apps/api/app/models/document.py`；`apps/web/src/app/cases/[id]/page.tsx`） | 上传附件至对象存储，关联 Case。 | 保留并重建 | Plan 03 的配额、隔离上传、ClamAV、CDR、OCR、页级质量、可审计就绪状态；旧的直接上传路径不复用。 |
| 知识文档上传、列表、版本、异步解析（`apps/api/app/routers/documents.py`；`apps/api/app/services/document_service.py`；`apps/worker/worker/tasks/ingestion.py`；`apps/web/src/app/documents/page.tsx`） | 上传 policy/product terms 等文档，按版本解析、切块、嵌入和索引。 | 替代 | Plan 04 的租户政策、官方快照、来源白名单、审批与技术激活分离。旧文档先作为 `legacy_reference/quarantined`，不得自动进入检索。 |
| 文档切块、embedding、向量/关键词混合搜索、重排（`packages/ingestion/chunker.py`；`packages/ingestion/embedder.py`；`apps/api/app/services/retrieval_service.py`；`apps/api/app/models/chunk.py`） | PostgreSQL/pgvector Chunk 检索并记录原始 query。 | 替代 | Plan 03/04 的权威 Parent/Child Chunk + Milvus 唯一活动检索库、Dense/BM25/RRF、PostgreSQL 最终核验、无正文 Retrieval Bundle。禁止 pgvector 回退。 |
| 通用前端/API 检索（`POST /api/v1/retrieval/search`，`apps/api/app/routers/retrieval.py`；`apps/web/src/lib/api.ts`） | 前端或旧 Agent 可提交 query、文档过滤和 Top-K。 | 按设计排除 | 目标设计要求旧通用接口返回 `410 Gone`；仅 Tool Gateway 从可信 Run scope 调用领域检索，普通前端不得选择 Collection/scope/filter/Top-K。 |
| 历史 Case/precedent 搜索（`docs/architecture/overview.md` 的 `retrieve_case_precedents`、`search_historical_cases`；`apps/api/app/routers/retrieval.py`） | 旧设计将历史案例作为普通检索来源。 | 替代，且默认关闭 | Plan 07 仅允许同租户、已去标识、隐私+知识双审、`published + active` 的经验；Facts/Policy 永久无权访问，Q&A/Draft 有界按需访问。旧 `historical_case` 隔离。 |
| LangGraph 单一 13 节点投诉工作流（`packages/graph/graph.py`；`packages/graph/nodes.py`；`apps/worker/worker/tasks/workflow.py`） | 单图串联脱敏、分类、检索、分析、草拟、引用验证、风险路由。 | 替代 | Plan 05 精确实现六 Agent、Supervisor Plan-and-Execute、结构化 Run State、Context Builder、Tool/Model Gateway；不能用自由文本 A2A 或任意工具调用。 |
| 工作流运行状态、步骤轨迹、继续执行（`apps/api/app/routers/workflow.py`；`apps/api/app/models/workflow.py`；`apps/web/src/app/cases/[id]/page.tsx`） | 查看 Run/Step，人工审核后继续。 | 保留并重建 | Plan 02 的 Conversation/Turn/Run、PostgreSQL Checkpointer、SSE cursor、Outbox、lease/heartbeat/watchdog、取消/恢复。旧 `state_snapshot` 可含敏感内容，不能照搬。 |
| 人工审核队列、批准/拒绝/升级及编辑草稿（`apps/api/app/routers/reviews.py`；`apps/api/app/services/review_service.py`；`apps/web/src/app/review/page.tsx`） | Review Task 被单一 reviewer 处理，可直接编辑 draft。 | 替代 | Plan 06/08 的不可变 Draft Version、Citation/Compliance Finding、RBAC、CAS、审批失效、导出门禁；四眼规则按对象适用，不能原地覆盖历史草稿。 |
| 引用查询与 claim 支撑验证（`apps/api/app/routers/retrieval.py`；`apps/api/app/models/citation.py`；`docs/architecture/overview.md`） | 查询 Case 引用，工作流执行引用检查。 | 保留并重建 | Plan 03/06 的 Evidence Ledger、Citation Snapshot、确定性 unsupported-claim 阻断；引用来自当前 Case Evidence/有效政策，不来自历史经验。 |
| 审计日志浏览（`apps/api/app/routers/admin.py`；`apps/api/app/models/audit.py`；`apps/web/src/app/admin/page.tsx`） | 浏览不可变审计日志。 | 保留并重建 | Plan 01/08 的 append-only 审计、字段脱敏、Audit/Risk Reader 权限与管理面板；System Administrator 没有默认 Case 正文权。 |
| 租户、用户及角色（`apps/api/app/models/tenant.py`；`apps/api/app/models/user.py`；`apps/api/app/security/policy.py`） | 多租户和旧角色/成员关系。 | 替代 | Plan 01 明确五种非线性人类角色、资源级授权、可信 actor scope、Service Account 边界及四眼审批。任何旧角色/权限不自动继承。 |
| 系统配置、指标与开关（`apps/web/src/app/admin/settings/page.tsx`；`apps/api/app/models/configuration.py`；`apps/api/app/models/security.py`） | 管理设置、运行指标与 Kill Switch。 | 保留并重建 | Plan 01/08 的版本化配置、实验参数注册、可审计 Kill Switch、受控恢复；不得用环境变量开启未批准的安全策略。 |
| Celery 解析/工作流/评测任务（`apps/worker/worker/celery_app.py`；`apps/worker/worker/tasks/ingestion.py`；`apps/worker/worker/tasks/workflow.py`；`scripts/evaluate.py`） | Redis 投递异步解析、工作流和离线评测。 | 替代 | Plan 02–05 的 Transactional Outbox、Dispatcher、Worker、幂等 job、PostgreSQL 业务真相和 LangGraph 恢复。Celery result backend 不能作为状态真相。 |
| 种子数据、旧评测、LangSmith trace（`scripts/seed.py`；`scripts/seed_documents.py`；`scripts/evaluate.py`；`docs/architecture/overview.md`） | 合成投诉/政策样本，20 例单图评测和第三方 trace。 | 替代 | Plan 01 协议、Plan 03 Document/OCR Gold Set、Plan 04 检索 Gold Set、Plan 06 Draft/Compliance Gold Set、Plan 09 可追溯报告。原始 query/隐藏思维链不能进入日志或 bundle。 |
| 在线抓取官方 PDF 种子（`scripts/seed_documents.py`） | 脚本可从网络下载监管资料。 | 按设计排除 | 运行时开放互联网浏览禁用。官方资料仅从 System Administrator 管理、双人审批的白名单来源按受控同步流程获取，正文变化必须人工审批。 |
| 自动向投诉人发信或外部 CRM/支付查询 | 旧基线可见代码未找到已实现端点；README 仅描述“response leaves system”。 | 按设计排除 | 第一版只允许通过门禁的 DOCX/PDF 导出，不自动发送；不实现交易/CRM/支付查询，只提供 `StructuredDataProvider` 的明确 `NOT_CONFIGURED` 接口。 |

## 需用户决定的范围

下列功能在旧基线中可见，但目标设计没有足以锁定其完整业务语义的确认。Greenfield 在得到决定前只建立扩展位/不启用，不擅自复刻。

| 待决定项 | 旧证据 | 需要确认的问题 | 临时处理 |
| --- | --- | --- | --- |
| Case 字段字典与分类法 | `apps/api/app/models/case.py`，以及 `apps/web/src/app/cases/new/page.tsx` | `complaint_channel`、`product_area`、`priority`、`customer_ref`、脆弱客户/困难标记、风险分类的保留字段、枚举和来源是什么？ | 仅建立可版本化 Case 属性模型；不写死枚举或风险阈值。 |
| Case 状态与分配流程 | `apps/api/app/models/case.py`；`apps/api/app/services/case_service.py` | 是否需要领取、转派、SLA、关闭/重开、升级路径和通知？哪些角色可执行？ | Plan 02 仅实现规范明确的 Conversation/Turn/Run 状态；业务 Case 生命周期待确认。 |
| Dashboard 与运营报表 | `apps/web/src/app/page.tsx`；`docs/architecture/overview.md` | 新系统是否需要案例量、积压、SLA、风险、审核或检索质量报表？指标口径、受众和数据保留期是什么？ | Plan 08 不将未定义指标设为产品功能；只提供被 RBAC 允许的运行健康/审计视图。 |
| Review 队列业务策略 | `apps/api/app/models/review.py`；`apps/web/src/app/review/page.tsx` | 审核任务如何分配/领取、优先级、超时、升级、通知和替补？是否保留 reviewer 活跃记录？ | 仅实现设计已确认的审批和审计安全边界；队列调度规则待确认。 |
| 文档类型与业务知识域 | `apps/api/app/models/document.py`；`apps/web/src/app/documents/page.tsx` | 除 tenant policy/official policy 外，是否还需响应模板、产品条款、操作手册？若需，分别归入哪个经治理的来源类型与审批流？ | 不创建未定义的第三类可检索知识域；旧 `product_terms/manual` 保持隔离。 |
| 身份认证与企业集成 | 旧 API 依赖中可见本地 token/JWT 方向，但没有可验证的企业 IdP 集成。 | 目标部署需要哪种 IdP（OIDC/SAML/其他）、MFA、SCIM、会话/离职处理与审计要求？ | 开发环境使用受限本地测试身份；生产身份集成不假装完成。 |
| 通知、工单、外部导出交接 | 基线没有可验证端点，Review/Workflow 页面仅反映人工动作。 | 是否需要邮件、Teams、工单系统通知或下载后的登记？谁可接收？ | 不实现外部投递；DOCX/PDF 导出门禁按设计实现。 |

## 明确的 Greenfield 边界

1. 没有对旧 PostgreSQL/pgvector、`historical_case`、旧文档、旧角色或旧运行记录的自动迁移。
2. 不复制任何旧系统代码；以上证据仅用于确认业务能力是否遗漏。
3. Plan 00 被确认后，所有 `保留并重建` 和 `替代` 项都必须进入相应 Plan 的验收清单；所有 `待决定` 项不得静默实现。
4. 本表不覆盖 Plan 07 的尚未确定隐私参数。实施 Plan 07 前仍需按目标设计再次取得用户确认。
