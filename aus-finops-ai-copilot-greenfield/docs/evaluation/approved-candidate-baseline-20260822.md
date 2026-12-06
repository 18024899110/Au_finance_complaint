# 已确认的评测候选基线

日期：2026-08-22

用户已确认以下候选仅用于开发环境评测，不代表正式运行时启用：

- Agent 主模型：`GPT-5.6 Terra`
- Embedding：`text-embedding-3-large`
- 第二阶段 Cross-Encoder：`BAAI/bge-reranker-v2-m3`

Embedding 维度、chunk、Top-K、RRF、HNSW、reranker cutoff、预算和 SLO 仍必须经过已注册
Plan 01 实验协议与锁定留出集决定。第一版不启用静默模型 fallback。

历史经验继续遵守：临时假名映射最长 24 小时、发布后每 90 天重扫、隐私审核与知识发布
必须由不同人完成；无法排除重新识别风险的候选拒绝并隔离。

机器可读登记见 `artifacts/evaluation/approved-candidate-baseline-20260822.json`。
该登记不会写入 ActiveConfiguration，也不会打开 Agent、Milvus Alias 或历史经验检索。
