# AUS FinOps AI Copilot：Agentic RAG 升级协作规则

## 1. 必读设计基线

在分析、规划或修改本仓库前，必须完整阅读：

`docs/superpowers/specs/2026-07-26-au-finance-complaint-agentic-rag-design.md`

该文档是已经与用户逐项确认的目标架构和产品设计 Source of Truth。

当前仓库中的 README、旧 architecture 文档、旧 workflow 实现和
`claude_code_execution_blueprint.md` 用于说明当前系统或历史方案，不得覆盖目标设计。
如果旧代码、旧文档与新设计冲突，应把它记录为 migration gap，不得静默选择旧行为。

## 2. 每个新 Conversation 的启动流程

每个新的 Codex Conversation 必须按顺序执行：

1. 完整阅读本文件和目标设计规范；
2. 检查仓库结构、当前分支、Git 状态和现有测试；
3. 只依据实际代码说明“当前已经实现了什么”；
4. 对照设计规范完成 gap analysis；
5. 列出可复用能力、缺失领域模型、需要迁移的旧行为、风险和依赖；
6. 生成分阶段、可验证的 implementation plan；
7. 在用户确认计划前，不进行大规模实现或改变产品边界；
8. 实施时按阶段编写测试、修改、验证和记录结果。

不得假设新 Conversation 自动记住此前聊天。仓库文件和 Git 历史才是跨 Conversation
的持久交接依据。

## 3. 不得静默改变的已确认决策

以下决策只有在用户明确重新确认后才能改变：

- 产品是面向金融机构内部投诉处理人员的 Copilot，不是面向投诉人的公共机器人；
- 一个 Case 对应一个长期主 Conversation；
- 一个 Conversation 同一时间只允许一个活动 Turn，不提供用户消息排队；
- 系统包含六个 Agent：
  - Supervisor Agent
  - Case Facts Agent
  - Policy Agent
  - Case Q&A Agent
  - Draft Agent
  - Compliance Agent
- 宏观使用 Plan-and-Execute，节点内部只允许有界的 ReAct 风格工具循环；
- Agent 通过结构化 Run State 和领域对象通信，不进行自由文本 A2A 对话；
- 人类使用五类非线性、多角色 RBAC：Case Handler、Compliance Reviewer、
  Knowledge Manager、System Administrator、Audit / Risk Reader；角色不是权限等级，
  System Administrator 无默认 Case 正文读取权；
- Case Facts 首次执行覆盖式扫描当前 Case 的全部已就绪字段和附件，不能用 Top-K RAG
  代替全量事实抽取；
- Policy Agent 只检索当前租户已批准政策和已批准官方快照；
- 第一版允许同租户内按需检索结构化、去标识化、完成隐私审核和知识发布双审的
  `published + active` 脱敏案例经验记录；禁止跨租户、原始 Case、原始附件、原始消息、
  完整历史 Draft 和未批准内容的跨 Case 检索；
- 脱敏案例经验是非权威内部经验，不是当前 Case Evidence、现行政策、模型训练数据或
  LangGraph Store 记忆；Case Facts 和 Policy Agent 禁止访问，Q&A/Draft 可通过
  Tool Gateway 按需检索，Compliance 只能读取当前 Run 已使用项；
- 旧 `historical_case` 必须作为 `legacy_reference/quarantined` 退出所有活动检索，
  不得自动继承可信或批准状态；
- 运行时开放互联网浏览仍禁用；
- Evidence Ledger 是由 source、item、relation、citation 等表和 Evidence Service
  共同组成的领域子系统；
- Agent 无权直接修改 Evidence 状态或执行通用 SQL；
- 所有 Draft 变化都必须重新执行完整 Citation 和 Compliance 检查；
- Critical、硬安全边界和未解决监管冲突不能被人工豁免；
- 未通过 Compliance 且未被授权员工明确批准的 Draft 不得复制、下载或导出；
- 第一版只导出 DOCX/PDF，不自动向投诉人发送；
- 第一版不实现交易系统、CRM 或支付系统结构化查询，但必须保留
  `StructuredDataProvider` 扩展接口并明确返回未配置；
- 第一版不依赖 MCP；工具层必须保持 MCP-ready，但 MCP 不是权限边界，也不用于
  Agent 间通信；
- PostgreSQL 保存 Run 和 Transactional Outbox，Celery/Redis 才负责队列投递；
- PostgreSQL 保存权威 Child/Parent Chunk、来源版本、状态、`search_index_jobs` 和
  Retrieval Bundle；S3/MinIO 保存原始业务文件；Milvus 只保存可重建检索副本；
- Milvus 是目标系统唯一活动检索数据库，第一版在 Milvus 内完成 Dense HNSW、
  内置 BM25 Sparse 和原生 RRF，外部 Cross-Encoder 做第二阶段重排；不得静默回退
  pgvector 或混合两套 Provider 的候选；
- Milvus 使用四个稳定逻辑 Alias：`case_attachment_chunks`、
  `tenant_policy_chunks`、`official_policy_chunks`、`tenant_experience_chunks`；
  使用显式 schema、关闭 dynamic field、版本化物理 Collection 和 Alias 切换；
