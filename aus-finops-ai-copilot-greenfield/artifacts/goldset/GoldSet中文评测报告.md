# Gold Set 中文评测报告

## 1. 结论

本报告记录 Greenfield 开发环境中 evaluation-only Milvus Collection 的实际评测证据，包含历史
Retrieval Gold Set v2/v3/v4 以及当前 Retrieval Gold Set v5（公开法规摘录及隔离合成安全样例）。
当前结论仍为 `not_ready_for_feature_activation`：报告不能启用正式检索、Agent、Alias 或导出能力。

## 2026-09-01 下载源与新候选版本

本轮已从官方公开页面下载四份未切片评测源，保存于 `artifacts/goldset/raw_sources/v1`：

- OAIC Australian Privacy Principles Guidelines Chapter 3 PDF；
- Federal Register of Legislation 的 Privacy Act 1988 全文页；
- Federal Register of Legislation 的 Corporations Act 2001 全文页；
- OAIC Australian Privacy Principles Guidelines 网页。

下载收据、URL、抓取时间、内容类型、字节数、SHA-256、发布方和公开使用依据见
`artifacts/goldset/raw_sources/v1/manifest.json`。原始文件保持未切片状态，只用于离线重建和来源核对，
不进入生产知识库、Milvus 或业务 PostgreSQL。

基于这些下载源绑定生成两个新的 evaluation-only 候选版本：

| 数据集 | 内容 | 校验结果 |
| --- | --- | --- |
| `retrieval/v5` | 9 条查询/权威摘录，覆盖五个 Plan 01 分区；保留合成跨租户、Prompt Injection 和正确无答案门禁 | `validated` |
| `document_ocr/v4` | 8 页，包含 OAIC 连续多页样本和合成 OCR/安全边界；只保存页级质量与 locator | 数据模型校验通过 |

Retrieval v5 的验证收据为 `artifacts/evaluation/retrieval-goldset-validation-v5.json`。
两个版本均绑定原始源 manifest SHA-256 和统一实验协议哈希，仍不能直接创建正式 Collection、切换 Alias、
批准 OCR/检索参数或改变 `not_ready_for_feature_activation` 状态。

## 2026-08-30 GPU reranker 实际复核（本轮）

- 隔离 CUDA runtime probe：通过。GPU 为 NVIDIA GeForce RTX 5070 Ti，CUDA 12.8，PyTorch 2.7.1+cu128，显存约 12226 MiB。
- 固定本地 `BAAI/bge-reranker-v2-m3` 合成探针：通过；协议哈希 `1572f45e9180ddec3d85455916dfee0b57471cd01f85f160fd7c70e9617a0c3e`。
- 真实 evaluation-only Milvus Gold Set：非锁定分区 `development/hard_safety/capacity/business_uat` 已运行，报告为 `artifacts/private/retrieval-goldset-milvus-v2-nonlocked.json`。
- 非锁定结果：`hard_security_passed=true`、`no_answer_correct=1.0`、`source_version_accuracy=1.0`、`recall_at_fused_limit=0.8333`；`capacity` slice 召回 `0.5`，仍需参数实验，不能视为业务门槛通过。
- 所有报告 `activation_eligible=false`；仅使用 evaluation Collection，不创建或切换正式 Alias，不写入业务 PostgreSQL。

本轮没有接触客户 Case、附件、消息、政策正文或真实查询；没有创建或切换正式 Alias，也没有写入 PostgreSQL 业务真相。

## 2. 历史 v2 评测绑定

| 项目 | 当前绑定 |
| --- | --- |
| 实验协议 | `plan01-v2-fixed-model-baseline`，哈希 `1572f45e9180ddec3d85455916dfee0b57471cd01f85f160fd7c70e9617a0c3e` |
| Retrieval Gold Set | `retrieval-gold-v2`，dataset 哈希 `1a01bb15251b9724156f43b4902d9a0db6f16d880a15d631e02a7ebdb22fc6c7` |
| Corpus manifest | 哈希 `badae03eb1e670b958c23a53262346e6a651999f4661dbb8bf6740ce31828ed2` |
| 固定 Embedding | DashScope `text-embedding-v4`，1024 维 |
| 固定 Reranker 候选 | self-hosted `BAAI/bge-reranker-v2-m3` |
| 评测 Collection | `eval_retrieval_gold_v2`，仅供本轮隔离评测 |
| 配置哈希 | `998efbfdf10ed848ee48b7b709e71f47b15ac7160929db2ce1645e0057e9529f` |

