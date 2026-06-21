# AUS FinOps AI Copilot 中文项目文档
## 面向澳洲金融行业的企业级应用式 AI Agent 平台
### 版本：v1.0
### 读者：项目所有者 / 求职者本人
### 目标：作为可写入澳洲简历、用于面试展示、并可真正落地实施的企业级项目方案

---

# 1. 项目定位

这个项目不是学生 demo，也不是普通的“聊天机器人 + RAG”。

它的定位是：

**一个面向澳洲金融机构内部运营团队的企业级 AI 投诉处理与合规辅助平台。**

适用场景包括：
- 银行
- 保险公司
- 借贷平台
- 财富管理平台
- Superannuation 运营团队
- 受监管的 FinTech

这个系统的主要作用是：

1. 接收客户投诉案件
2. 自动识别投诉类型和风险等级
3. 检索相关内部政策、产品条款、历史案例
4. 通过 agent 工作流完成分析与回复草稿生成
5. 对引用和证据进行校验
6. 将高风险案件路由给人工审核
7. 保留完整审计日志和可观测性记录

---

# 2. 为什么这个项目适合写进澳洲简历

这个项目强，不是因为它“用了 AI”，而是因为它展示了：

- 你理解真实企业业务场景
- 你理解受监管行业的要求
- 你能把 AI 嵌入到真实业务流程中
- 你知道什么时候该用 agent，什么时候不能乱用
- 你能做企业级全栈系统，而不是只会调模型 API

这个项目对澳洲应用式 AI 工程岗位尤其有说服力，因为它体现了以下能力：

## 2.1 企业场景理解
不是做泛泛的助手，而是做一个清晰的业务流程系统。

## 2.2 应用式 AI 工程能力
不是只做 prompt，而是做：
- 检索
- agent orchestration
- 引用校验
- 风险护栏
- 评测
- 可观测性

## 2.3 工程落地能力
体现：
- FastAPI 后端
- PostgreSQL/pgvector
- Redis
- LangChain
- LangGraph
- React/Next.js
- AWS 架构设计
- 审计与权限模型

## 2.4 企业可信度
这个项目不是“看起来像能用”，而是“设计上就像一个企业内部系统”。

---

# 3. 项目核心业务问题

澳洲金融机构每天会收到大量客户投诉，例如：

- 费用争议
- 转账问题
- 退款争议
- 理赔争议
- hardship / 财务困难相关诉求
- 客服响应不一致
- 产品条款理解争议
- 欺诈/身份盗用疑似案件
- 可能上升到 AFCA 或内部升级处理的案件

传统处理方式常见问题：

- 需要人工翻大量内部政策
- 回复口径不一致
- 很难快速找到可引用依据
- 容易遗漏高风险案件
- 审计和复盘成本很高
- 大模型容易“说得像对但其实没依据”

因此这个系统的目标不是替代人，而是：

**帮助内部运营人员更快、更稳、更有依据地处理投诉案件。**

---

# 4. 项目目标

## 4.1 业务目标
- 缩短投诉处理时间
- 提高回复一致性
- 提高证据引用质量
- 降低高风险错误回复概率
- 让审核流程更清晰
- 提高团队处理效率和可审计性

## 4.2 技术目标
- 构建企业级 AI 工作流系统
- 展示 LangGraph 的有状态流程编排能力
- 展示 LangChain 的工具调用与结构化输出能力
- 展示 LangSmith 的 tracing / evaluation / observability 能力
- 展示完整全栈产品能力
- 展示生产级架构设计思维

---

# 5. 项目不是一个什么系统

为了防止项目走偏，必须明确：

这个项目不是：
- 一个普通问答机器人
- 一个“上传 PDF 然后聊天”的文档助手
- 一个只有 `/chat` API 的 demo
- 一个只有漂亮前端但后端空心的作品集项目
- 一个模型自由发挥、缺少控制边界的 agent 演示

这个项目必须是：
- 有明确输入输出
- 有数据模型
- 有权限边界
- 有审计日志
- 有人工审核机制
- 有 grounded generation
- 有可追溯引用
- 有生产部署设计

