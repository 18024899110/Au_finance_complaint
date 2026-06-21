# Troubleshooting Runbook

## Quick Diagnostics

```bash
# Health check
curl https://api.finops.example.com/health
curl https://api.finops.example.com/health/ready

# ECS service status
aws ecs describe-services \
  --cluster aus-finops-prod \
  --services aus-finops-api aus-finops-worker \
  --query 'services[*].{name:serviceName,running:runningCount,desired:desiredCount,status:status}'

# Recent CloudWatch errors (last 30 min)
aws logs filter-log-events \
  --log-group-name /ecs/aus-finops-api \
  --start-time $(date -d '30 minutes ago' +%s000) \
  --filter-pattern '"level":"error"'
```

---

## API Issues

### API returns 502 Bad Gateway

ALB cannot reach healthy ECS tasks.

1. Check ECS tasks are running:
   ```bash
   aws ecs list-tasks --cluster aus-finops-prod --service-name aus-finops-api
   ```
2. Check task logs for startup crash:
   ```bash
   aws logs tail /ecs/aus-finops-api --since 10m
   ```
3. Common causes:
   - `SECRET_KEY` or `DATABASE_URL` missing from Secrets Manager
   - Failed Alembic migration (DB schema mismatch)
   - ECS task ran out of memory (check CloudWatch `MemoryUtilization`)

### API returns 500 on all requests

Check for missing environment variable or DB connection failure:
```bash
aws logs filter-log-events \
  --log-group-name /ecs/aus-finops-api \
  --filter-pattern '"event":"startup"' \
  --limit 5
```

Look for `"error"` fields in startup logs. Most common: `DATABASE_URL` wrong format or DB unreachable.

### API is slow (>5s response times)

1. Check RDS CPU and connections in CloudWatch
2. Check if a long-running query is blocking: connect to DB via bastion and run:
   ```sql
   SELECT pid, now() - query_start AS duration, query
   FROM pg_stat_activity
   WHERE state = 'active'
   ORDER BY duration DESC
   LIMIT 10;
   ```
3. Check if connection pool is exhausted (look for `QueuePool limit` in logs)

---

## Worker / Celery Issues

### Workflow tasks stuck in "queued" status

Worker is not consuming from the queue.

1. Check worker ECS tasks are running:
   ```bash
   aws ecs list-tasks --cluster aus-finops-prod --service-name aus-finops-worker
   ```
2. Check Redis is reachable from worker (look for `Connection refused` in worker logs):
   ```bash
   aws logs tail /ecs/aus-finops-worker --since 10m
   ```
3. Check Celery queue depth in Redis:
   ```bash
   # Via bastion or ECS exec
   redis-cli -u $REDIS_URL LLEN celery
   redis-cli -u $REDIS_URL LLEN workflow
   ```

### Workflow run stuck in "running" for >15 minutes

The Celery task has a 10-minute soft limit (`soft_time_limit=600`). If it exceeds this, Celery raises `SoftTimeLimitExceeded`.

1. Find the stuck task in CloudWatch:
   ```bash
   aws logs filter-log-events \
     --log-group-name /ecs/aus-finops-worker \
     --filter-pattern '"workflow.started"' \
     --limit 20
   ```
2. Look for the `run_id` in question and check if it completed or hit the time limit
3. If the run is truly stuck, manually mark it failed via the API:
   ```bash
   curl -X PATCH https://api.finops.example.com/api/v1/workflow/runs/<run-id> \
     -H "Authorization: Bearer <admin-token>" \
     -d '{"status": "failed", "error_message": "Manually marked failed — timeout"}'
   ```

### LangGraph node failing with OpenAI error

Check for rate limit or quota issues:
```bash
aws logs filter-log-events \
  --log-group-name /ecs/aus-finops-worker \
  --filter-pattern '"RateLimitError"'
```

If rate limited: the retry logic (`max_retries=2` in nodes) should handle transient limits. Persistent rate limits mean the OpenAI quota needs increasing.

---

## Database Issues

### Alembic migration failed mid-deploy

If a migration fails partway through, the DB may be in a partial state.

1. Check current migration head:
   ```bash
   DATABASE_URL=<prod-dsn> alembic current
   ```
2. Check what the failed migration tried to do:
   ```bash
   alembic show <revision>
   ```
3. If the migration added a column that partially exists, you may need to manually fix via psql before running `alembic upgrade head` again
4. Always take an RDS snapshot before migrations on large tables

### pgvector queries are slow

Ensure the HNSW index exists on the `chunks` table:
```sql
SELECT indexname, indexdef
FROM pg_indexes
WHERE tablename = 'chunks' AND indexname LIKE '%embedding%';
```

If missing, rebuild the index (takes time on large tables — do during low-traffic window):
```sql
CREATE INDEX CONCURRENTLY idx_chunks_embedding
ON chunks USING hnsw (embedding vector_cosine_ops);
```

### Database connections exhausted

RDS `max_connections` limit reached.

Short-term fix — kill idle connections:
```sql
SELECT pg_terminate_backend(pid)
FROM pg_stat_activity
WHERE state = 'idle'
  AND state_change < now() - interval '5 minutes';
```

Long-term fix: reduce `DB_POOL_SIZE` in ECS task environment or add PgBouncer.

---

## Document Ingestion Issues

### Document stuck in "processing" status

Ingestion Celery task may have failed silently.

1. Check worker logs for the document ID:
   ```bash
   aws logs filter-log-events \
     --log-group-name /ecs/aus-finops-worker \
     --filter-pattern '"document_id":"<id>"'
   ```
2. If the task errored and the document is stuck, reset via admin endpoint:
   ```bash
   curl -X POST https://api.finops.example.com/api/v1/admin/documents/<id>/retry \
     -H "Authorization: Bearer <admin-token>"
   ```

### S3 upload failing

Check IAM task role has `s3:PutObject` on the documents bucket:
```bash
aws iam simulate-principal-policy \
  --policy-source-arn <ecs-task-role-arn> \
  --action-names s3:PutObject \
  --resource-arns arn:aws:s3:::finops-documents/*
```

---

## Escalation Path

| Severity | Response Time | Action |
|---|---|---|
| All users blocked (API 502/500) | 15 min | Page on-call, consider rollback |
| Workflows failing for all cases | 30 min | Check worker logs, restart ECS service |
| Single workflow stuck | 2 hours | Manually fail the run, retry |
| Slow performance (>3s) | Next business day | Investigate DB queries, scale ECS |
