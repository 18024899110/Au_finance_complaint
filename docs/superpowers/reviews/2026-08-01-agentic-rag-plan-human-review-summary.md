# AUS FinOps AI Copilot 升级计划人工审核摘要

**日期：** 2026-08-01

**当前阶段：** 实施前最终人工审核；业务代码尚未开始改造

**用途：** 帮助用户快速审核九份实施计划，不替代设计规范或逐文件计划

## 1. 审核这份文件意味着什么

批准这份摘要，表示允许按 `Plan 01 → Plan 09` 的顺序在**开发环境**分阶段实施。

批准不表示：

- 批准生产上线、生产数据迁移、流量切换或原地升级；
- 批准任何尚未实验确定的模型、阈值、Top-K、Worker 数或 SLO；
- 一次性批准九个阶段的代码；每个阶段仍需“实施、自检、人工审核”后才能继续；
- 允许跳过权限、隐私、安全、对账、UAT、四眼审批或 Kill Switch；
- 允许实验程序、Agent、Worker 或 Service Account 自行批准或启用功能。

如本摘要与完整文档冲突，以以下顺序为准：

1. [目标设计规范](../specs/2026-07-26-au-finance-complaint-agentic-rag-design.md)
2. 对应的逐文件实施计划
3. [Master Roadmap](../plans/2026-07-27-au-finops-agentic-rag-master-roadmap.md)
4. 本摘要

## 2. 一句话理解目标系统

把现有投诉处理项目升级为金融机构内部使用的、受权限和审计约束的六 Agent Copilot：
附件与政策经过安全处理和可验证检索后，由 Agent 形成 Evidence、回答与 Draft，再经过
确定性 Citation/Compliance 检查和人类审批，最终只允许导出 DOCX/PDF。

```mermaid
flowchart LR
    INPUT["Case 附件 / 内部政策 / 官方快照"] --> SAFE["扫描、CDR、OCR、解析"]
    SAFE --> PG["PostgreSQL 业务真相"]
    PG --> OUTBOX["Outbox"]
    OUTBOX --> DISPATCH["Dispatcher / Celery"]
    DISPATCH --> MW["Milvus Worker"]
    MW --> MILVUS["Milvus 可重建检索副本"]
    MILVUS --> RETRIEVAL["领域检索服务"]
    PG --> RETRIEVAL
    RETRIEVAL --> CONTEXT["Context Builder"]
    CONTEXT --> AGENTS["六个 Agent"]
    AGENTS --> DOMAIN["Evidence / Draft / Compliance 服务"]
    DOMAIN --> HUMAN["人类审核与批准"]
    HUMAN --> EXPORT["DOCX / PDF"]
```

## 3. 必须保持不变的核心决定

### 产品与运行方式

- 产品面向金融机构内部投诉处理人员，不是投诉人使用的公共机器人。
- 一个 Case 对应一个长期主 Conversation。
- 同一 Conversation 同时只能有一个活动 Turn，不排队用户消息；不同 Case 可以并行。
- 当前只升级隔离开发环境；未来生产部署另行设计、批准和彩排。

### 六个 Agent

1. Supervisor Agent：制定并验证有限执行计划。
2. Case Facts Agent：首次覆盖式扫描当前 Case 全部已就绪字段和附件。
3. Policy Agent：检索当前租户已批准政策和已批准官方快照。
4. Case Q&A Agent：回答当前 Case 问题，可按规则查询同租户脱敏经验。
5. Draft Agent：根据当前 Run 已允许的 Evidence、政策和经验生成 Draft 候选。
6. Compliance Agent：检查 Citation、政策适用性、unsupported claim 和合规风险。

Agent 通过结构化 Run State 和领域对象协作，不自由文本互聊，也不能直接执行通用 SQL。

### 五类人类角色

- Case Handler
- Compliance Reviewer
- Knowledge Manager
- System Administrator
- Audit / Risk Reader

角色不是上下级。System Administrator 默认不能读取 Case 正文。同一自然人即使拥有多个
角色，也不能完成同一对象要求的两步四眼审批。

### 数据和检索

- PostgreSQL 保存业务真相、权威 Chunk、状态、Run、Outbox、索引任务和 Retrieval Bundle。
- 应用 MinIO/S3 保存原始业务文件。
- Milvus 是唯一活动检索数据库，只保存可以从 PostgreSQL 重建的检索副本。
- Milvus 使用 Dense HNSW + BM25 Sparse + RRF，外部 Cross-Encoder 做第二阶段重排。
- 不允许运行时回退 pgvector，也不允许混合 Milvus 与 pgvector 候选。
- Milvus 候选必须经过 PostgreSQL 的 tenant、Case、状态、版本、hash 和日期最终验证。
- Agent 只能接收 Context Builder 装入的 PostgreSQL 权威正文。

