# Greenfield 重建审核摘要

**结论：** 不再升级或修补旧项目。目标系统在全新的独立项目
`aus-finops-ai-copilot-greenfield/` 中从零实现，旧项目完整保留且不被修改、移动或删除。

## 保持不变

- 面向金融机构内部人员的投诉处理 Copilot；
- 五类人类角色、四眼审批、租户隔离、Evidence Ledger、六个 Agent；
- PostgreSQL 为业务真相，Milvus 为唯一活动检索副本；
- 当前 Case 附件全量事实扫描，政策和经验的严格检索边界；
- Outbox、Celery、lease、heartbeat、checkpoint、Strong 回读和审计；
- 文件安全、OCR 页级质量、未批准 Draft 不能导出；
- 开发环境优先，生产上线另行设计。

## 不再做的事

- 不迁移、修补或复用旧业务代码；
- 不把旧 pgvector、`historical_case`、旧角色层级、旧泛检索接口带入新项目；
- 不在新项目中做旧数据导入。未来若需要导入，另写数据迁移与隐私审批计划。

## 九个阶段

1. 平台、安全、RBAC、审计、配置和实验协议。
2. Conversation/Turn/Run、Outbox、可靠执行和 SSE。
3. 附件安全、OCR、Evidence 和 Milvus 索引。
4. 政策治理与混合检索。
5. Harness 与六 Agent。
6. Draft、Citation、Compliance、审批和导出。
7. 默认关闭的租户内脱敏历史经验。
8. 三栏工作区和审核界面。
9. 全系统验证与受控开发启用。

每个阶段完成后先运行匹配测试并写入测试/错误记录，再提交给人工审核；未经审核不进入下一阶段。

## 这次需要确认

批准后，我会创建全新的 `aus-finops-ai-copilot-greenfield/` 项目并从 Plan 01 开始，不再修改旧项目。
