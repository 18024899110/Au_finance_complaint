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
- 政策版本的人工 `approval_status` 与技术 `activation_status` 必须分离；人工审批
  立即形成不可变审计，但新版本完成 staged 索引、Strong 回读和来源级对账前不得激活，
  旧活动版本在原子切换前继续服务；
- 旧 `policy`、`product_terms`、`manual` 等知识库文档必须迁移为
  `legacy_reference/quarantined`，不自动处理、不进入 Milvus、不继承批准状态；只有
  Knowledge Manager 显式重新处理并由不同 Compliance Reviewer 批准后才能检索；
- 第一版允许同租户内按需检索结构化、去标识化、完成隐私审核和知识发布双审的
  `published + active` 脱敏案例经验记录；禁止跨租户、原始 Case、原始附件、原始消息、
  完整历史 Draft 和未批准内容的跨 Case 检索；
- 脱敏案例经验是非权威内部经验，不是当前 Case Evidence、现行政策、模型训练数据或
  LangGraph Store 记忆；Case Facts 和 Policy Agent 禁止访问，Q&A/Draft 可通过
  Tool Gateway 按需检索，Compliance 只能读取当前 Run 已使用项；
- 旧 `historical_case` 必须作为 `legacy_reference/quarantined` 退出所有活动检索，
  不得自动继承可信或批准状态；
- 运行时开放互联网浏览仍禁用；
- 官方政策来源白名单由 System Administrator 在受控管理界面维护；新增、修改或重新
  启用必须由两名不同自然人身份的 System Administrator 四眼审批，单个授权管理员可以
  立即暂停来源；白名单管理权限不授予政策正文或 Case 正文读取权；
- 官方同步内容哈希完全相同时只记录同步收据；第一版任何正文变化都必须由有权限的
  Compliance Reviewer 人工批准后才能检索，自动批准策略接口保留但默认禁用；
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
- Alias 激活必须由两名不同自然人身份、持有明确 Collection 激活权限的 Knowledge
  Manager 完成四眼审批；`svc_milvus_collection_admin`、System Administrator、
  Worker 和其他 Service Account 只可执行已批准的技术切换，不能充当审批人；人工审批
  不能覆盖对账、Gold Set 或硬安全失败；
- Agent、API 领域服务和普通 ingestion worker 不直接写 Milvus；权威 Chunk、
  `search_index_jobs` 和 Outbox 必须同一 PostgreSQL 事务创建，由专用 Milvus Worker
  使用确定性主键、upsert、lease、Strong 回读和对账写入；
- Milvus Worker 是本项目负责索引写入的运行进程，不是 Milvus Server。它使用
  `svc_milvus_worker` Service Account 和 `milvus_index_writer` Role；
  Role 只有受管 Collection 的 Upsert/Delete/Query，无 Search，Query 只用于按主键
  Strong 回读；
- Milvus 候选必须经过 PostgreSQL tenant/case/status/source version/content hash/
  effective date 最终验证；Agent 只接收 Context Builder 装入的 PostgreSQL 权威正文；
- Retrieval Bundle、Run State、checkpoint 和普通日志不保存原始或改写 query 文本；
  保存租户隔离的输入/Attempt HMAC fingerprint、结构化 request signature、Attempt
  父子关系和无正文改写原因；第一版不启用跨请求语义缓存；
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

所有参数实验必须使用 Plan 01 建立的统一实验协议：按 Case/附件/来源版本分组隔离
调参与锁定留出集，预注册候选空间、主次指标、硬门禁、停止/平局规则；随机模型记录
预实验方差、重复试验和置信区间；延迟/容量记录预热、冷/热路径和重复；高风险人工标签
记录评分规则、独立判断、分歧和追加式裁决。不得在查看锁定留出集后继续扩大候选空间，
不得用平均指标覆盖硬安全、法律、隐私或数据处理失败。