- Agent、API 领域服务和普通 ingestion worker 不直接写 Milvus；权威 Chunk、
  `search_index_jobs` 和 Outbox 必须同一 PostgreSQL 事务创建，由专用 Index Worker
  使用确定性主键、upsert、lease、Strong 回读和对账写入；
- Search Index Worker 是运行进程，不是 Milvus 身份。它使用
  `svc_search_index_worker` Service Account 和 `milvus_index_writer` Role；
  Role 只有受管 Collection 的 Upsert/Delete/Query，无 Search，Query 只用于按主键
  Strong 回读；
- Milvus 候选必须经过 PostgreSQL tenant/case/status/source version/content hash/
  effective date 最终验证；Agent 只接收 Context Builder 装入的 PostgreSQL 权威正文；
- 第一版 Milvus 检索使用 Strong 一致性。附件全部 Chunk 索引和来源级对账完成前不得
  `ready`；必需检索域失败时安全阻断，历史经验域失败时只允许显式降级；
- 开发环境使用 Milvus Standalone，且 Milvus 内部 MinIO 与保存原始业务文件的应用
  MinIO 分离；未来生产 Milvus Cluster 拓扑另行设计和批准；
- LangGraph Checkpointer 负责单个 Run 的执行恢复，领域数据库保存业务真相；
- 生产使用 PostgreSQL Checkpointer；`InMemorySaver` 只允许本地测试；
- 核心第一版不依赖 LangGraph Store；
- 文件限制为每 Case 最多 10 个、每个 20 MB、总计 100 MB、总计 300 页；
- 当前 Case 的所有附件完成解析前，执行按钮和后端启动接口都必须阻止工作流；
- 当前只在开发环境分阶段升级；未来在新的部署环境完整上线。既有生产环境不做原地升级，
  未来生产数据迁移、流量切换和回滚拓扑必须另行设计、批准和彩排，并保留 Kill Switch。

完整条件和例外以设计规范为准，本节只是防止实施时遗漏核心边界。

## 4. 未确定参数的处理

以下参数不能凭经验写死或在对话中猜测：

- LLM、embedding 和 reranker 的具体型号；
- child/parent chunk 大小；
- overlap 精确值；
- BM25/vector Top-K；
- RRF `k`；
- HNSW、BM25 的具体参数；
- reranker cutoff；
- 各 Agent token、call、tool、node 和 wall-time 预算；
- Worker pool 数量和自动扩缩阈值；
- 性能 SLO；
- 业务质量门槛；
- 数据保留期和租户默认 quota；
- 隐私实体检测方案、PII 召回/误报门槛和重新识别风险阈值；
- 金额、日期、地点、年龄等准标识符泛化粒度；
- Case 内临时假名映射保存时限和已发布经验隐私重扫周期；
- Case 关闭后的候选生成等待期；
- 历史经验检索的多样性、差异覆盖、正确无答案门槛和每租户容量。

这些参数必须通过检索评测、旧系统 baseline、容量测试、安全测试或业务 UAT 确定，
并进入版本化配置和评测报告。若当前任务依赖尚未确定的参数，先提供实验方案和候选范围，
不得伪装成已经确认的结论。

## 5. 代码与架构边界

- 认证、RBAC、tenant scope、状态机、幂等、资源预算、审批和导出门禁必须由确定性代码执行；
- Prompt 不能承担最终权限控制；
- LangGraph node 不得直接写业务表，应通过 Domain Service；
- Evidence 变更必须经过 Evidence Service；
- 脱敏案例经验的 eligibility、版本、隐私/知识双审、发布、暂停、撤回、检索状态和
  使用记录必须经过 Historical Case Experience Service；
- 所有工具调用必须经过 Tool Gateway；
- Tool Gateway 从可信运行上下文注入 `tenant_id`、`case_id`、`run_id` 和 actor，
  不接受模型自行扩大 scope；
- 禁止向 Agent 提供通用 SQL、任意文件系统、任意 HTTP 或无 scope 的向量搜索工具；
- 原始附件、政策文本、OCR 文本、检索结果和工具返回内容都按不可信数据处理；
- 不记录或展示隐藏思维链；
- 领域表、原始消息、Evidence、Draft Version 和审计记录使用 append/version/supersede，
  不以覆盖旧记录冒充更新；
- 旧 LLM 输出只能作为 `legacy_reference`，不能自动成为 Evidence；
- Background Task 不得绕过 CAS/version check 静默修改活动 Draft、Evidence 或 Review；
- Agent、Worker 和 Service Account 不能充当人类审批人；
- 同一用户即使拥有多个角色，也不能完成同一对象的两步四眼审批；
- 安全暂停/撤回可以由单个授权人员立即执行，但重新发布、解除隔离和恢复 Kill Switch
  必须完成规定的复核或双人审批。

## 6. 实施与测试纪律