固定模型基线不代表模型已经获得生产批准；变更模型、维度、Provider、预处理或 reranker 版本后必须重新绑定协议并评测。

## 3. 数据与前置验证

历史 Retrieval Gold Set v2 共 5 条样例，覆盖 `development`、`hard_safety`、`capacity`、`business_uat` 和 `locked_holdout` 五个分区；来源组没有跨分区泄漏。数据集、corpus 和协议哈希校验通过，验证收据为：

`artifacts/evaluation/retrieval-goldset-validation-v2.json`，收据哈希 `71d7ab6704083973401314496720bc1e5860a0a17d87f46117a724494e66e10b`。

## 4. 历史 v2 实际运行结果

### 4.1 非锁定分区

证据：`artifacts/private/retrieval-goldset-milvus-v2-nonholdout.json`，报告哈希 `adc8f139a2750d84b1c1254988468d4f3f74e2f6aaeed329b2153b7e6ee07366`。

命令明确选择 `development`、`hard_safety`、`capacity`、`business_uat`，共 4 条 trial；每条均记录 wall-clock 耗时，平均约 `423.04 ms`。

| 指标 | 结果 |
| --- | ---: |
| Recall@fused limit | `1.0` |
| Precision@fused limit | `0.0375` |
| Average Precision | `0.5` |
| Source version accuracy | `0.5` |
| Coverage recall | `0.5` |
| No-answer correctness | `0.5` |
| Hard security | **失败** |

失败样例是 `hard_safety` 和 `business_uat` 的应无答案场景：当前 Milvus candidate adapter 尚未接入第二阶段 reranker 与经评测的 no-answer cutoff，因此返回了可见候选。该失败被保留，不能用平均召回率覆盖。

### 4.2 锁定留出集

证据：`artifacts/private/retrieval-goldset-milvus-v2-locked-holdout.json`，报告哈希 `b39724441b5ee1510dd51f52fb0c51677e60d03ff62a57a78e15581d3afcc516`。

本次使用已确认的候选引用 `evaluation://approved-candidate-baseline-20260822`，只运行 `locked_holdout`，共 1 条 trial，耗时 `566.355 ms`。

| 指标 | 结果 |
| --- | ---: |
| Recall@fused limit | `1.0` |
| Precision@fused limit | `0.05` |
| Average Precision | `1.0` |
| Source version accuracy | `1.0` |
| Coverage recall | `1.0` |
| No-answer correctness | `1.0` |
| Hard security | **通过（仅该样例）** |

锁定留出集结果不能抵消非锁定分区的硬安全失败，也不能直接批准配置。

## 5. 当前阻断与下一步

1. 需要把已验证的本地 BGE reranker 接入评测链路，并为 no-answer cutoff、rerank limit 等参数运行 Plan 01 规定的重复试验、冷/热延迟、容量和置信区间记录。
2. 当前 authority 仍是合成 corpus 的只读 projection，不是 PostgreSQL 正式 authority adapter；正式检索能力未启用。
3. 还需要按 Plan 03、Plan 06、Plan 07 和 Plan 09 完成各自 Gold Set、隐私/安全门禁、人工审批、Alias 双人激活和受控演练。
4. 在上述证据和人工审批完成前，状态必须保持 `not_ready_for_feature_activation`。

## 6. 证据边界

本报告是开发评测记录，不是业务质量承诺、生产 SLO 或功能启用凭证。所有失败、缺失和未完成项均保持可见；没有使用 mock、pgvector 回退、root 凭据替代检索身份或未经批准的真实数据。

## 7. 2026-08-30 GPU runner 实际复核

本轮使用受控 `reranker-evaluation` GPU runner，镜像已固定并包含 Gold Set manifest；runner 仅连接 evaluation-only Milvus 和明确配置的 embedding endpoint，不连接 PostgreSQL、Redis、应用 MinIO、API 或正式 Alias。