Plan 03 必须生产版本化 Document/OCR Gold Set 与质量报告，Plan 06 必须生产版本化
Draft/Compliance Gold Set 与语义质量报告，Plan 09 只汇总并验证这些报告及协议绑定。
第一版官方资料正文变化全部人工审批；自动批准参数登记为 `disabled_by_design`，不得用
通用配置或环境变量启用。

## 5. 代码与架构边界

- 认证、RBAC、tenant scope、状态机、幂等、资源预算、审批和导出门禁必须由确定性代码执行；
- Prompt 不能承担最终权限控制；
- LangGraph node 不得直接写业务表，应通过 Domain Service；
- Evidence 变更必须经过 Evidence Service；
- 脱敏案例经验的 eligibility、版本、隐私/知识双审、发布、暂停、撤回、检索状态和
  使用记录必须经过 Historical Case Experience Service；
- 所有工具调用必须经过 Tool Gateway；
- 旧 `POST /retrieval/search` 通用前端接口必须退出活动路径并返回 `410 Gone`；普通
  前端不得直接选择 Collection、scope、过滤或 Top-K，检索评测使用独立内部命令；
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
- 代码风格必须简洁、清晰、易读：使用准确领域命名和单一职责的小型单元，复用已有
  Domain Service/Provider/Gateway/schema/repository 边界，减少重复分支、重复转换、纯转发
  包装和没有已确认用途的抽象；
- 不以减少行数为目标写晦涩表达式、隐式副作用或过度通用的辅助层。注释解释“为什么”，
  测试名称和断言直接表达业务场景；遵循仓库现有 formatter、linter、类型和 import 规则；
- “简洁”不得省略认证、租户隔离、审计、状态检查、幂等、事务、错误处理、恢复、隐私
  保护或测试；这些边界所需的显式代码不属于应删除的冗余；
- 每一阶段只修改与该阶段相关的范围；
- 保留用户已有修改，不执行破坏性 Git 操作；
- 数据库 migration 必须可重试、可审计，并说明回滚或前滚策略；
- 所有异步任务必须考虑重复投递、幂等、lease、heartbeat、Worker crash 和取消；
- Outbox 只记录投递，`search_index_jobs` 记录实际索引工作；Dispatcher 对索引任务
  只投递 `job_id`，Milvus Worker 再从 PostgreSQL 加载可信任务；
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
  四 Collection family、Dense/BM25/RRF、Milvus Worker/Outbox 幂等链路、Strong
  就绪门禁、版本 Alias、故障恢复和独立 Milvus MinIO；
- 2026-07-29 已与用户确认 Alias 激活采用两名不同 Knowledge Manager 四眼审批，
  Collection Admin Service Account 仅执行技术切换；
- 2026-07-29 已与用户确认官方来源白名单由 System Administrator 管理，新增、修改、
  重新启用采用两名不同 System Administrator 四眼审批，单个管理员可立即暂停；
- 2026-07-29 已与用户确认官方快照哈希相同不新建内容版本；正文变化第一版均需
  Compliance Reviewer 人工批准，自动批准默认禁用；
- 2026-07-29 已与用户确认旧政策类知识文档统一隔离为
  `legacy_reference/quarantined`，不自动重处理或继承可信状态；
- 2026-07-29 已与用户确认旧通用 `POST /retrieval/search` 接口返回 `410 Gone`，
  正式检索仅通过领域化服务和 Tool Gateway，评测走独立内部命令；
- 2026-07-29 已与用户确认政策审批状态与技术激活状态分离，旧版本服务到新版本完成
  Milvus 验证并原子切换为止；
- 2026-07-30 已与用户确认 Retrieval Bundle 不保存原始/改写 query 文本，改用租户
  隔离 HMAC 指纹、结构化请求签名和 Attempt 关系，第一版不启用跨请求语义缓存；
- 旧目录 `aus-finops-ai-copilot/` 已于 2026-12-06 按用户决定移出仓库，其最终状态保存在
  本地分支 `backup/pre-greenfield-legacy`；当前实现目标是 `aus-finops-ai-copilot-greenfield/`，
  不得把 Greenfield 已实现切片误称为全部产品能力已启用；
