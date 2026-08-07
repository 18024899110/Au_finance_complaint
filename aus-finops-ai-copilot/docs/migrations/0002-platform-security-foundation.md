# 0002 平台安全基础迁移

## 范围

`0002_platform_security_foundation` 在开发环境把旧的单租户、单角色用户记录扩展为租户成员关系、角色分配、独立授权、平台四眼审批、版本化配置和 Kill Switch 基础表。它还为 `audit_logs` 增加结构化 actor 字段，并在 PostgreSQL 中禁止审计记录更新和删除。

这是一项开发环境迁移，不是既有生产环境的原地升级方案。

## 迁移前检查

在目标数据库执行：

```sql
SELECT role, count(*)
FROM users
GROUP BY role
ORDER BY role;

SELECT count(*) AS audit_log_count
FROM audit_logs;
```

确认数据库是专用开发或测试数据库。集成测试必须使用名称以 `_test` 结尾的数据库，不能使用 `copilot` 或 `finops`。

## 旧角色映射

| 旧角色 | 新成员角色 |
| --- | --- |
| `operator` | `case_handler` |
| `reviewer` | `compliance_reviewer` |
| `compliance_lead` | `compliance_reviewer` |
| `admin` | `system_administrator` |
| `viewer` 或未知值 | 不分配角色，写入迁移异常 |

迁移不会推断 Knowledge Manager 或 Audit / Risk Reader，不会向迁移得到的管理员授予任何 Case 资源授权，也不会向 `compliance_lead` 推断 Legal Hold 授权。

## 回填与重试

迁移将 `users.tenant_id`、`users.role` 分别改名为 `legacy_tenant_id`、`legacy_role` 并保留原值。每个旧用户生成一个成员关系，已知旧角色生成一个活动角色分配。

`migration_runs` 使用 `(revision, batch_key)` 唯一键记录 `legacy_user_backfill`。校验和是按 `user_id` 排序后的以下行以换行连接后计算的 SHA-256：

```text
user_id|legacy_tenant_id|legacy_role|membership_status
```

同一 revision 的重复执行不会创建额外成员、角色分配或迁移运行记录。若升级过程因基础设施失败中断，PostgreSQL 的事务会回滚；修复环境后再次执行 Alembic upgrade，而不是手工重写回填结果。

## 验证

```powershell
$env:TEST_DATABASE_URL = 'postgresql+asyncpg://copilot:copilot@127.0.0.1:5432/finops_test'
python -m pytest apps/api/tests/integration/test_security_migration.py apps/api/tests/integration/test_audit_immutability.py -q
python -m alembic -c apps/api/alembic.ini current
```

必须确认：成员数量与旧用户数量一致；未知角色只出现在 `migration_runs.details.unknown_roles`；审计 UPDATE/DELETE 被拒绝；同一用户不能决定自己提出的审批请求。

## 前滚与受限回退

常规修复采用前滚新 migration。`0002 -> 0001` 回退只用于没有新审批记录、且没有迁移完成后新增审计事件的空开发夹具。

回退前 migration 会检查这些条件并拒绝删除新审计或审批历史。旧 `audit_logs` 从不由迁移删除。被拒绝后不得手工删除审计或审批数据来强行回退；应保留数据并通过新的前滚 migration 修复。
