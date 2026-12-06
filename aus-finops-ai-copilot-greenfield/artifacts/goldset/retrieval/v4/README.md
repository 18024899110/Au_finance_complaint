# Retrieval Gold Set v4（官方公开材料候选）

本版本为 evaluation-only，包含 Federal Register of Legislation、OAIC 公开指南摘录以及明确标记的合成安全/无答案样例。没有客户 Case、附件、消息或真实个人信息。

官方页面 URL、摘录哈希、抓取时间和用途依据见 `sources.json`。`candidate_for_manual_review` 只表示评测来源候选，不代表生产知识审批。五个 Plan 01 分区的 source group 互不重复；`locked_holdout` 只能在独立候选审批引用下运行一次。

该版本不能创建正式 Collection、切换 Alias、修改 PostgreSQL 业务真相或自动启用运行时配置。