- 初轮仓库阅读、gap analysis、Master Roadmap 和九份逐文件实施计划均已完成并由用户
  逐份确认；最终跨计划一致性审查保存在
  `docs/superpowers/plans/2026-07-31-agentic-rag-cross-plan-consistency-review.md`；
- 2026-08-01 已补齐统一实验协议、来源分组的锁定留出/统计/人工标注规则、Plan 03
  Document/OCR 评测生产者和 Plan 06 Draft/Compliance 语义评测生产者；Plan 09 参数登记、
  UAT 和最终门禁必须验证这些报告的协议/数据/配置哈希；
- 2026-08-01 已增加全局代码风格约束：简洁、可读、准确命名、单一职责、复用既有边界并
  减少无价值冗余，但不得以简洁为由删除确定性安全、审计、事务、恢复或测试逻辑；
- 第一版官方资料小变更自动批准在参数登记中必须为 `disabled_by_design`，不是待猜测的
  数值阈值；未来启用需要另行设计和批准；
- 用户已批准继续按 Greenfield 最终交付目标实施，并确认 `users.display_name` 使用 migration，
  GPT-5.6 Terra、`text-embedding-3-large`、`BAAI/bge-reranker-v2-m3` 作为评测候选；这些
  候选仍须绑定 Plan 01 协议和锁定留出集，不能直接激活；Docker Desktop 已登录。
- 用户已确认历史经验隐私初始策略：隐私审核与不同人的知识发布双审、临时假名映射最长
  24 小时、已发布经验每 90 天重扫、无法排除重新识别风险时拒绝并隔离。Plan 07 仍须通过
  Gold Set、攻击测试和正式门禁后才能启用。
- 2026-08-23 Greenfield 已完成 `0039_user_display_name`、SessionProjection、开发专用
  HttpOnly session bridge、BFF mutation/CSRF/Origin 门禁、授权 Web 垂直切片、受控写操作
  入口和审计 Case scope 投影；最新 Docker Compose 全量回归为 `786 passed, 0 failed,
  0 errors, 0 skipped in 148.82s`，JUnit 为
  `aus-finops-ai-copilot-greenfield/artifacts/private/full-suite-after-a11y-compose-20260823.xml`；
  Web 契约测试为 `15 passed`，ESLint、TypeScript 和 Next production build 通过。默认
  bundled Chromium 原有安全套件和新增 Axe 可访问性安全套件合计 `24 passed`，JUnit 为
  `aus-finops-ai-copilot-greenfield/apps/web/artifacts/private/web-browser-junit-chromium-a11y-20260823.xml`。
  整体仍为 `not_ready_for_feature_activation`；Gotenberg、认证浏览器角色矩阵、真实故障
  注入、正式 Agent/Milvus Alias 和历史经验仍等待各自的实验、安全、外部依赖和人工审批。
- 2026-08-22 未认证浏览器安全失败态已在五个主要 Web 页面和 `390 x 844` 视口验收通过；
  Next development 使用 `.next-dev`、production build 使用 `.next`，避免构建缓存互相覆盖。
- 2026-08-23 已加入固定 `@playwright/test@1.62.1`、`@axe-core/playwright@4.13.0` 和
  浏览器安全/可访问性测试配置；默认 bundled Chromium 的 24 项未认证门禁通过。认证
  角色矩阵、故障注入和完整视觉/辅助技术验收仍未完成。
- 2026-08-24 Greenfield 开发依赖全量回归基线为 `799 passed, 0 failed, 0 errors,
  1 skipped, 1 deselected in 78.50s`，JUnit 为
  `aus-finops-ai-copilot-greenfield/artifacts/private/full-suite-final-live-local-operator-20260824.xml`；
  唯一 skip 是需要显式授权的隔离 EICAR 实时恶意样本门禁。Ruff、Mypy（376 source files）、
  Web 契约 15 项、ESLint、TypeScript、Next production build 和 bundled Chromium
  Playwright + Axe 24 项均通过；最新浏览器 JUnit 为
  `aus-finops-ai-copilot-greenfield/apps/web/artifacts/private/web-browser-junit-final-20260824.xml`。
