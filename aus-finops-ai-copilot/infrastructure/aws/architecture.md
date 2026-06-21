# AWS Production Architecture — AUS FinOps AI Copilot

## Target Region: ap-southeast-2 (Sydney)

This document describes the intended production architecture for AWS deployment.
Local development uses Docker Compose equivalents (see `docker-compose.yml`).

## Architecture Diagram (Logical)

```
┌─────────────────────────────────────────────────────────────────────┐
│                         AWS ap-southeast-2                           │
│                                                                     │
│  ┌──────────────┐      ┌─────────────────────────────────────────┐  │
│  │   Vercel /   │      │              VPC                        │  │
│  │   CloudFront │      │                                         │  │
│  │   (Frontend) │      │  ┌─────────┐     ┌─────────────────┐  │  │
│  │   Next.js    │─────▶│  │   ALB   │────▶│  ECS Fargate   │  │  │
│  └──────────────┘      │  │  + WAF  │     │  (API Service) │  │  │
│                        │  └─────────┘     └───────┬─────────┘  │  │
│                        │                          │             │  │
│                        │          ┌───────────────┼──────────┐  │  │
│                        │          │               │          │  │  │
│                        │  ┌───────▼──┐  ┌─────────▼──────┐  │  │  │
│                        │  │   RDS    │  │  ElastiCache   │  │  │  │
│                        │  │PostgreSQL│  │    Redis        │  │  │  │
│                        │  │+pgvector │  │  (cache+queue) │  │  │  │
│                        │  └──────────┘  └────────────────┘  │  │  │
│                        │                                     │  │  │
│                        │  ┌──────────────────────────────┐  │  │  │
│                        │  │  ECS Fargate (Worker)        │  │  │  │
│                        │  │  Celery — ingestion+workflow  │  │  │  │
│                        │  └──────────────────────────────┘  │  │  │
│                        │                                     │  │  │
│                        │  ┌──────────┐  ┌─────────────────┐ │  │  │
│                        │  │    S3    │  │  SQS (overflow) │ │  │  │
│                        │  │Documents │  └─────────────────┘ │  │  │
│                        │  │Attachmnt │                       │  │  │
│                        │  └──────────┘                       │  │  │
│                        └─────────────────────────────────────┘  │  │
│                                                                     │
│  ┌──────────────┐  ┌──────────────┐  ┌──────────────────────────┐  │
│  │   Secrets    │  │  CloudWatch  │  │         KMS              │  │
│  │   Manager    │  │ Logs+Metrics │  │  (DB + S3 encryption)   │  │
│  └──────────────┘  └──────────────┘  └──────────────────────────┘  │
└─────────────────────────────────────────────────────────────────────┘
                              │
                    ┌─────────▼──────────┐
                    │     LangSmith       │
                    │   (external SaaS)   │
                    │  Traces/Evaluation  │
                    └────────────────────┘
```

## Component Mapping

| Local              | AWS Production              | Notes |
|--------------------|-----------------------------|-------|
| Docker postgres    | RDS PostgreSQL 16 + pgvector | Multi-AZ |
| Docker redis       | ElastiCache Redis 7         | Cluster mode |
| Docker minio       | S3                          | Versioning enabled |
| API container      | ECS Fargate (API service)   | Auto-scaling |
| Worker container   | ECS Fargate (Worker)        | Separate task def |
| Next.js dev server | Vercel / CloudFront+S3      | SSR via Vercel |
| .env file          | Secrets Manager             | No hardcoded secrets |
| Terminal logs      | CloudWatch Logs             | Structured JSON |

## Security Design

- **ALB + WAF**: Rate limiting, OWASP rule set, geographic restrictions
- **VPC**: API and DB in private subnets; only ALB in public subnet
- **Security Groups**: Least-privilege; DB only accessible from API/Worker SGs
- **KMS**: RDS storage encrypted; S3 buckets encrypted with KMS
- **Secrets Manager**: All API keys, DB credentials, JWT secrets
- **IAM Roles**: Task roles with minimum required permissions
- **S3 Bucket Policy**: No public access; presigned URLs for document delivery

## Deployment Pipeline (Recommended)

1. GitHub Actions: test → build Docker images → push to ECR
2. ECS rolling deployment (API) with health check gate
3. ECS worker deployment (separate task definition)
4. Alembic migration step in deployment pipeline (pre-deploy task)
5. Vercel auto-deploy on main branch push (frontend)