### Evidence、Draft 和历史经验

- Evidence Ledger 由 source、item、relation、citation 表和 Evidence Service 组成。
- Agent 只能提出建议，不能直接修改 Evidence 状态。
- Draft 每次变化都必须完整重跑 Citation 和 Compliance。
- 未通过检查并获得人类批准的 Draft 不能复制、下载或导出。
- 历史经验必须同租户、去标识化、隐私审核、知识审核、`published + active`。
- 历史经验不是 Evidence、政策、训练数据或对外案例引用。
- 只有 Q&A/Draft 可按需检索历史经验；Facts/Policy 禁止访问。

## 4. 九阶段审核表

| 阶段 | 主要交付 | 阶段硬门禁 | 人工审核重点 |
|---|---|---|---|
| Plan 01 平台安全 | 五类 RBAC、可信 actor/scope、审计、配置、Kill Switch、统一实验协议、Milvus 开发栈 | 跨租户拒绝；同人不能双审；管理员无正文权；版本兼容与最小权限通过 | 权限矩阵、Milvus 版本、代码风格和开发环境边界是否正确 |
| Plan 02 可靠运行时 | Conversation/Turn/Run、单活动 Turn、Outbox、Dispatcher、lease、checkpoint、SSE | 并发只能成功一个；重复投递不重复写；Crash 可恢复；SSE 可续传 | 状态机、幂等、取消和恢复是否符合预期 |
| Plan 03 附件与 Evidence | ClamAV、CDR、OCR、Child/Parent、索引任务、Milvus Worker、Evidence Service、OCR Gold Set | 附件未全部就绪不能运行；Strong 回读/对账失败不能 ready；低置信 OCR 不能单独证明高重要事实 | 文件限制、OCR 警告、Evidence 写权限和故障恢复 |
| Plan 04 政策与检索 | 内部/官方政策治理、三类检索 Alias、Dense/BM25/RRF/rerank、PG 最终验证、Retrieval Bundle | 未批准/过期/错误租户版本不返回；必需域故障阻断；不回退 pgvector；Alias 切换需双审与评测 | 政策审批/激活分离、官方白名单、检索结果质量和安全 |
| Plan 05 六 Agent Harness | 六 Agent、Plan-and-Execute、Tool/Model Gateway、Context Builder、预算与 checkpoint | 工具不能越权；节点 Crash 不重复写；预算耗尽安全终止；旧 graph 退出活动路径 | Agent 职责、工具白名单、模型候选和预算候选 |
| Plan 06 Draft/Compliance/Export | 不可变 Draft、Diff、Citation、Finding、修复、四眼审批、DOCX/PDF、语义 Gold Set | unsupported claim、policy gap、硬阻断不能批准/导出；任何修改使旧审批失效 | Draft 质量、Citation、Finding 严重度、审批职责和导出限制 |
| Plan 07 脱敏历史经验 | 候选生成、隐私处理、重新识别测试、隐私/知识双审、第四 Alias、撤回与失效 | 原始 Case 不可跨 Case 检索；同人不能双审；撤回立即停止返回；经验不能进入 Evidence | 执行前必须再次确认隐私参数；确认业务价值是否值得开启 |
| Plan 08 Web 工作区 | Agent、Reviewer、Knowledge、Admin、Audit 工作区；SSE、Diff、审批和导出 UI | UI 与后端权限一致；无权页面不请求数据；未批准 Draft 无复制/下载/导出 | 五类角色实际操作是否清楚、可用、不会误导 |
| Plan 09 系统验证与受控启用 | 全量安全/质量/容量/UAT、迁移和故障演练、Milvus 重建、pgvector 退役、最终证据包 | 缺证据的能力保持关闭；硬安全全通过；真实依赖不可用时不得用 fake 冒充；启用必须人工批准 | 最终证据、未决参数、残余风险、Kill Switch 和是否允许开发启用 |

## 5. 需要实验决定、现在不应批准具体数值的内容

