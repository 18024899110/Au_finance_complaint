# AUS FinOps AI Copilot 九份实施计划跨计划一致性审查

**日期：** 2026-07-31

**审查状态：** 文档审查完成，等待用户最终批准后才可开始实施

**设计 Source of Truth：**
`docs/superpowers/specs/2026-07-26-au-finance-complaint-agentic-rag-design.md`

## 1. 审查范围

本次审查覆盖 Master Roadmap、九份逐文件实施计划、ADR 004、ADR 005 和 `AGENTS.md`。
审查只验证计划能否按顺序、安全地执行，没有修改业务代码、运行实现测试、启用功能，
也没有宣称目标架构已经实现。

检查内容包括：

- 产品、安全、权限、审批、检索、并发和数据状态语义是否与设计规范一致；
- 九份计划的依赖顺序、文件交接、领域接口和激活责任是否一致；
- Alembic migration 是否连续且不存在同号冲突；
- OpenAPI 基线是否逐计划传递并使用同一个兼容性检查工具；
- 文件 `Create`/`Modify`/`Delete` 引用、测试文件和脚本引用是否存在冲突或悬空；
- 未确定参数是否仍由评测、容量测试、安全测试和业务 UAT 决定；
- 最终开发启用是否仍由 Plan 09 汇总门禁控制。

## 2. 计划依赖与责任边界

| 顺序 | 计划 | 主要责任 | 只在何时交给下一阶段 |
|---|---|---|---|
| 01 | Platform & Security Foundation | 开发基线、五类非线性多角色 RBAC、可信 actor/scope、审计、配置和 Kill Switch | 身份、授权、审计和基础设施门禁验证后 |
| 02 | Conversation Reliable Runtime | Conversation/Turn/Run、单活动 Turn、Outbox、Dispatcher、lease、checkpoint、SSE | 可靠运行与恢复契约验证后 |
| 03 | Attachment & Evidence Ledger | 文件安全、全量附件事实基线、权威 Chunk、Milvus Worker、Evidence Service | 附件 Strong 回读和来源级对账完成后 |
| 04 | Policy & Hybrid Retrieval | 政策/官方来源治理、Milvus Dense+BM25+RRF、PG 验证、rerank、Retrieval Bundle | 只形成候选就绪，不启用普通开发检索 |
| 05 | Agent Harness | Supervisor 与五个专职 Agent、结构化 Run State、Tool/Model Gateway、预算 | Harness 可验证，但普通开发能力继续关闭 |
| 06 | Draft/Compliance/Export | 不可变 Draft、Citation、Finding、完整复核、审批和 DOCX/PDF 导出门禁 | 提供组合能力门禁，不执行最终启用 |
| 07 | Historical Experience | 同租户脱敏经验候选、隐私/知识双审、发布/撤回、第四 Alias | 只记录候选配置，不直接创建启用配置 |
| 08 | Web Workspaces | Case、审核、知识、系统管理和审计工作区；SSE 与安全 UI | UI 不成为权限边界 |
| 09 | Validation & Controlled Enablement | 全系统安全/质量/恢复/迁移验证，清退旧身份和 pgvector，受控开发启用 | 必须取得最终用户批准并满足全部硬门禁 |

依赖链保持线性：`01 → 02 → 03 → 04 → 05 → 06 → 07 → 08 → 09`。后续计划消费前序
计划已经定义的服务和领域契约，不另建竞争性的授权、Outbox、Evidence、检索或审批机制。

## 3. 稳定跨计划契约

