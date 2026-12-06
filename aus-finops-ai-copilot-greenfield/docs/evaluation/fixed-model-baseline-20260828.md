# 固定模型基线（2026-08-28）

用户已确认本轮开发评测暂不比较模型候选，而是在固定模型条件下用 Gold Set 评测检索、OCR
和运行参数。机器可读记录为
`artifacts/evaluation/plan01-fixed-model-baseline-v2.json`，参数空间与协议为
`plan01-parameter-space-v2.json` 和 `plan01-experiment-protocol-v2.json`。

固定条件如下：

- Agent LLM：`gpt-5.6-terra`，通过现有 OpenAI-compatible relay；它只通过合成对话连通性检查。
- Dense Embedding：DashScope `text-embedding-v4`，1024 维，使用 DashScope OpenAI-compatible
  endpoint；真实业务数据发送前仍需要 Provider 数据处理审查。
- Second-stage reranker：self-hosted `BAAI/bge-reranker-v2-m3`；尚未部署或验证时，Retrieval
  Gold Set 不得伪装为完整执行。

这不是运行时启用批准。Milvus Alias、Agent、检索和导出均继续 fail-closed。模型、Provider、
Embedding 维度、reranker 版本或预处理版本变化时，必须创建新的固定基线、重新绑定协议并重跑
受影响参数评测。
