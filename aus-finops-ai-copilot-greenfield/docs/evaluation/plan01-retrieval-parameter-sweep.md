# Plan 01 检索参数实验协调层

## 用途

`packages.evaluation.retrieval.parameter_sweep` 是只读、evaluation-only 的实验协调层。
它负责把 Plan 01 已登记的有界参数空间展开为可复现候选，按 seed 和数据集分区调用评测
适配器，并汇总结果。它不连接业务 PostgreSQL，不写正式配置，不创建或切换正式 Milvus
Collection/Alias，也不能把结果解释为启用批准。

2026-09-01 用户已确认保留当前登记的 12 个检索参数和 2 个 OCR 参数及其候选值。确认收据为
`artifacts/evaluation/plan01-parameter-space-approval-20260901.json`；该确认仅允许开发评测，
不代表已选择参数或批准运行时启用。

## 候选和配置

- 候选键按稳定排序展开，候选 ID 是参数 JSON 的 SHA-256 内容指纹。
- 允许的运行参数仅包括 chunk、overlap、Dense/BM25/fused/rerank limit、RRF `k`、
  HNSW、reranker cutoff；未知键直接拒绝。
- HNSW 嵌套字段通过受控映射更新，并重新计算 `configuration_hash`。
- 模型、Provider、embedding 维度和 reranker 版本不在本层变更；它们必须来自已登记的
  固定模型基线。变更模型必须创建新的基线和新的协议绑定。
- 候选数量由 `max_candidates` 限制，空空间、空值和非标量值拒绝执行。

## 分区和重复试验

默认只运行 `development` 与 `capacity`。`locked_holdout` 必须显式传入独立批准标志，
防止锁定留出集被调参污染。每个候选会对所有 seed 和所选分区执行一次；回调结果必须
携带匹配的候选 ID、seed 和分区。

随机评测应在调用本层前完成 Plan 01 要求的预实验方差登记，并传入不同 seed。结果按指标
汇总 mean、median、p95；样本数大于 1 时生成确定性 bootstrap 95% 区间。非有限指标、
回调错误和任一硬安全失败均保留在候选结果中，不能由平均指标覆盖。

## 与真实 Gold Set 的关系

本层只提供通用协调接口。真实 Milvus Gold Set runner 仍必须自行完成：独立评测 Collection
与凭据、候选向量写入、Strong 回读、PostgreSQL authority 校验、来源级对账、reranker 和
锁定留出集报告。只有这些证据都存在并经过 Plan 09 门禁与人工审核，才可讨论受控开发
能力；当前系统状态保持 `not_ready_for_feature_activation`。

候选 Collection 的开发环境准备已由 `packages.evaluation.retrieval.milvus_candidate_provisioner`
固化：root/Collection Admin 只创建精确的 `eval_retrieval_gold_v7_*` 物理 Collection，
然后向 `milvus_evaluation_admin` 和 `milvus_evaluation_reader` 授予该单个 Collection 的
最小 Upsert/Query/Search 权限。评测 admin 不获得全局 `CreateCollection`，Worker 和正式
Alias 账户不参与该路径。该组件只负责隔离准备，不能替代候选搜索、Strong 回读、authority
reconciliation 或参数批准。

单候选编排已由 `packages.evaluation.retrieval.candidate_runner.run_candidate` 提供：它先从
source-window context 生成候选 corpus，再绑定动态 Gold Set chunk 真值，完成隔离 Collection
准备和 seed，最后把现有 Milvus hybrid reader、authority validation、reranker 与统一
`RetrievalEvaluationRunner` 串起来。该函数不会自动执行 locked holdout，也不会删除或切换
正式 Alias；广泛 screening 仍需真实运行输出、来源对账、延迟/容量记录和协议绑定报告。

## 最小调用示例

```python
from packages.evaluation.retrieval import run_parameter_sweep

results = await run_parameter_sweep(
    candidate_space={"dense_limit": (20, 50), "rrf_k": (40, 60)},
    seeds=(101, 202),
    evaluate=adapter.evaluate,
)
```

## 参数域隔离

统一登记表 `artifacts/evaluation/plan01-parameter-space-v2.json` 同时包含检索和
Document/OCR 参数，但两者必须由不同评测器执行。检索扫描只接受以下检索参数：
chunk 大小/重叠、Dense/BM25/fused/rerank limit、RRF `k`、HNSW 参数和 reranker
cutoff。`ocr_page_quality_threshold` 与 `ocr_suspicious_content_threshold` 属于
Document/OCR Gold Set，调用检索扫描时会显式失败，并返回
`ocr_parameters_require_document_sweep`；这避免 OCR 阈值被错误地绑定到 Milvus
Collection 或检索报告。调用 `split_parameter_space` 可在共享注册表读取时得到两个
独立空间。

Document/OCR 扫描使用 `packages.evaluation.documents.run_parameter_sweep`，只允许
上述两个 OCR 阈值，并通过现有 `packages.evaluation.documents.runner.run_candidate`
逐候选生成页级 Gold Set 报告。每个回调报告都必须保持 `activation_eligible=false`；
扫描结果只能作为 Plan 01/Plan 03 的实验证据，不能直接改变附件状态或启用阈值。

评测适配器必须自行绑定版本化 Gold Set manifest、协议哈希和配置哈希；不得把原始 query、
客户资料、API key 或隐藏思维链写入结果。

## 当前执行收据（2026-09-01）

`scripts/evaluation/run_retrieval_parameter_sweep.py --preflight` 已验证注册空间为 6144
个 Retrieval 候选。真实单候选 smoke 使用 v7 context bundle、隔离 Milvus Collection、
DashScope embedding 和本地 BGE reranker 完成；硬安全、Recall 和 source-version 检查通过，
但 coverage/AP 未达到已批准质量门槛。完整非锁定 screening/confirmation 由同一脚本执行，
输出仍是 evaluation-only；在该执行完成并完成 authority reconciliation 前，不得运行 locked
holdout 或激活任何正式 Alias。
