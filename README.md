# AUS FinOps AI Copilot

面向澳大利亚金融机构内部投诉处理人员的多 Agent RAG Copilot。以 Case 为单位、全链路可审计、人工复核优先。它不是面向客户的聊天机器人，不会自动向投诉人发送内容，也不连接交易、CRM 或支付系统。

An auditable, multi-Agent RAG copilot for complaint-handling staff at Australian financial institutions. FastAPI · LangGraph · Milvus · PostgreSQL · Next.js.

> **当前状态：`not_ready_for_feature_activation`。** 测试通过不等于功能已启用，正式 Agent 流量、Milvus Alias 切换、历史经验检索和文件导出均保持关闭，直到各自的评测、安全和人工审批门禁完成。完整证据见 [Plan 09 就绪报告](aus-finops-ai-copilot-greenfield/docs/validation/plan09-final-readiness.md)。

## 系统做什么

投诉处理人员在 Web 工作台里创建 Case、上传附件并发起 Agent Run。系统对附件做恶意软件扫描、内容净化和 OCR，抽取 Case 事实，检索本租户已批准的政策与官方政策快照，起草带引用的回复，再经过引用核验和合规检查；高风险内容由合规审核人员复核。

```
Web 工作台 (Next.js 15)  ── 登录 / Case 列表 / 工作台 / 审核 / 知识 / 审计 / SSE
        │
API (FastAPI)  ── 五类角色 RBAC · 租户隔离 · 服务端会话 · BFF / CSRF / Origin 门禁 · 审计投影
        │
PostgreSQL（业务真相）  ── Case · Conversation · Run · Evidence Ledger · Draft Version
        │                 · 审批 · Transactional Outbox · LangGraph Checkpoint
        ├── Celery / Redis ── Outbox Dispatcher · Run Watchdog · Agent Worker · 附件 Worker · Milvus Worker
        ├── Milvus ── 四个逻辑 Collection：Dense HNSW + 内置 BM25 + RRF，只保存可重建的检索副本
        ├── MinIO ── 原始附件与业务文件
        └── 文件安全 ── ClamAV · 内容净化 (CDR) · OCR 页级质量分类
```

## 设计要点

- **六个 Agent，计划与执行分离。** Supervisor、Case Facts、Policy、Case Q&A、Draft、Compliance 之间通过结构化 Run State 和领域对象通信，不做自由文本对话。节点内部只允许有界的工具循环，超过调用预算即失败。
- **模型不掌握权限。** 所有工具调用经过 Tool Gateway，租户、Case、Run 和操作者由可信运行上下文注入；模型不能扩大检索范围、执行 SQL 或绕过审批。
- **PostgreSQL 保存业务真相，Milvus 只是检索副本。** 权威 Chunk、索引任务和 Outbox 在同一个 PostgreSQL 事务中创建；Milvus 候选必须回到 PostgreSQL 校验租户、状态、来源版本和内容哈希后才能进入 Agent 上下文。
- **检索记录不含查询原文。** Retrieval Bundle、Run State 和 checkpoint 只保存租户隔离的 HMAC 指纹与结构化请求签名。
- **角色不是权限等级。** Case Handler、Compliance Reviewer、Knowledge Manager、System Administrator、Audit / Risk Reader 各有边界，例如 System Administrator 默认不能读取 Case 正文。关键变更需要两名不同自然人完成四眼审批。
- **附件按不可信数据处理。** 当前 Case 的全部附件完成处理前，前后端都会阻止启动工作流；低置信 OCR 不能单独支撑高重要性事实。
- **Draft 任何修改都会让旧审批失效。** 未通过引用与合规检查、且未经授权人员批准的草稿不能导出。

## 当前可用与尚未启用

| 能力 | 状态 |
| --- | --- |
| 登录、邀请码注册、服务端会话、角色与租户隔离 | 已实现并通过测试 |
| Case、会话、附件安全处理、Evidence Ledger | 已实现并通过测试 |
| Milvus 混合检索、索引写入、权威回验 | 已实现并通过测试；正式 Alias 需双人审批后激活 |
| 六个 Agent 的契约、工具网关、预算、Checkpoint | 已实现并通过测试 |
| **六个 Agent 组装成可执行的 LangGraph 图** | **尚未接入**，Run 目前以 `agent_graph_not_enabled` 结束 |
| 租户内脱敏历史经验检索 | 默认关闭，等待隐私评测与双审 |
| DOCX / PDF 导出 | 默认关闭，仅提供在线回复展示 |

## 仓库结构

```
aus-finops-ai-copilot-greenfield/   当前实现
  apps/api          FastAPI 领域服务、安全、运行时持久化
  apps/worker       Celery 运行时：Outbox 分发、Run 执行、附件处理
  apps/milvus_worker  Milvus 索引写入与对账
  apps/web          Next.js 15 工作台
  packages/         agent_harness · agent_graph · agents · retrieval · schemas · evaluation …
  services/         document-sanitizer · reranker-evaluation
  tests/            unit · integration · security · contracts · e2e · evaluation
  artifacts/        Gold Set 与已发布的评测、测试报告
docs/               设计规范、九份实施计划、评审记录
测试记录.md / 错误记录.md   开发过程中的测试与环境记录
textbook.md         面向新读者的完整教材
AGENTS.md           协作规则与已确认的产品、安全决策
```

## 本地启动

需要 Python 3.12 和 Docker Desktop，完整步骤见[中文使用说明书](aus-finops-ai-copilot-greenfield/docs/中文使用说明书.md)。

```powershell
cd aus-finops-ai-copilot-greenfield
.\infrastructure\scripts\bootstrap_dev.ps1
docker compose up -d --wait
docker compose --profile bootstrap run --rm application-minio-bootstrap
docker compose --profile api up -d --build --wait
```

## 测试与评测证据

以下为 2026-08-24 至 2026-09-01 的记录结果，原始报告在 `aus-finops-ai-copilot-greenfield/artifacts/`。

| 项目 | 结果 |
| --- | --- |
| Python 全量回归（真实 PostgreSQL、MinIO、文件安全、Compose E2E） | `808 passed, 0 failed` |
| 文件安全专项（EICAR） | `8 passed` |
| Web 契约测试 | `18 passed` |
| Playwright + Axe 浏览器测试 | `24 passed` |
| Ruff、Mypy、ESLint、TypeScript、Next 生产构建（17 个路由） | 通过 |
| Document / OCR Gold Set v5 锁定留出集 | 字符错误率 `0.0` |
| Draft / Compliance v2 评测 | 主张、引用、finding、编辑指标的准确率和召回率均为 `1.0`（仅评测用途） |

这些结果不等同于生产质量批准：真实业务 UAT、模型与检索参数批准、认证角色矩阵和人工启用审批仍未完成。

## 文档

- [设计规范（唯一事实来源）](docs/superpowers/specs/2026-07-26-au-finance-complaint-agentic-rag-design.md)
- [实施路线图](docs/superpowers/plans/2026-07-27-au-finops-agentic-rag-master-roadmap.md)
- [最终验收清单](aus-finops-ai-copilot-greenfield/docs/最终验收清单.md)
- [Plan 09 就绪报告](aus-finops-ai-copilot-greenfield/docs/validation/plan09-final-readiness.md)