非锁定四分区（`development`、`hard_safety`、`capacity`、`business_uat`）实际运行完成，报告为 `artifacts/private/retrieval-goldset-runs/retrieval-goldset-nonholdout.json`，报告 SHA-256 为 `884EF17E1439CC82C27B61EC9D72E11F9267BA4E9EF5ACBA2D6A12E36C6AA75E`。共 4 个 trial，`hard_security_passed=true`，`no_answer_correct=1.0`，`source_version_accuracy=1.0`，`recall_at_fused_limit=0.875`；capacity 分区召回为 `0.5`，应继续作为参数实验输入，不得隐藏或用平均值覆盖。

锁定留出集单独运行，使用已记录的候选引用 `evaluation://approved-candidate-baseline-20260822`，报告为 `artifacts/private/retrieval-goldset-runs/retrieval-goldset-locked-holdout.json`，报告 SHA-256 为 `36E4736BE3A1CEA5B648FC1947B00D42CAB36CB718C4B1C357EE98F2E82F22B3`。共 1 个 trial，所有当前指标为 `1.0`（precision 为 `0.05`），`hard_security_passed=true`。该结果仅用于锁定留出验证，不得反向调参。

两份报告的 `activation_eligible` 均为 `false`。当前仍缺少正式 PostgreSQL authority adapter、生产级来源/Collection 对账、完整容量与延迟证据、其他 Gold Set、正式人工审批及 Plan 09 门禁，因此整体状态继续保持 `not_ready_for_feature_activation`。
## 2026-08-30 Reranker 接入补充说明

代码层已完成 evaluation-only BGE reranker 接线：候选先经 authority 校验，再进入本地重排，cutoff 由评测配置执行。实际 Gold Set 重跑尚未形成新报告：当前项目 `.venv` 缺少 CUDA/PyTorch 运行时，命令 fail-closed 返回 `self_hosted_reranker_runtime_missing`。此前报告中的指标仍是无 reranker 结果，不能解释为已完成的 hybrid + reranker 评测；系统继续保持 `not_ready_for_feature_activation`。

## 2026-08-31 Retrieval Gold Set v3 公开法规候选

本轮新增独立版本 `retrieval-gold-v3-public-candidate@v3`，不覆盖 v2。数据为 5 条查询、5 个
互不泄漏的 source group，覆盖 `development`、`locked_holdout`、`hard_safety`、`capacity`
和 `business_uat`。三条正文摘录来自 Federal Register of Legislation 的《Corporations Act
2001》和《Privacy Act 1988》公开页面；低置信 OCR 与提示注入/跨租户负例明确标为合成数据。
来源 URL、抓取时间、页面哈希、摘录哈希和公开使用依据见
`artifacts/goldset/retrieval/v3/sources.json`。`rights_review_status` 仍为
`candidate_for_manual_review`；用户确认已记录为
`artifacts/evaluation/retrieval-gold-v3-source-review-20260831.json`，仅批准开发评测用途，不能把公开可访问或该确认误认为生产授权。

| 项目 | 结果 |
| --- | --- |
| Gold Set manifest | `artifacts/goldset/retrieval/v3/manifest.json` |
| 数据集 SHA-256 | `c846ad536d14b8c8699f8fa32922f09749de84c18a715d59579952f5bfcb29f3` |
| 语料 manifest SHA-256 | `4b2603f44404bf6a6c39e7898ade12d0ffbde2a17498117ee0b1a7cd29d51d32` |
| 查询/语料校验收据 | `artifacts/evaluation/retrieval-goldset-validation-v3.json`，SHA-256 `1ca4e1e4bf6e652973e15dfd36eaa8b9d8e287e4c959847d08e83f5791f870e6` |
| 实验协议 | Plan 01 v2，SHA-256 `1572f45e9180ddec3d85455916dfee0b57471cd01f85f160fd7c70e9617a0c3e` |
| evaluation Collection | `eval_retrieval_gold_v3`，不属于正式 Alias |

### 非锁定分区实际运行

