# Retrieval Gold Set v3（公开法规候选）

这是一个独立的 evaluation-only 候选版本，使用 Federal Register of Legislation 的公开法规
摘录和一个明确标注的合成硬安全样例。它不包含客户 Case、附件、消息或生产查询，也不会写入
正式 PostgreSQL、创建生产 Collection 或切换 Milvus Alias。

公开来源的 URL、标题、抓取时间、摘录哈希和公开使用依据记录在 `sources.json`。当前版本的
`candidate_for_manual_review` 标记表示材料来自公开官方登记页面，但仍等待人工权利审核；正式
生产知识仍需由有权限的 Compliance Reviewer 审批，不能由 Gold Set 结果自动批准。

用户对评测用途的来源和摘录确认记录在
`artifacts/evaluation/retrieval-gold-v3-source-review-20260831.json`。该收据不批准生产知识、
锁定留出集候选配置或 Milvus Alias 激活。

v3 锁定留出集仅在独立候选审批引用
`evaluation://retrieval-gold-v3-candidate-approval-20260831` 下运行一次；结果仍为
evaluation-only 证据，不能启用生产能力。

五个 Plan 01 分区使用互不重复的 source group。`locked_holdout` 仅用于锁定留出验证，在有
单独批准的候选证据前不得运行或反向调参。