---

# 6. 产品整体功能概览

系统分成几个主要模块：

## 6.1 投诉 Intake 工作台
内部操作员可以：
- 创建新案件
- 粘贴投诉文本
- 上传附件
- 填写元数据
- 标记投诉渠道、产品线、紧急程度、脆弱客户相关标识

## 6.2 案件 Triage / 分诊面板
系统自动给出：
- 投诉类别
- 可能涉及的产品领域
- 风险标签
- 简要案件总结
- 是否需要人工审核
- SLA 优先级建议

## 6.3 知识证据面板
系统展示：
- 检索到的内部政策片段
- 产品条款片段
- 历史案例片段
- 每段证据的来源、版本、标签

## 6.4 回复草稿工作区
系统生成：
- 结构化案件摘要
- 分析结论
- 推荐处理口径
- 回复草稿
- 证据引用
- 风险提示

## 6.5 Review / 审核与升级流程
审核人可以：
- approve
- reject
- request redraft
- 留下评论
- 升级给 specialist / legal / complaints team

## 6.6 审计与追踪视图
系统能查看：
- workflow run 过程
- 调用了哪些工具
- 检索了什么文档
- 生成了哪些引用
- 哪些步骤触发了风险检查
- 哪个 reviewer 做了什么操作

---

# 7. 为什么必须用 LangGraph + LangChain + LangSmith

## 7.1 LangGraph 的作用
LangGraph 不是为了“看起来高级”，而是因为这个项目是一个：

- 多步骤
- 有状态
- 需要中断/恢复
- 需要人工审核
- 需要有条件跳转
- 需要持久化流程状态

的企业工作流系统。

它适合做：
- ingest
- classify
- retrieve
- analyze
- draft
- verify
- review routing
- finalize

这类有明确节点和状态流转的系统。

## 7.2 LangChain 的作用
LangChain 不是主骨架，而是辅助你实现：
- tools
- model integration
- retriever abstraction
- prompt templates
- structured outputs
- schema validation

也就是说：
**LangGraph 管流程，LangChain 管模型与工具层。**

## 7.3 LangSmith 的作用
LangSmith 不是拿来实现 agent 本体的，而是拿来做：
- tracing
- 运行过程可视化
- tool call 追踪
- evaluation
- regression 对比
- 线上问题排查

这会极大提高项目的企业可信度。

---

# 8. Agent 在这个项目中的正确使用方式

这个项目一定要用 agent，但不能乱用。

## 8.1 agent 适合负责的内容
agent 可以负责：
- 判断还需要哪些信息
- 决定调用哪些检索工具
- 判断当前证据是否足够
- 判断是否存在政策冲突
- 决定是否建议升级审核
- 基于证据起草结构化草稿

## 8.2 agent 不应该负责的内容
这些必须交给确定性后端逻辑：
- 权限控制
- tenant 隔离
- 最终引用硬校验
- 审计日志写入
- 安全文档分级控制
- 最终是否允许出站
- reviewer 权限校验

这样才能体现你理解企业 AI 不是把所有东西都交给模型。

---

# 9. 系统总体架构

建议整体分为：

## 9.1 前端层
技术栈：
- Next.js
- React
- TypeScript
- Tailwind / shadcn/ui

主要页面：
- Dashboard
- Case List
- Case Detail
- Review Queue
- Document Library
- Admin / Evaluation 页面

## 9.2 API 层
技术栈：
- FastAPI
- Pydantic
- SQLAlchemy
- Alembic

职责：
- REST API
- 鉴权边界
- 业务服务编排
- workflow 触发
- review 动作处理
- citations 查询与验证接口

## 9.3 Worker / 异步任务层
技术栈：
- Celery 或 RQ
- Redis / SQS

职责：
- 文档解析
- chunking
- embedding 生成
- 向量索引
- 异步评测任务
- 批量 ingestion

## 9.4 数据层
技术栈：
- PostgreSQL
- pgvector
- Redis