- 2026-08-24 已在当前 Docker Compose healthy 服务、真实开发 PostgreSQL、应用 MinIO 和文件安全 profile 下复核全量：
  `799 passed, 0 failed, 0 errors, 1 skipped, 1 deselected in 68.24s`，JUnit 为
  `aus-finops-ai-copilot-greenfield/artifacts/private/full-suite-final-live-audit-20260824.xml`；唯一 skip 是需要显式授权的隔离 EICAR 实时恶意样本。Web 契约 `15 passed`、Playwright + Axe `24 passed`、ESLint、TypeScript、生产构建、Ruff 和 Mypy（375 source files）再次通过。该复核不改变 `not_ready_for_feature_activation` 或任何正式启用门禁。
- 2026-08-24 Plan 06 最终复核中，`verify_plan06_gates.py` 为 `22 passed`、Agent capability verifier 为 `5 passed`；导出 capability 仍因缺少已批准 Docker renderer 及真实 DOCX/PDF crash/artifact publish 证据保持关闭。
- 2026-08-24 用户授权 EICAR 后，文件安全专项 `8 passed`，完整真实依赖 Python 回归 `800 passed, 0 failed, 0 errors, 1 deselected in 66.47s`，JUnit 为
  `aus-finops-ai-copilot-greenfield/artifacts/private/full-suite-final-live-authorized-20260824.xml`；此前唯一 EICAR skip 已实际执行并通过。该结果不改变 `not_ready_for_feature_activation` 或其他正式启用门禁。
- 2026-08-24 新增 `aus-finops-ai-copilot-greenfield/docs/最终验收清单.md`，作为中文说明书和 Plan 09 之间的简版人工交接索引；它只汇总证据与硬门禁，不替代设计规范，也不改变启用状态。
- 2026-08-24 新增人工审批/生产演练模板、文档契约和机器可读状态验证器后，当前工作树在授权 EICAR 与真实开发依赖下的最终交付回归为 `806 passed, 0 failed, 0 errors, 1 deselected in 68.27s`，JUnit 为
  `aus-finops-ai-copilot-greenfield/artifacts/private/full-suite-final-delivery-current-20260824.xml`。该结果仍不改变 `not_ready_for_feature_activation`。
- 2026-08-24 新增开发专用 `scripts/bootstrap_local_operator.py` 与中文使用说明书的本地
  会话步骤：仅 `development` 环境可创建本地单角色操作员，正常登录使用服务端 opaque session
  （absolute 30 天、idle 12 小时）；旧 token 默认不签发，仅保留迁移兼容 bridge，`staging`/
  `production` 硬拒绝。它不构成生产身份管理、正式认证或任何功能启用。
- 2026-08-25 用户确认身份与账户治理方向：未认证用户先进入登录页；开发环境实现受控本地
  登录/注册，未来生产接企业 OIDC/SAML；注册使用可撤销、过期、限次且仅保存验证值的
  Tenant 邀请码，默认仅创建 `case_handler`；其他角色走不同自然人 System Administrator
  四眼审批；System Administrator 管理身份而不成为可绕过 Case scope、审计或四眼规则的
  全能账户。固定 15 分钟开发 token 不再是正常登录路径，旧 bridge 待受控会话链路验证后退役。
- 2026-08-26 已完成开发认证收尾：正常登录使用服务端 opaque session（absolute 30 天、idle
  12 小时），删除独立的 `LOCAL_TOKEN_MAX_LIFETIME_SECONDS` 配置；旧 `--issue-token` 仅保留
  迁移兼容用途。认证定向 `8 passed`，Python 全量 `778 passed, 36 skipped, 1 deselected`，
  Ruff/Mypy、Web TypeScript/ESLint/Next build 均通过；整体仍保持 `not_ready_for_feature_activation`。