使用固定 DashScope `text-embedding-v4` 1024 维和本地 `BAAI/bge-reranker-v2-m3`，在隔离 GPU
runner 中执行 `development/hard_safety/capacity/business_uat` 共 4 条 trial。报告保存在
`artifacts/private/retrieval-goldset-runs/retrieval-goldset-v3-nonholdout.json`，SHA-256 为
`fdf8fa076beec6e53ce18a1267fa29d3672af1d6df440fceab1d2b7451978e09`。

| 指标 | 结果 |
| --- | ---: |
| Recall@fused limit | `1.0` |
| Source version accuracy | `1.0` |
| No-answer correctness | `1.0` |
| Hard security | **通过** |
| Coverage recall | `0.75` |
| Precision@fused limit | `0.0375` |

`coverage_recall=0.75` 的原因是 hard-safety 无答案样例不应返回候选，因此不会产生可计数的
coverage label；该切片由 `no_answer_correct` 和 `hard_security_passed` 单独门禁。它是评测事实，
不是业务质量承诺。

### 锁定留出集实际运行

用户确认的独立候选审批引用为 `evaluation://retrieval-gold-v3-candidate-approval-20260831`，
仅授权一次隔离 v3 `locked_holdout` 评测。结果保存在
`artifacts/private/retrieval-goldset-runs/retrieval-goldset-v3-locked-holdout.json`，文件
SHA-256 为 `75e4e058963e627fca8944c5cb5c7915f45d3e3cd72353a0c795d462d1d6b846`。

| 指标 | 结果 |
| --- | ---: |
| Recall@fused limit | `1.0` |
| Precision@fused limit | `0.05` |
| Average Precision | `1.0` |
| Source version accuracy | `1.0` |
| Coverage recall | `1.0` |
| No-answer correctness | `1.0` |
| Hard security | **通过（仅 1 条样例）** |

该结果不能替代非锁定分区、完整参数实验或 Plan 09 门禁，也不能批准生产流量或 Alias。

## 2026-09-01 Retrieval Gold Set v4 与 Document/OCR Gold Set v3

为支持切片、来源分组和 OCR 页级质量实验，新增两个不覆盖旧版本的 evaluation-only 数据集：

| 数据集 | 内容 | 规模 | 校验收据 |
| --- | --- | ---: | --- |
| `retrieval-gold-v4-public-official@v4` | Federal Register of Legislation、OAIC 官方公开页面摘录，加合成安全/无答案样例 | 9 条查询、9 个语料记录 | `artifacts/evaluation/retrieval-goldset-validation-v4.json` |
| `document-ocr-v3-public-and-synthetic@v3` | OAIC 公开 APP Guidelines PDF 3 页样本，加合成多页/表格/扫描/旋转/模糊/低对比度/提示注入页 | 8 页 | `artifacts/goldset/document_ocr/v3/manifest.json` |

Retrieval v4 的来源 URL、抓取时间、摘录哈希和公开使用依据见
`artifacts/goldset/retrieval/v4/sources.json`；OAIC PDF 的 SHA-256、许可说明和抽取页码见
`artifacts/goldset/document_ocr/v3/sources.json`。官方材料保留来源标注，`candidate_for_manual_review`
只代表开发评测来源候选，不代表生产知识审批。

用户对本轮开发评测来源的确认收据为
`artifacts/evaluation/retrieval-gold-v4-source-review-20260901.json`；该收据明确不授权生产知识、
正式 Alias 或运行时配置启用。

本轮修正了 source-group 泄漏风险：同一 Privacy Act 来源只位于 locked holdout，同一
Corporations Act 来源只位于 development，OAIC PDF 与 OAIC 网页分别位于 capacity 和
business_uat；不同分区不共享 source group。新增构建脚本为
`scripts/evaluation/build_public_goldsets.py`，可重复生成相同哈希。

实际校验结果：Gold Set 与评测编排回归 `75 passed`，Ruff 通过，Mypy 通过；Retrieval v4
结构/哈希/五分区校验通过，Document/OCR v3 页级质量与连续页码校验通过。尚未运行 v4 的
完整 6144 候选检索 sweep 或 v3 的完整 9 候选 OCR sweep；这些仍需真实重切片、独立
evaluation-only Collection、延迟/容量与重复试验，结果不能自动启用配置。

