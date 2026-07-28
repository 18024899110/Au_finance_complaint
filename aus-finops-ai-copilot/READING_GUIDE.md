# 项目阅读指南 — AUS FinOps AI Copilot

总计约 **4.5 小时**，按顺序读完可完整理解整个系统。

> 本指南描述当前旧系统代码基线，不是 Agentic RAG 升级后的目标架构。实施目标必须先读
> 仓库根 `AGENTS.md`、目标设计规范和
> `docs/adr/005-milvus-hybrid-retrieval-index.md`。ADR 003 仅解释旧 pgvector 决定，
> 已被 ADR 005 取代。

---

## 阅读路线图

```
"是什么" → "存什么" → "接口是什么" → "业务逻辑" → "AI核心" → "任务调度" → "文档处理" → "配置部署"

第1阶段    第2阶段      第3阶段        第4阶段      第5阶段     第6阶段      第7阶段      第8阶段
(30min)   (45min)     (30min)       (45min)     (1h)       (30min)     (30min)     (20min)
```

---

## 第一阶段：搞清楚"这是什么系统" (30 分钟)

建立全局观，搞懂系统目的和整体设计思路。

| # | 文件 | 读什么 |
|---|------|--------|
| 1 | `docs/architecture/overview.md` | 系统目的、各层职责、完整数据流 |
| 2 | `docs/adr/001-monorepo-structure.md` | 为什么这样组织代码 |
| 3 | `docs/adr/002-langgraph-as-workflow-backbone.md` | 为什么选 LangGraph |
| 4 | `docs/adr/003-postgresql-pgvector-for-unified-storage.md` | 旧系统为什么用 pgvector（历史决定） |
| 4a | `docs/adr/005-milvus-hybrid-retrieval-index.md` | 目标系统为什么改为 PostgreSQL 业务真相 + Milvus 检索 |
| 5 | `docker-compose.yml` | 有哪些服务、端口、依赖关系 |

读完能回答：系统做什么、有几个服务、为什么这么设计。

---

## 第二阶段：搞清楚"数据长什么样" (45 分钟)

数据库模型是一切的基础，先搞懂存什么、表之间什么关系。

| # | 文件 | 读什么 |
|---|------|--------|
| 6 | `apps/api/app/db/base.py` | 所有 model 的基类（TimestampMixin、TenantMixin） |
| 7 | `apps/api/app/models/tenant.py` | 租户（一家银行 = 一个租户） |
| 8 | `apps/api/app/models/user.py` | 用户和角色（analyst / reviewer / admin） |
| 9 | `apps/api/app/models/case.py` | 投诉案件（核心对象，看清所有字段和状态机） |
| 10 | `apps/api/app/models/document.py` | 知识库文档和版本 |
| 11 | `apps/api/app/models/chunk.py` | 文档片段 + 向量嵌入（RAG 的核心） |
| 12 | `apps/api/app/models/workflow.py` | AI 工作流运行记录 |
| 13 | `apps/api/app/models/citation.py` | AI 引用的法规条文 |
| 14 | `apps/api/app/models/review.py` | 人工审核任务 |
| 15 | `apps/api/app/models/audit.py` | 不可篡改的操作日志 |

读完能画出 ER 图，知道各表之间的关系。

---

## 第三阶段：搞清楚"API 接口长什么样" (30 分钟)

只看函数签名（URL、参数、返回值），不用深读实现。

| # | 文件 | 读什么 |
|---|------|--------|
| 16 | `apps/api/app/main.py` | FastAPI 入口，注册了哪些路由 |
| 17 | `apps/api/app/routers/cases.py` | 投诉案件 CRUD 接口 |
| 18 | `apps/api/app/routers/workflow.py` | 触发 / 查询 AI 工作流 |
| 19 | `apps/api/app/routers/documents.py` | 知识库文档管理 |
| 20 | `apps/api/app/routers/retrieval.py` | 语义搜索接口 |
| 21 | `apps/api/app/routers/reviews.py` | 人工审核操作 |