| 类别 | 包含内容 | 决定依据 |
|---|---|---|
| 模型 | LLM、fallback、embedding、reranker | 六 Agent 评测、检索 Gold Set、数据处理要求、质量、延迟和成本 |
| 检索 | Child/Parent、overlap、Top-K、HNSW、BM25、RRF、cutoff | 固定 baseline、锁定留出集、安全切片和 UAT |
| Agent 预算 | token、call、tool、node、replan、wall-time | 正确性、预算耗尽行为、延迟和成本 |
| Worker/性能 | batch、并发、timeout、重试、Worker pool、autoscaling、SLO | 容量矩阵、队列积压恢复、租户公平性和资源上限 |
| OCR | OCR 质量与可疑内容阈值 | Document/OCR Gold Set、错误率、Locator、置信度和硬安全 |
| 业务质量 | 检索、Facts、Policy、Q&A、Draft、Compliance 门槛 | 自动评测切片 + 五类角色 UAT |
| 隐私经验 | PII 检测、准标识符泛化、重新识别门槛、假名时限、重扫周期 | 隐私 Gold Set、攻击集、语义保真和隐私/风险批准 |
| 生命周期 | Case 关闭等待期、保留期、tenant quota、经验容量 | 法务/隐私候选范围、容量测试、业务 UAT |

第一版官方资料正文变化全部人工审批，自动批准状态固定为 `disabled_by_design`，不是待选
阈值。没有实验或审批证据时，相应能力必须保持关闭。

## 6. 一旦出现就应拒绝该阶段的红线

- 使用 Prompt 代替 RBAC、tenant scope、审批、状态机或导出门禁。
- Agent、Worker、Service Account 或测试程序充当人类审批人。
- Agent 获得通用 SQL、任意文件系统、任意 HTTP 或无 scope 向量搜索工具。
- Case Facts 首次扫描用 Top-K 代替当前 Case 全量事实覆盖。
- 未完成附件安全处理、索引 Strong 回读和来源对账就标记 `ready`。
- Milvus 失败后静默回退 pgvector，或混合两者候选。
- 只相信 Milvus metadata，不做 PostgreSQL 最终验证。
- 将旧政策、旧 `historical_case` 或旧 LLM 输出自动继承为可信内容。
- 将原始 Case、附件、消息、Draft 或未批准内容用于跨 Case 检索。
- Draft 改动后复用旧 Citation、Compliance 或人类批准。
- 用平均质量分覆盖跨租户、隐私、Prompt Injection、硬合规或法律失败。
- 用 mock/fake 声称 Milvus、OCR、文件安全或外部结构化系统已经真实接入。
- 为了“代码简洁”删除权限、审计、幂等、事务、恢复、隐私或测试逻辑。
- 在本计划授权下操作既有生产环境或执行生产切流。

## 7. 每阶段提交给用户的固定审核包

每个 Plan 完成后只需审核以下内容，不要求重新阅读全文：

- [ ] 本阶段修改的文件清单和一句话用途；
- [ ] 对照本摘要列出的阶段目标和硬门禁；
- [ ] 实际运行的测试命令、通过数、失败数、skip/xfail；
- [ ] 使用真实服务还是测试替身，哪些能力仍未配置；
- [ ] 数据库 migration 是否可重试、如何前滚修复；
- [ ] 是否新增权限、状态、接口、后台任务或数据保留风险；
- [ ] 是否保留了用户原有修改，是否存在无关工作区变化；
- [ ] 代码是否简洁、可读、单一职责，是否存在重复实现或无价值包装；
- [ ] 仍未实现和仍被关闭的能力；
- [ ] 下一阶段依赖及进入下一阶段的风险。

审核结论只能是：

- `批准进入下一阶段`；
- `有条件批准：先完成列出的修正`；
- `拒绝：退回当前阶段修改`。

## 8. Plan 07 前必须再次单独确认

在开始历史经验实现前，必须再次向用户确认：

- 隐私实体检测候选方案；
- 金额、日期、地点、年龄等准标识符泛化候选粒度；
- 临时假名映射最大保存时限候选；
- 已发布经验隐私重扫周期候选；
- 重新识别风险门槛和攻击集；
- Case 关闭后候选等待期；
- 历史经验是否仍值得在第一版启用。

未确认时，历史经验生成、发布和检索保持关闭，不影响其他已通过能力继续实施。

## 9. 当前人工批准项

当前只需要决定：是否批准从 Plan 01 开始开发环境实施。

- [ ] 批准 Plan 01 开始实施；完成后返回本文件第 7 节格式的审核包。
- [ ] 暂不批准；需要先修改以下内容：`______________________________`

本次批准不自动批准 Plan 02，也不批准任何实验参数、开发 feature 启用或生产部署。