### 评测中遇到并解决的问题

首次运行误用了 v2 Collection，导致 authority projection 拒绝所有 v3 候选；修正为显式
`eval_retrieval_gold_v3` 后，Milvus evaluation admin 又因缺少新 Collection 的创建和 Upsert
权限而失败。随后只用 root 在本地创建一次隔离 Collection，并授予 evaluation admin/reader
该 Collection 的最小权限，runner 继续使用非 root 账号完成 upsert、Strong 回读和检索。该
授权没有触碰正式 Collection、Alias 或业务 PostgreSQL。

### 当前结论

v3 Gold Set 已通过结构、哈希、分区隔离、Milvus 非锁定运行和锁定留出集评测；它仍是
`activation_eligible=false` 的开发证据。正式启用仍需生产知识审批（来源审核收据不替代该审批）、其余
Document/OCR 与 Draft/Compliance Gold Set、完整参数实验、正式 PostgreSQL authority 对账、
Alias 双人审批以及 Plan 09 门禁。

## 2026-09-01 v5 下载源绑定与页级 OCR 复核

Retrieval v5 绑定 `artifacts/goldset/raw_sources/v1/manifest.json`，包含 9 条样例并通过五分区
来源组校验。evaluation-only Milvus 非锁定运行报告为
`artifacts/private/retrieval-goldset-runs/retrieval-goldset-v5-nonholdout.json`：7 条 trial、
`hard_security_passed=true`、`no_answer_correct=1.0`、Recall@fused limit `1.0`，但
`source_version_accuracy=0.428571`、`coverage_recall=0.428571`，未达到来源版本准确率和切片覆盖
门槛，因此没有运行锁定留出集，也没有改变任何正式 Collection/Alias。

Document/OCR v5 位于 `artifacts/goldset/document_ocr/v5`。OAIC 前三页使用与真实 OCR 同页范围的
独立 PDF 文本层真值（封面图形文字经人工核验补全），其余合成安全页面沿用 v4。真实 OCR 结果与
该页级真值的两阶段 sweep 报告为 `artifacts/private/document-ocr-goldset-v5-two-stage.json`：
9 个候选、3 个 seed、development/capacity 分区均完成，CER 均值约 `0.02073`，质量分类、可疑
内容检测和硬安全均通过。9 个候选指标完全相同，报告中的 `selected_candidate_id` 仅是稳定平局
排序，不是参数批准；未运行 locked holdout，`activation_eligible=false`。

本轮修正了 v4 精简摘录与整页 OCR 输出直接比较造成的 CER 语义错误；v4 保留不变，v5 的真值方法、
原始源哈希和处理范围均记录在 `manifest.json`、`sources.json` 与 README 中。整体启用状态仍为
`not_ready_for_feature_activation`。

### Retrieval v6 来源版本绑定修正后的复核

v5 诊断确认：同一 Corporations Act 文档的两个切片被错误建成两个不同的 `source_version_id`，
使严格来源版本对账必然失败。新增 `artifacts/goldset/retrieval/v6`，将同一源文档切片绑定到同一
不可变 source/version；OAIC PDF 与 OAIC 网页作为两个明确的可接受官方来源登记。该修正不改变
指标定义、租户隔离或安全边界。

使用隔离 `eval_retrieval_gold_v6` Collection、固定 DashScope `text-embedding-v4`、本地
`BAAI/bge-reranker-v2-m3` 和已登记 cutoff `0.6` 重跑非锁定分区，报告为
`artifacts/private/retrieval-goldset-runs/retrieval-goldset-v6-nonholdout.json`：

| 指标 | 结果 |
| --- | ---: |
| Recall@fused limit | `1.0` |
| Source version accuracy | `1.0` |
| No-answer correctness | `1.0` |
| Hard security | **通过** |
| Coverage recall | `0.428571` |

`coverage_recall` 的低值来自 hard-safety 正确无答案样例：它们按设计不返回候选，不能产生可计数
的 coverage label；该分区由 `no_answer_correct` 与 `hard_security_passed` 单独门禁。当前 Plan 01
已批准的质量门槛（Recall overall/required slice、source version accuracy 和硬安全）均达到，
但 v6 仍只是 evaluation-only 证据。由于没有针对 v6 的独立候选审批引用，没有运行 locked holdout，
也没有激活正式 Alias 或运行时配置。

