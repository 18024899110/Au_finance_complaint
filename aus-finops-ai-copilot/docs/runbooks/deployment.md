# Deployment Runbook

## Overview

Production runs on AWS ap-southeast-2 (Sydney). The deployment pipeline is:

```
GitHub push to main
  → GitHub Actions: test + build Docker images
  → Push images to ECR
  → ECS rolling deploy (API, then Worker)
  → Vercel auto-deploy (Frontend)
```

---

## Prerequisites

- AWS CLI configured with deploy role credentials
- `gh` CLI authenticated (for triggering workflows)
- Access to AWS Secrets Manager in ap-southeast-2

---

## Standard Deploy (via CI/CD)

The normal path — push to `main` and CI handles everything:

```bash
git push origin main
```

Monitor progress:
```bash
gh run list --limit 5           # list recent workflow runs
gh run watch                    # stream the active run
```

CI steps (defined in `.github/workflows/deploy.yml`):
1. Run pytest (API unit tests)
2. Build and push Docker images to ECR (API + Worker)
3. Run Alembic migrations via ECS task
4. Rolling deploy ECS API service
5. Rolling deploy ECS Worker service
6. Vercel triggers automatically on main push

---

## Manual Deploy (emergency)

Only use if CI is broken and a fix must go out immediately.

### 1. Build and push images

```bash
# Authenticate Docker with ECR
aws ecr get-login-password --region ap-southeast-2 \
  | docker login --username AWS \
    --password-stdin <account-id>.dkr.ecr.ap-southeast-2.amazonaws.com

# Build
docker build -t aus-finops-api ./apps/api
docker build -t aus-finops-worker ./apps/worker

# Tag and push
docker tag aus-finops-api <ecr-repo-api>:latest
docker tag aus-finops-worker <ecr-repo-worker>:latest
docker push <ecr-repo-api>:latest
docker push <ecr-repo-worker>:latest
```

### 2. Run database migrations

```bash
aws ecs run-task \
  --cluster aus-finops-prod \
  --task-definition aus-finops-migrate \
  --launch-type FARGATE \
  --network-configuration "awsvpcConfiguration={subnets=[<private-subnet>],securityGroups=[<sg-api>]}"
```

Wait for task to complete before proceeding:
```bash
aws ecs wait tasks-stopped --cluster aus-finops-prod --tasks <task-arn>
```

### 3. Deploy API service

```bash
aws ecs update-service \
  --cluster aus-finops-prod \
  --service aus-finops-api \
  --force-new-deployment
```

### 4. Deploy Worker service

```bash
aws ecs update-service \
  --cluster aus-finops-prod \
  --service aus-finops-worker \
  --force-new-deployment
```

### 5. Verify

```bash
# Watch service stabilise (wait until desired count = running count)
aws ecs wait services-stable \
  --cluster aus-finops-prod \
  --services aus-finops-api aus-finops-worker

# Hit the health endpoint
curl https://api.finops.example.com/health
```

---

## Rolling Back

### Roll back ECS services

```bash
# Find previous task definition revision
aws ecs list-task-definitions --family-prefix aus-finops-api --sort DESC

# Deploy previous revision
aws ecs update-service \
  --cluster aus-finops-prod \
  --service aus-finops-api \
  --task-definition aus-finops-api:<previous-revision>
```

### Roll back database migration

Alembic supports downgrade if the migration is reversible:

```bash
# Run inside a temporary ECS task or EC2 bastion
DATABASE_URL=<prod-dsn> alembic downgrade -1
```

**Warning**: Only downgrade if the previous migration is destructive-safe (no dropped columns used by the old code). Check the migration file first.

---

## Secrets Management

All secrets live in AWS Secrets Manager. Never hardcode or commit them.

| Secret Name | Contents |
|---|---|
| `finops/prod/database` | `DATABASE_URL` |
| `finops/prod/redis` | `REDIS_URL` |
| `finops/prod/openai` | `OPENAI_API_KEY` |
| `finops/prod/jwt` | `SECRET_KEY` |
| `finops/prod/s3` | `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY` |
| `finops/prod/langsmith` | `LANGSMITH_API_KEY` |

To rotate a secret:
```bash
aws secretsmanager rotate-secret --secret-id finops/prod/jwt
# Then force-redeploy ECS services to pick up new value
```

---

## Post-Deploy Checklist

- [ ] Health endpoint returns 200: `GET /health`
- [ ] Readiness endpoint returns 200: `GET /health/ready`
- [ ] Create a test case via API and verify it appears in the frontend
- [ ] Trigger a workflow run and verify it completes within 2 minutes
- [ ] Check CloudWatch Logs for unexpected errors in the first 5 minutes
- [ ] Verify Celery worker is consuming tasks: check `aws-finops-celery` CloudWatch metric