职责：
- 关系数据持久化
- 向量检索
- 缓存 / 队列
- run 状态存储

## 9.5 文档存储层
技术栈：
- S3（本地可用 MinIO 替代）
职责：
- 原始文档存储
- case 附件存储
- 文档版本存储

## 9.6 AI / Agent 层
技术栈：
- LangChain
- LangGraph
- LangSmith

职责：
- tools
- graph orchestration
- retrieval + drafting
- citation verification
- tracing / evaluation

---

# 10. 仓库结构建议

建议使用 monorepo：

aus-finops-ai-copilot/
  apps/
    api/
    web/
    worker/
  packages/
    shared/
    prompts/
    schemas/
    evaluation/
  infrastructure/
    docker/
    aws/
    terraform/
  docs/
    architecture/
    runbooks/
    adr/
  scripts/
  tests/

这个结构的意义：

- apps 分清运行时服务
- packages 放共享逻辑
- infrastructure 放部署和环境配置
- docs 体现企业工程习惯
- tests 体现质量保障能力

---

# 11. 关键数据表设计

至少要有这些表：

## 11.1 tenant / users / roles
用于：
- 多租户隔离
- 角色权限控制

## 11.2 cases
存投诉案件主信息：
- case_id
- tenant_id
- customer_ref
- complaint_text
- complaint_channel
- product_area
- priority
- status
- created_at

## 11.3 case_events
记录案件生命周期：
- case 创建
- 分类结果
- 审核动作
- 状态变更
- AI 处理结果写回

## 11.4 documents
文档主表：
- 文档类型
- 文档标签
- 安全级别
- 当前版本
- 上传人
- 来源

## 11.5 document_versions
记录文档版本信息：
- version_id
- storage_path
- checksum
- effective_date
- status

## 11.6 chunks
每个文档切片：
- chunk_id
- document_id
- version_id
- text
- embedding
- title
- section
- sensitivity
- metadata_json

## 11.7 retrieval_logs
记录每次检索：
- case_id
- query
- filters
- returned_chunk_ids
- rerank_scores
- timestamp

## 11.8 workflow_runs / workflow_steps
记录 graph 运行：
- run_id
- case_id
- state snapshot
- current step
- step result
- error info
- timestamps

## 11.9 citations
存储生成结果里的引用：
- citation_id
- case_id
- draft_id
- chunk_id
- claim_text
- support_type
- verified_flag

## 11.10 review_tasks
审核任务：
- task_id
- case_id
- reviewer_id
- review_status
- comments
- created_at

## 11.11 audit_logs
不可变审计日志：
- actor
- action
- object_type
- object_id
- before/after summary
- timestamp

---

# 12. LangGraph 工作流设计

这是项目的核心之一。

建议图结构如下：

1. ingest_case
2. redact_sensitive_data
3. classify_case
4. plan_evidence_retrieval
5. retrieve_policy_docs
6. retrieve_case_precedents
7. rerank_evidence
8. analyze_case
9. draft_response
10. verify_citations
11. run_risk_guardrails
12. route_review
13. finalize_case

## 12.1 每个节点的作用

### ingest_case
读取案件内容、元数据、附件引用，初始化 state。

### redact_sensitive_data
对投诉文本和附件内容做 PII 检测与脱敏，避免直接把敏感信息送进 tracing / embedding / logs。

### classify_case
给出：
- 投诉类别
- 产品线
- 初始风险分
- 可能的升级标签

### plan_evidence_retrieval
这是 agent 参与的一个关键节点。
让模型决定接下来应检索：
- 哪类政策
- 哪类产品文档
- 是否需要历史案例
- 是否需要模板回复

### retrieve_policy_docs
调用 policy retriever。

### retrieve_case_precedents
调用 historical case retriever。

### rerank_evidence
对多个来源的片段重排，筛出最相关证据。

### analyze_case
让 agent 在受控前提下形成结构化分析结论。

### draft_response
生成 grounded response draft。

### verify_citations
校验回复中的关键 claims 是否都有支持证据。