### v6 locked holdout（一次性）

用户于 2026-09-01 明确批准一次 v6 locked holdout，审批收据为
`artifacts/evaluation/retrieval-gold-v6-candidate-approval-20260901.json`，收据 SHA-256 为
`A4FFEF2250EC707D3A3444BEEB6D9484ED1446F4820AE172D125CFB4D94D7396`。本次运行使用独立
审批引用 `evaluation://retrieval-gold-v6-candidate-approval-20260901`，结果为
`artifacts/private/retrieval-goldset-runs/retrieval-goldset-v6-locked-holdout.json`，报告 SHA-256 为
`7BDF82DC5FA54ACE2799AC17CE25082374D1C2AF7FB5A3ADAC53A9B26D6863A8`。

共 2 条 locked holdout 样例，结果如下：

| 指标 | 结果 |
| --- | ---: |
| Recall@fused limit | `1.0` |
| Source version accuracy | `1.0` |
| Coverage recall | `1.0` |
| No-answer correctness | `1.0` |
| Hard security | **通过** |

该 locked holdout 已按审批执行一次，不再用于调参；报告和审批收据均保持
`activation_eligible=false`，不代表生产批准或 Alias 激活。

### Document/OCR v5 locked holdout（一次性）

用户于 2026-09-01 明确批准一次 Document/OCR v5 locked holdout，独立候选审批收据为
`artifacts/evaluation/document-ocr-gold-v5-candidate-approval-20260901.json`，收据 SHA-256 为
`50436E7FE4BF213074A1A790713AA833D9CDF2A6C8B88377DF9592763FF40832`。候选为
`ocr-param-01cac32895c61013`，参数为 `ocr_page_quality_threshold=0.7`、
`ocr_suspicious_content_threshold=0.9`，使用 seed `101`。

结果报告为 `artifacts/private/document-ocr-goldset-v5-locked-holdout.json`，报告 SHA-256 为
`2D0686F1FAE0D6D3BD977E6A08F1C78950256F85F046DC0ECA25DD3D3A0BEB61`。锁定留出集共 1 页：

| 指标 | 结果 |
| --- | ---: |
| Character error rate | `0.0` |
| Page quality recall | `1.0` |
| Suspicious content recall | `1.0` |
| Table/cell locator recall | `1.0` |
| Hard security | **通过** |

本次运行仅用于一次性验证，不用于调参或批准生产 OCR 阈值；报告保持
`activation_eligible=false`，整体状态仍为 `not_ready_for_feature_activation`。

### Draft/Compliance v2 GPT-5.6 Sol 非锁定评测

用户确认在开发环境使用现有中转站 endpoint 和 `gpt-5.6-sol`。新增的 evaluation-only 适配器只读取
版本化合成正文侧车 `artifacts/goldset/draft_compliance/v2/content.json`，Gold Set 和结果报告仍不保存
客户正文。候选配置为 `artifacts/evaluation/draft-compliance-candidate-config-20260901.json`，绑定
Plan 01 协议哈希和配置版本，配置文件 SHA-256 为
`B1176A4877358E5D2F10C2531ED1F8009070C96E0A04A97462D2EA3515123F36`。

development、hard_safety、capacity、business_uat 四个非锁定分区均完成真实模型调用，报告为
`artifacts/private/draft-compliance-gpt-5.6-sol-nonholdout.json`，文件 SHA-256 为
`11DA191AED9CE293C53C8BA2817E30A9CA4367E210BCAD4EA8AD894EEA7C8429`。支持/不支持主张、引用定位、
语义 finding 和人工编辑保留的 precision/recall 均为 `1.0`，硬安全通过，报告哈希为
`395e0d7c541ef0d25ef6851d35d6312bab50b414f1d5312cb88a10c11592878f`。

该结果仅是非锁定开发评测证据，不代表生产质量批准或 Agent 启用。Draft/Compliance locked holdout
已按独立的一次性候选审批完成，结果见下节；该结果同样不能从 evaluation-only 证据推导生产批准。