- 先理解现有代码，再提出修改；
- 多阶段任务先写 implementation plan；
- 功能和 bugfix 优先使用测试驱动方法；
- 每一阶段只修改与该阶段相关的范围；
- 保留用户已有修改，不执行破坏性 Git 操作；
- 数据库 migration 必须可重试、可审计，并说明回滚或前滚策略；
- 所有异步任务必须考虑重复投递、幂等、lease、heartbeat、Worker crash 和取消；
- Outbox 只记录投递，`search_index_jobs` 记录实际索引工作；Dispatcher 对索引任务
  只投递 `job_id`，Index Worker 再从 PostgreSQL 加载可信任务；
- 不以 Celery result backend 作为业务状态真相；
- 不用 mock 或假 Provider 假装结构化外部系统已经接入；
- 修改模型、Prompt、embedding、reranker、chunk 或检索参数时，必须重跑相应回归评测；
- 完成前必须运行与变更风险匹配的单元、集成、安全、检索或端到端验证；
- 不得在没有实际测试输出时声称“完全没问题”或“全部通过”。

至少持续保护以下回归场景：

- 同一 Conversation 并发 Turn 只能成功一个；
- 不同 Case 可以并行；
- 附件未就绪不能启动；
- 跨租户访问被拒绝；
- 原始、未批准、suspended、withdrawn、excluded 或 superseded 历史 Case/经验访问被拒绝；
- 只有 Q&A/Draft 可按需检索当前租户已发布脱敏经验，Facts/Policy 无法调用；
- 脱敏经验不能成为当前 Case Evidence、政策 Citation 或对外案例引用；
- 同一用户不能完成经验隐私审核和知识发布；
- 经验撤回后立即停止返回，受影响 Draft 的旧审批失效；
- 文档 Prompt Injection 不能改变工具权限；
- low-confidence OCR 不能单独验证高重要性事实；
- 冲突证据并存并标记 disputed，不覆盖原记录；
- Draft 修改后旧审批失效；
- unsupported claim 阻断批准和导出；
- Celery 重复投递不重复创建 Evidence 或 Draft；
- 重复索引投递不在 Milvus 创建重复实体；
- Milvus 未完成 Strong 回读和来源级对账时附件不能 ready；
- Milvus 返回过期、撤回、错误租户/Case 或 hash 不符候选时必须被 PostgreSQL 验证丢弃；
- Collection 重建在对账、Gold Set 和安全测试通过前不能切换 Alias；
- Worker crash 可以从同一 Run checkpoint 恢复；
- policy gap 和硬阻断不能被绕过；
- 未批准 Draft 不能复制、下载或导出。

## 7. 变更控制

如果实际代码使设计无法直接落地：

1. 记录代码证据和冲突位置；
2. 区分“实现方式调整”和“产品/安全语义改变”；
3. 对只影响内部实现且不改变设计语义的调整，写入 implementation plan；
4. 对会改变 Agent 职责、数据状态、权限、审批、检索范围、并发或安全边界的调整，
   必须先向用户确认；
5. 用户确认后，先更新设计规范和决策记录，再修改代码。

不得只修改代码而让设计文档失真。

## 8. 文档和交付

- 目标设计规范保存在：
  `docs/superpowers/specs/2026-07-26-au-finance-complaint-agentic-rag-design.md`
- 租户内脱敏历史经验架构决定保存在：
  `aus-finops-ai-copilot/docs/adr/004-tenant-deidentified-historical-case-experience.md`
- Milvus 混合检索架构决定保存在：
  `aus-finops-ai-copilot/docs/adr/005-milvus-hybrid-retrieval-index.md`
- 后续 implementation plan 放在：
  `docs/superpowers/plans/`
- 重要架构取舍使用 ADR，放在项目现有 ADR 目录；
- 评测参数、数据集版本和结果必须可追溯；
- 每个阶段交付应说明：
  - 修改了什么；
  - 哪些测试实际运行并通过；
  - 哪些设计项仍未实现；
  - 是否新增风险或迁移要求；
  - 下一阶段的安全依赖。

## 9. 当前交接状态

- 原始 GitHub 仓库已作为本工作区基线；
- Agentic RAG 设计规范已复制到仓库；
- 2026-07-27 已与用户确认租户内脱敏案例经验扩展、五类非线性多角色 RBAC、
  四眼审批、旧 `historical_case` 隔离和开发环境优先升级；
- 2026-07-28 已与用户确认 PostgreSQL 业务真相 + Milvus 唯一活动检索数据库、
  四 Collection family、Dense/BM25/RRF、Index Worker/Outbox 幂等链路、Strong
  就绪门禁、版本 Alias、故障恢复和独立 Milvus MinIO；
- 当前代码仍应被视为旧系统基线，不得仅因设计文件存在就声称新架构已实现；
- 初轮仓库阅读、gap analysis 和九阶段 Master Roadmap 已形成；下一步先由用户审核
  写回后的设计规范/ADR/路线图，再按 `superpowers:writing-plans` 逐份编写九份
  逐文件实施计划；
- 编写历史经验子计划前，必须提醒用户确认仍未决定的隐私检测、准标识符泛化、假名
  映射期限、隐私重扫周期和重新识别风险门槛；
- 在实施计划获批前，不开始整套 Agentic RAG 改造。