### run_risk_guardrails
检查是否命中高风险条件。

### route_review
根据风险与审核要求决定：
- auto draft only
- send to reviewer
- escalate to specialist

### finalize_case
将最终结果落库，更新 case 状态，写审计事件。

---

# 13. graph state 应该包含什么

建议定义强类型 state，例如：

- case_id
- tenant_id
- user_id
- complaint_text
- redacted_text
- case_summary
- case_classification
- retrieved_evidence
- reranked_evidence
- analysis_findings
- draft_response
- citations
- unsupported_claims
- risk_flags
- review_required
- final_status
- execution_metadata

这样做的好处：

- 便于调试
- 便于中断恢复
- 便于 LangSmith tracing
- 便于展示你真正会用 LangGraph

---

# 14. 工具设计

建议给 agent 暴露这些 tools：

- search_policy_documents
- search_product_terms
- search_historical_cases
- get_case_metadata
- validate_citations
- risk_score_case

你也可以扩展：
- search_response_templates
- search_hardship_policy
- search_fee_refund_policy

注意：
工具只负责“取信息”和“验证信息”，不要让工具直接越权。

---

# 15. 检索层设计

这个项目一定要体现“不是普通 RAG”。

## 15.1 文档类型
知识库至少包括：
- 内部投诉处理政策
- 产品 terms and conditions
- fee / refund policy
- hardship policy
- 历史已解决案件
- 回复模板
- 内部操作手册

## 15.2 chunking
不能瞎切。
每个 chunk 要保留：
- 文档标题
- section
- version
- 来源类型
- 产品领域
- 敏感级别
- 文档标签

## 15.3 检索方式
建议做：
- vector retrieval
- keyword search / BM25
- hybrid search
- reranking
- metadata filtering

## 15.4 grounded generation
所有重要结论都应有：
- evidence references
- source metadata
- citation id
- support indicators

---

# 16. 引用与证据校验

这是项目最有含金量的部分之一。

系统必须能回答：

- 这段回复依据是什么？
- 引用的是哪一份文档哪一段？
- 当前用户有没有权限访问该文档？
- 文档是不是最新版本？
- 草稿里有没有无证据支持的句子？

如果一个系统能做到这一点，它就不再像“玩具 AI”，而更像企业系统。

---

# 17. 风险护栏与人工审核

高风险场景不能自动放行。

例如：
- hardship
- vulnerable customer
- 欺诈疑似
- 法律威胁
- regulator escalation risk
- 证据不足
- 政策冲突
- case 已接近 SLA 违约

这些场景需要：
- review_required = true
- 创建 review_task
- reviewer 在 UI 中处理
- 决策写审计日志
- workflow 可中断后恢复

这也是为什么 LangGraph 特别适合这个项目。

---

# 18. PII 与安全设计

这个项目如果不做 PII 和安全设计，就还是学生项目。

必须体现：

## 18.1 PII redaction
在 embedding / tracing / logging 前尽量做脱敏。

## 18.2 RBAC
不同角色能做的事不同：
- operator
- reviewer
- admin
- compliance lead

## 18.3 tenant 隔离
真实企业项目里，不同租户 / business unit 之间要隔离。

## 18.4 审计日志
每个重要动作都留痕。

## 18.5 secrets 管理
不能把 API keys 写死在代码里。

---

# 19. LangSmith 与可观测性

你做这个项目，LangSmith 一定要用，不然面试时会显得停留在 demo 水平。

建议至少实现：

- 每次 workflow run trace
- 每个 tool call trace
- 每个 model call trace
- 失败节点定位
- 对比不同 prompt / model / retrieval 策略的实验记录

此外还应做：
- structured logging
- correlation_id
- workflow run logs
- health endpoints

---

# 20. 评测体系

这个项目不能“看起来能跑”就结束，必须有评测。

## 20.1 离线数据集
构造一批 realistic complaint cases，每个 case 包含：
- complaint text
- expected category
- expected evidence type
- expected review routing
- expected citation support properties