| 契约 | 一致性结论 |
|---|---|
| 产品边界 | 金融机构内部 Case Handler Copilot，不是投诉人公共机器人 |
| Agent 边界 | 固定六个 Agent；Plan-and-Execute；节点内仅有界 ReAct；无自由文本 A2A |
| 人类权限 | 五类非线性、多角色 RBAC；同一自然人不能完成同一对象两步审批；System Administrator 无默认正文权 |
| 运行时 | 一个 Case 一个长期主 Conversation；同一 Conversation 一次一个活动 Turn；不排队用户消息 |
| 领域真相 | PostgreSQL 保存业务真相；checkpoint 只负责 Run 恢复；Celery result/log/Milvus 不替代领域状态 |
| 异步工作 | Outbox 只负责可靠投递；`search_index_jobs` 负责实际索引工作；Worker 使用幂等、lease、heartbeat 和恢复 |
| Evidence | Source/Item/Relation/Citation 与 Evidence Service 构成子系统；Agent 不直接改 Evidence 状态或执行通用 SQL |
| 检索 | Milvus 是唯一目标活动检索数据库；Dense HNSW + BM25 Sparse + 原生 RRF + 外部 rerank；不与 pgvector 混候选或回退 |
| 索引写入 | 专用 Milvus Worker 写可重建副本；确定性主键、upsert、Strong 回读和来源级对账 |
| 检索返回 | Milvus 只返回候选；PostgreSQL 最终验证 tenant/case/status/version/hash/effective date；Agent 只收到 Context Builder 水合的权威正文 |
| Query 隐私 | 不保存原始或改写 query；保存租户隔离 HMAC fingerprint、结构化签名、Attempt 父子关系和无正文原因 |
| 历史经验 | 仅同租户、去标识化、双审、`published + active`；仅 Q&A/Draft 可检索；不是 Evidence、政策或训练数据 |
| Draft 与导出 | 每次内容变化都完整重跑 Citation/Compliance；硬安全失败不可豁免；未通过并获批不得复制、下载或导出 |
| 外部能力 | 运行时开放互联网禁用；第一版不依赖 MCP；结构化业务查询仅保留未配置的 `StructuredDataProvider` 接口 |
| 环境范围 | 只升级隔离开发环境；未来生产部署、数据迁移、切流、回滚和 Kill Switch 彩排另行设计批准 |

## 4. Migration 链

| Revision | 所属计划 | 目的 |
|---|---|---|
| `0001` | 旧基线 | 当前初始 schema |
| `0002` | Plan 01 | 平台与安全基础 |
| `0003` | Plan 02 | Conversation 与可靠运行时 |
| `0004` | Plan 03 | 附件与 Evidence Ledger |
| `0005` | Plan 04 | 政策与混合检索 |
| `0006` | Plan 05 | Agent Harness |
| `0007` | Plan 06 | Draft/Compliance/Export expand |
| `0008` | Plan 06 | 旧 Draft 隔离 |
| `0009` | Plan 07 | 租户历史经验 |
| `0010_retire_legacy_identity_columns.py` | Plan 09 | 在引用、回填、计数和哈希前置条件通过后清退旧身份字段 |
| `0011_retire_pgvector_runtime.py` | Plan 09 | 在 Milvus cutover 证据通过后清退 pgvector runtime |

`0010` 和 `0011` 都要求可重试、拒绝不满足前置条件的执行、保留权威数据计数/哈希证据，
并采用 forward-fix；不得用伪 downgrade 假装能够恢复已经删除的语义。

## 5. OpenAPI 交接链

Plan 03 首先导出已实现的 Plan 02 基线，然后产生 Plan 03 contract。之后按以下链路逐步比较：

```text
openapi-plan02.json
  → openapi-plan03.json
  → openapi-plan04.json
  → openapi-plan05.json
  → openapi-plan06.json
  → openapi-plan07.json
  → openapi-plan08.json
```

所有比较统一使用 `scripts/check_openapi_breaking.py`。Plan 07 和 Plan 08 的批准例外分别
记录在 JSON allowlist；计划不再引用不存在的 `check_openapi_compat.py` 或文本 allowlist。

## 6. 本次修正

1. 修复 Plan 07/08 的 OpenAPI 检查工具和 allowlist 文件名，使其消费实际由 Plan 03
   建立的工具契约。
2. 在 Plan 09 增加 `0010` 旧身份字段清退 migration、迁移契约测试和运行手册，落实
   Plan 01 明确延后的物理清理。
3. 将 pgvector 清退调整为 `0011`，补充 migration 重试、拒绝残留引用、权威计数/哈希
   保持和 forward-fix 测试。
4. 明确 Plan 04、05、06、07 只能产生候选就绪或组合能力门禁；普通开发功能保持关闭，
   最终受控启用只属于 Plan 09。
5. 修复 Plan 07 对不存在的 `draft_compliance_service.py` 的引用，改为消费 Plan 06 的
   `deterministic_compliance_service.py` 和 `compliance_service.py`。
6. 统一九份计划的任务/步骤清单格式，并明确项目命令与工作区根 Git pathspec 的执行目录。
7. 修正 Master Roadmap 中 Plan 04、05、09 的旧文件名。
8. 在设计规范和 Plan 01 增加统一实验协议，规定来源分组的调参/锁定留出隔离、候选与
   指标预注册、随机试验与置信区间、延迟预热/重复、人工标签分歧裁决和 Pareto 选择；
   Plan 03–07 和 Plan 09 统一绑定同一协议，不在最后阶段临时改变评测规则。