读完能知道前端能调哪些接口、每个接口的输入输出格式。

---

## 第四阶段：搞清楚"业务逻辑是什么" (45 分钟)

services 层是真正的业务规则，repositories 层是数据库访问封装。

| # | 文件 | 读什么 |
|---|------|--------|
| 22 | `apps/api/app/services/case_service.py` | 创建案件、触发工作流的完整逻辑 |
| 23 | `apps/api/app/services/workflow_service.py` | 查询状态、触发重新生成 |
| 24 | `apps/api/app/services/document_service.py` | 文档上传后做什么 |
| 25 | `apps/api/app/services/retrieval_service.py` | 语义搜索怎么实现 |
| 26 | `apps/api/app/repositories/case_repository.py` | 数据库查询封装示例 |

---

## 第五阶段：搞清楚"AI 工作流怎么运行" (1 小时，最重要)

这是整个项目的核心，要仔细读。先看图结构，再看每个节点，最后看提示词。

| # | 文件 | 读什么 |
|---|------|--------|
| 27 | `packages/graph/graph.py` | 工作流图结构（节点 + 边 + 条件分支） |
| 28 | `packages/graph/nodes.py` | 每个节点具体做什么（分类、检索、分析、起草） |
| 29 | `packages/prompts/classification.py` | 投诉分类提示词 |
| 30 | `packages/prompts/drafting.py` | 生成草稿提示词 |
| 31 | `packages/schemas/` | ComplaintWorkflowState 数据结构定义 |

读完能回答：AI 分几步分析、每步输入输出什么、出错了怎么路由。

**工作流节点顺序参考：**

```
classify_complaint
      ↓
plan_retrieval
      ↓
retrieve_evidence   (pgvector 向量搜索知识库)
      ↓
analyse_complaint
      ↓
generate_draft      (生成 AI Draft Response)
      ↓
verify_citations    (验证引用是否真实存在)
      ↓
  结果写回数据库
```

---

## 第六阶段：搞清楚"后台任务怎么调度" (30 分钟)

| # | 文件 | 读什么 |
|---|------|--------|
| 32 | `apps/worker/worker/celery_app.py` | Celery 配置、任务注册方式 |
| 33 | `apps/worker/worker/tasks/workflow.py` | 工作流任务入口（调 LangGraph） |
| 34 | `apps/worker/worker/tasks/ingestion.py` | 文档入库任务 |
| 35 | `apps/api/app/celery_client.py` | API 怎么把任务扔给 Worker |

---

## 第七阶段：搞清楚"文档怎么变成向量" (30 分钟)

| # | 文件 | 读什么 |
|---|------|--------|
| 36 | `packages/ingestion/parsers.py` | PDF / DOCX / TXT 解析 |
| 37 | `packages/ingestion/chunker.py` | 分块策略（800 token，100 重叠） |
| 38 | `packages/ingestion/embedder.py` | 调 OpenAI 生成向量嵌入 |

---

## 第八阶段：配置和部署 (20 分钟)

| # | 文件 | 读什么 |
|---|------|--------|
| 39 | `apps/api/app/config.py` | 所有环境变量定义 |
| 40 | `apps/api/app/dependencies.py` | FastAPI 依赖注入（auth、db session） |
| 41 | `apps/api/alembic/versions/0001_initial_schema.py` | 建表 SQL（对照 models 验证） |
| 42 | `infrastructure/aws/architecture.md` | 生产环境怎么部署到 AWS |
| 43 | `docs/runbooks/local-development.md` | 本地开发操作手册 |

---

## 补充：脚本文件

| 文件 | 作用 |
|------|------|
| `scripts/seed.py` | 初始化演示数据（租户、用户、案件） |
| `scripts/seed_documents.py` | 从网上抓取澳大利亚金融法规文档并入库，填充知识库 |