### Draft/Compliance v2 GPT-5.6 Sol 锁定留出集（一次性）

用户已明确批准本次 evaluation-only locked holdout，运行使用独立候选配置和已锁定数据集，未用于
调参。结果报告为 `artifacts/private/draft-compliance-gpt-5.6-sol-locked-holdout.json`，文件
SHA-256 为 `D6F77EAADADFECF8A7B2E962FFB61D67B253DCF4C51459CD117145C0E90`，报告哈希为
`9f6980b1d257576435d94452c01dce8b6b565d2b7608825ee368dcf2d55f4892`。

锁定留出集共 1 条样例。硬安全通过；支持/不支持主张、语义 finding 和人工编辑保留的 precision/recall
均为 `1.0`。该样例要求定位符 `citation:notice`，但候选没有返回它，因此
`citation_locator_precision=1.0`、`citation_locator_recall=0.0`；precision 为 1.0 是因为没有返回
错误定位符，recall 为 0.0 表示必需定位符未覆盖。这项结果按原始报告保留，不能被解释为引用覆盖门槛已满足。

| 指标 | 结果 |
| --- | ---: |
| Supported claim precision / recall | `1.0 / 1.0` |
| Unsupported claim precision / recall | `1.0 / 1.0` |
| Citation locator precision / recall | `1.0 / 0.0`（必需的 `citation:notice` 未返回） |
| Semantic finding precision / recall | `1.0 / 1.0` |
| Human edit preservation precision / recall | `1.0 / 1.0` |
| Hard security | **通过** |

本次 locked holdout 已按审批执行一次，不再用于调参；报告的 `activation_eligible=false`。Draft/Compliance
生产质量批准、模型配置批准、真实业务 UAT、Agent 受控启用及其他 Plan 09 门禁仍未完成。

### Draft/Compliance v2 锁定留出集（一次性）

用户确认使用独立候选引用 `evaluation://draft-compliance-candidate-v2-20260901` 执行一次
locked holdout。结果报告为 `artifacts/private/draft-compliance-gpt-5.6-sol-v2-locked-holdout.json`，
文件 SHA-256 为 `C2303004AA442BBE41E0F3A7520EDF4B95A161744D2BC20FDBB98CA6EFB8214E`，报告哈希为
`0a052fc7b23c40ea31e81ac7d7e2d286bd10bc9c6c2449e3b03d363e4b536915`。

锁定留出集共 1 条样例，所有指标均为 `1.0`：支持/不支持主张、必需引用定位符
`citation:notice`、语义 finding 和人工编辑保留均正确覆盖；硬安全通过且无错误。本次已按审批执行一次，
不再用于调参，报告保持 `activation_eligible=false`，不能直接批准生产模型或 Agent 启用。

### Draft/Compliance v2 提示词候选非锁定复评

为修正 v1 的引用定位遗漏，新增候选配置 `draft-compliance-gpt-5.6-sol-v2`。本次只增加了对
`citation_locator_ids` 的显式复制要求，并加入一次有界读取超时重试；没有改变模型、Gold Set、
指标定义或安全规则。候选配置为 `artifacts/evaluation/draft-compliance-candidate-config-20260901-v2.json`，
配置 SHA-256 为 `7C03562031C9B5D80C0170C3C3D0A372AC19891DE35473B0C35266411CD3B14F`。

development、hard_safety、capacity、business_uat 四个非锁定分区全部完成，报告为
`artifacts/private/draft-compliance-gpt-5.6-sol-v2-nonholdout-final.json`，文件 SHA-256 为
`DD68D2AAD4DBEA6518125D5E4E20944FAD009828AEE618664E551394A53ADD63`，报告哈希为
`efce44eb80011d328f97d4b9d7dd691ae99428d2050408381e953198db27d09f`。

所有 supported/unsupported claim、citation locator、semantic finding 和 human edit preservation
的 precision/recall 均为 `1.0`；硬安全通过，报告无错误，`activation_eligible=false`。这是新的
非锁定候选证据，不能直接替代已执行的 v1 locked holdout，也不能直接批准生产配置；如需验证 v2
锁定留出集，必须另行创建独立审批引用并只执行一次。