9. 在 Plan 03 增加 Document/OCR Gold Set、指标、Runner 和签名报告，补齐 Plan 09
   `document_quality` 原先没有明确证据生产者的问题。
10. 在 Plan 06 增加 Draft/Compliance Gold Set、语义指标、独立 Runner 和签名报告，补齐
    Plan 09 `draft_compliance_quality` 原先只引用测试/UAT、没有领域报告的问题。
11. 将第一版官方资料小变更自动批准明确登记为 `disabled_by_design`；未来启用必须另行
    设计变化分类 Gold Set、漏判/绕过攻击测试和 Compliance Reviewer UAT。
12. 增加全局代码风格与可维护性约束：实现应简洁、可读、准确命名、单一职责并减少无
    价值冗余；同时明确安全、租户、审计、状态、幂等、事务、恢复和测试代码不能被当作
    “冗余”删除。该约束由设计规范和 `AGENTS.md` 统一继承，不重复改写九份子计划。
13. 将 Plan 03 OCR 质量持久化粒度明确收敛为净化 PDF 的一页一条质量记录；记录页号、
    `normal/low_confidence_ocr`、可选仅诊断/评测用 score、引擎/预处理配置和处理证明，
    不持久化逐词、逐块或单元格 confidence。CanonicalPage 继续保存结构与 locator，
    Chunk 继承来源页质量，且既有低质量 OCR 的检索、人工提示、事实限制、
    `ready_with_warning` 前端/审计展示及 Plan 01 实验门禁不变。

这些修正只消除实施歧义或补齐已确认迁移责任，没有改变产品、安全、权限、审批、检索、
并发或数据状态边界。

## 7. 机械审查结果

- 九份计划共 `173` 个连续编号 Task、`1186` 个显式未执行 Step checkbox；代码实施尚未开始。
- Markdown code fence 成对，未发现未勾选格式之外的裸 Step 标题。
- 未发现重复 `Create` 路径或删除后又修改的路径冲突。
- 已引用的直接 Python 脚本和 pytest 文件均存在于当前仓库，或在更早计划中明确创建。
- 未发现 `TODO`、`TBD`、`FIXME` 或 `XXX` 冒充已完成设计。
- `git diff --check` 未发现空白错误。

计划 01、06、07、08、09 使用 `## Task`，计划 02–05 使用 `### Task`；这是非语义排版差异。
每个任务仍包含文件、步骤、测试/验证和依赖说明，不需要为了统一标题层级改写实施内容。

## 8. 仍未确定但不得猜测的参数

以下事项不会阻止用户批准“计划套件”，但会在执行到相应 Gate 时阻止功能启用，直到产生
版本化证据并获得规定的业务/安全批准：

- LLM、embedding、reranker 型号和向量维度；
- child/parent chunk、overlap、Top-K、RRF、HNSW/BM25 和 reranker cutoff；
- Agent token/call/tool/node/wall-time 预算和 Worker pool/扩缩阈值；
- 性能 SLO、业务质量门槛、数据保留期和租户 quota；
- 隐私实体检测、PII 召回/误报、准标识符泛化、重新识别风险门槛；
- 临时假名映射保存期、已发布经验隐私重扫周期和 Case 关闭后候选等待期；
- 历史经验多样性/差异覆盖/正确无答案门槛和租户容量。

上述实验只预先确定方法和证据结构，不预先确定样本量、模型、阈值或 SLO 数值。每个真实
候选清单仍需以预实验、治理要求或 UAT 证据给出明确值并经用户审核。第一版官方小变更
自动批准不是未决数值，而是明确禁用。

特别是执行 Plan 07 前，必须再次提醒用户确认隐私检测方案、准标识符泛化粒度、假名映射
期限、隐私重扫周期和重新识别风险门槛。未获批准时，历史经验生成、发布和检索保持关闭。

## 9. 最终结论与实施前置条件

九份计划目前形成一条可执行、可测试、可审计的开发环境升级路径。审查未发现需要重新
改变已确认产品或安全语义的冲突，也未发现必须靠猜测才能开始 Plan 01 的参数。

开始业务代码实施前仍必须满足：

1. 用户明确批准本次最终跨计划一致性审查以及整套实施计划；
2. 按 `01 → 09` 顺序分批执行，每个检查点报告实际测试输出和剩余风险；
3. 参数未获评测/审批时保持相应功能关闭，不写死经验值；
4. Plan 09 全部硬门禁及最终人工批准前，不开启普通开发流量、不清退 pgvector runtime；
5. 本计划套件不授权任何既有生产环境原地升级或未来生产切流。