## 20.2 指标
至少测：
- classification accuracy
- retrieval relevance
- citation precision
- unsupported claim rate
- review routing correctness
- average latency

## 20.3 面试价值
一旦你有评测体系，面试时就不再只是说“我做了个项目”，而是可以说：

- 我怎么衡量它好不好
- 我怎么定位质量问题
- 我怎么做 regression
- 我怎么判断 agent 值不值得上线

这很强。

---

# 21. AWS 落地设计

即使你本地先开发，也必须把生产环境设计清楚。

建议目标架构：

- Frontend：Vercel 或 AWS 托管
- API：ECS Fargate 或 EKS
- Worker：ECS worker / container jobs
- Database：RDS PostgreSQL
- Cache / Queue：ElastiCache Redis / SQS
- File Storage：S3
- Secrets：AWS Secrets Manager
- Logs / Metrics：CloudWatch
- Encryption：KMS
- 边界安全：ALB + WAF

你不一定要 100% 全搭出来，但文档上必须说清楚。

---

# 22. 项目分阶段实施路线

这是最重要的执行部分。

---

## Phase 1：项目基础骨架与架构初始化

### 目标
搭建一个一开始就像企业项目的 repo，而不是后面再补结构。

### 要做的事
- 初始化 monorepo
- 搭 FastAPI
- 搭 Next.js
- 搭 worker
- 搭 Docker Compose
- 配 PostgreSQL + Redis
- 建 shared / schemas / prompts / evaluation package
- 写 README
- 写 architecture docs
- 写 ADR
- 建 lint / format / typing / test 配置

### 结果
你应该得到一个：
- 能启动
- 结构清晰
- 看上去就是生产项目骨架
的仓库

### 面试价值
体现你知道：
- 项目不是从乱写开始
- 工程边界从第一天就要定好

---

## Phase 2：核心数据模型与数据库层

### 目标
把数据模型打牢。

### 要做的事
- SQLAlchemy 模型
- Alembic migrations
- repositories / data access layer
- pgvector 接入
- seed scripts
- 核心表建完

### 结果
数据库不再是“后面再说”，而是 workflow 的基础设施。

### 面试价值
体现你不是只会 prompt，而是懂业务实体建模。

---

## Phase 3：文档 ingestion 与检索系统

### 目标
搭建企业级知识库，而不是上传 PDF 聊天。

### 要做的事
- file upload API
- parsing pipeline
- chunking with metadata
- embeddings pipeline
- vector indexing
- hybrid retrieval
- reranking
- retrieval logs

### 结果
文档可上传、可索引、可检索、可追踪。

### 面试价值
体现你会真正的 RAG 工程化。

---

## Phase 4：案件管理与运营工作台

### 目标
把投诉处理流程产品化。

### 要做的事
- create case
- update case
- attach files
- case list
- case detail
- timeline
- dashboard

### 结果
系统开始像一个 internal ops platform。

### 面试价值
体现你会做“业务系统 + AI”，不是孤立 AI demo。

---

## Phase 5：LangGraph 工作流与 agent 工具层

### 目标
真正把 agent 系统接上。

### 要做的事
- typed graph state
- graph nodes
- LangChain tools
- workflow execution service
- prompts
- structured outputs
- run persistence

### 结果
系统具备真实 agent 工作流。

### 面试价值
这是你展示 LangGraph 能力的核心阶段。

---

## Phase 6：回复草稿、引用和 grounding 检查

### 目标
让生成结果真正可信。

### 要做的事
- draft response generation
- citation schema
- evidence-to-claim mapping
- unsupported-claim detection
- citation verification
- evidence panel

### 结果
系统不会只给“像对的答案”，而是给“有证据的答案”。

### 面试价值
这一步直接把项目档次拉高。

---

## Phase 7：风险护栏与人工审核流程

### 目标
模拟真实企业 AI 上线方式。

### 要做的事
- risk scoring
- review task
- review queue
- approve / reject / redraft
- workflow branching
- reviewer comments

### 结果
高风险案件不自动放行。

### 面试价值
体现你理解受监管场景下 AI 的部署方式。

