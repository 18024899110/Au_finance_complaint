# DashScope Embedding 基线连通性

本说明只覆盖 Plan 01 固定基线的合成连通性探针，不启用检索、Milvus、Agent 或任何业务数据处理。

在本地 `.env` 设置并保持 Git 忽略：

```text
DASHSCOPE_API_KEY=...
DASHSCOPE_BASE_URL=https://your-workspace.cn-beijing.maas.aliyuncs.com/compatible-mode/v1
DASHSCOPE_EMBEDDING_MODEL=text-embedding-v4
DASHSCOPE_EMBEDDING_DIMENSION=1024
```

`DASHSCOPE_BASE_URL` 必须是百炼业务空间的 OpenAI-compatible 地址，使用 HTTPS 并以
`/compatible-mode/v1` 结尾。API Host 本身和 DashScope 原生 `/api/v1` 地址不适用于此适配器。

先执行不联网检查：

```powershell
.\.venv\Scripts\python.exe scripts\evaluation\run_dashscope_embedding_probe.py
```

显式确认后，探针才会发送固定合成句：

```powershell
.\.venv\Scripts\python.exe scripts\evaluation\run_dashscope_embedding_probe.py --confirm-network --write-private-result
```

私有结果写入 Git 忽略的 `artifacts/private/embedding-probes/`，不保存 API Key、Base URL、输入
文本、向量、Gold Set 查询或 Case 数据。探针成功只证明该固定维度的 Provider 连通性；它不是
Gold Set 结果、数据处理批准、参数选择或功能启用。