---

## Phase 8：审计、可观测性与 LangSmith

### 目标
让系统可追踪、可调试、可评估。

### 要做的事
- LangSmith traces
- structured logs
- run logs
- correlation IDs
- audit log admin view

### 结果
系统具备企业运行质量。

### 面试价值
这一步是“企业系统感”的关键。

---

## Phase 9：安全增强与企业级打磨

### 目标
补齐真实系统必须具备的安全设计。

### 要做的事
- RBAC
- tenant scoping
- masked fields
- config hardening
- document versioning
- admin controls

### 结果
项目更可信。

---

## Phase 10：评测体系与最终交付文档

### 目标
让项目进入“可展示、可面试、可投简历”状态。

### 要做的事
- evaluation dataset
- benchmark scripts
- README 升级
- deployment guide
- workflow docs
- runbook
- architecture diagram

### 结果
项目不仅能跑，而且能解释清楚它为什么好。

---

# 23. 这个项目完成后你在简历上怎么写

你可以写成：

**Built an enterprise-grade AI complaint operations copilot for Australian financial services using LangGraph, LangChain, FastAPI, PostgreSQL/pgvector, and AWS-oriented architecture.**

再配三条 bullet：

- Designed a stateful LangGraph workflow for complaint triage, evidence retrieval, response drafting, citation verification, and human-review routing in a regulated financial-service use case.
- Implemented a production-style RAG and agent stack with hybrid retrieval, structured outputs, grounded citations, audit logging, and reviewer escalation workflows.
- Integrated LangSmith tracing and evaluation to monitor model/tool runs, retrieval quality, citation support, and workflow reliability for enterprise-style AI deployment.

---

# 24. 面试时你应该怎么讲这个项目

推荐讲法：

## 24.1 先讲业务
“我没有做普通聊天机器人，而是做了一个面向澳洲金融机构内部投诉处理团队的 AI 辅助平台，解决的是案件分诊、政策检索、回复起草和审核路由问题。”

## 24.2 再讲系统设计
“核心不是一个大模型接口，而是一套有状态的 LangGraph workflow，外层用确定性后端逻辑控制权限、审计和最终校验，agent 只负责受控的决策与分析环节。”

## 24.3 再讲为什么这样设计
“金融场景不能让模型自由发挥，所以我加入了 grounded citations、unsupported claim detection、review gating 和 audit logs。”

## 24.4 最后讲工程含量
“系统是全栈的，包含 FastAPI、Next.js、PostgreSQL/pgvector、Redis、worker、S3 文档存储、LangSmith tracing 和 AWS 部署设计。”

这套讲法很像真正的应用式 AI 工程师，而不是只会 prompt 的候选人。

---

# 25. 成功标准

这个项目成功，不是指“页面能打开”，而是指面试官看到后会相信：

1. 你不是只会 demo
2. 你理解 agent 的边界
3. 你会做企业级 AI 工作流
4. 你理解 grounded generation 和 citations
5. 你知道如何在受监管场景部署 AI
6. 你具备全栈落地能力
7. 你能做 production-oriented applied AI engineering

---

# 26. 最终结论

这个项目是一个非常适合你当前定位的项目：

- 金融方向
- 澳洲企业可理解
- 有真实业务价值
- 能体现 LangChain / LangGraph / agent
- 能展示 FastAPI + AWS + 前后端全栈
- 能体现企业级 AI 工程思维
- 能写进简历，也能拿来面试讲

如果你真的把它按阶段做出来，它会比绝大多数“AI portfolio demo”强很多。

---

# 27. 下一步建议

你接下来最合理的执行方式是：

1. 把英文执行蓝图发给 Claude Code
2. 让它严格从 Phase 1 开始搭仓库
3. 每完成一个 phase，你回来让我帮你：
   - 审代码结构
   - 看架构是否跑偏
   - 帮你补简历描述
   - 帮你准备面试讲法
   - 帮你决定哪些地方要继续增强

这样你做出来的项目会更稳，也更适合求职。
