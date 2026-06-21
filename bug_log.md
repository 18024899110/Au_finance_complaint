# 项目全面检查与修复 Bug Log

检查/修复时间：2026-06-19  
检查范围：`aus-finops-ai-copilot` 后端 API、Worker、前端、Docker/基础设施配置、测试入口。  
当前状态：已修复代码级问题 1-9；问题 10 属于本机全局 Python 环境隔离风险，已记录建议。

## 修复摘要

### 1. [High][已修复] API 文档上传无法可靠触发 ingestion worker

原问题：`DocumentService.upload_document()` 直接 import `worker.tasks.ingestion`，但 API 容器不包含 worker 包，导致上传成功但 ingestion 无法入队。

修复记录：
- `apps/api/app/services/document_service.py`
  - 改为通过 API 侧 Celery client 执行 `send_task("worker.tasks.ingestion.ingest_document", ...)`。
  - 入队失败时将文档 `ingestion_status` 标记为 `failed`，保存 `ingestion_error`，并返回 HTTP 503，避免前端误以为上传后处理中。
- `apps/api/tests/test_services_regressions.py`
  - 新增回归测试覆盖 API Celery client 入队路径。

### 2. [High][已修复] Workflow 入队失败被吞掉，接口仍返回已排队

原问题：`trigger_workflow()` 创建 run 并把 case 改为 `in_triage` 后，如果 Celery 入队失败，只记录 warning，不回滚状态，也不通知调用方。

修复记录：
- `apps/api/app/services/case_service.py`
  - 入队失败时将 workflow run 标记为 `failed` 并记录错误信息。
  - 恢复 case 原状态，清空 `current_run_id`。
  - 向调用方返回 HTTP 503。
- `apps/api/tests/test_services_regressions.py`
  - 新增测试覆盖入队失败时 run/case 状态处理。

### 3. [High][已修复] Cases / Documents / Retrieval 多个接口只认证不鉴权

原问题：项目已有 `require_roles()`，但多个写接口仍只使用 `get_current_user`，viewer 可创建/更新 case、触发 workflow、上传文档或检索证据。

修复记录：
- `apps/api/app/routers/cases.py`
  - 创建 case、更新 case、触发 workflow 改为要求 `operator`。
  - 列表/详情/事件保留登录用户可读。
- `apps/api/app/routers/documents.py`
  - 上传文档、关联 evidence 改为要求 `operator`。
- `apps/api/app/routers/retrieval.py`
  - 检索接口改为要求 `operator`。
- `apps/api/tests/test_cases.py`
  - 新增 viewer 创建/更新 case 返回 403 的回归测试。

### 4. [Medium][已修复] Case 详情页显示不到原始投诉正文

原问题：`CaseResponse` 未返回 `complaint_text`，前端却从 `metadata.complaint_text` 读取，导致详情页只能显示兜底文案。

修复记录：
- `apps/api/app/schemas/cases.py`
  - `CaseResponse` 增加 `complaint_text` 字段。
- `apps/api/app/services/case_service.py`
  - `_to_response()` 返回数据库中的 `case.complaint_text`。
- `apps/web/src/lib/api.ts`
  - 前端 `Case` 类型补充 `complaint_text`。
- `apps/web/src/app/cases/[id]/page.tsx`
  - 详情页直接展示 `c.complaint_text`。
- `apps/api/tests/test_cases.py`
  - 创建 case 测试增加 `complaint_text` 断言。

### 5. [Medium][已修复] Review action 不会推进 workflow

原问题：`ReviewService.submit_action()` 只更新 review task 和 audit，不会继续 LangGraph/workflow，前端显示 action recorded 但业务流程不继续。

修复记录：
- `apps/api/app/services/review_service.py`
  - 审核动作提交成功后调用 `WorkflowService.continue_run(...)`。
- `apps/api/tests/test_services_regressions.py`
  - 新增审核动作触发 workflow continuation 的回归测试。

### 6. [Medium][已修复] `infrastructure/docker/docker-compose.yml` build context 与 Dockerfile 不匹配

原问题：infrastructure compose 使用 `../../apps/api`、`../../apps/worker` 作为 context，但 Dockerfile 使用 monorepo 根目录相对路径 `apps/...` 和 `packages/...`。

修复记录：
- `infrastructure/docker/docker-compose.yml`
  - API/worker build context 改为 monorepo 根目录 `../..`。
  - dockerfile 分别指定为 `apps/api/Dockerfile`、`apps/worker/Dockerfile`。
  - API 开发 volume 挂载到容器内 `/app/apps/api`。
  - Worker 的 `DATABASE_URL` 改为 sync driver 格式 `postgresql://...`，匹配 Celery worker 的同步数据库访问。

### 7. [Medium][已修复] 后端认证测试会连接真实数据库

原问题：`test_dev_token_authentication` 访问 `/api/v1/cases` 时没有 override `get_case_service`，导致单元测试依赖本地 PostgreSQL。

修复记录：
- `apps/api/tests/test_health.py`
  - 为该测试覆盖 `get_case_service`，使用内存 fake service。
  - 增加依赖覆盖清理，避免测试间污染。

### 8. [Medium][已修复] 前端依赖存在 critical/moderate 安全漏洞

原问题：`next@15.1.3` 和 `postcss <8.5.10` 被 `npm audit --audit-level=moderate` 报告安全漏洞。

修复记录：
- `apps/web/package.json`
  - `next` 升级到 `^15.5.19`。
  - `eslint-config-next` 升级到 `^15.5.19`。
  - `postcss` 升级到 `^8.5.15`。
  - 增加 `overrides.postcss = ^8.5.15`，确保 Next 内嵌依赖也解析到 patched 版本。
- `apps/web/package-lock.json`
  - 通过 `npm install` 重新生成/更新锁文件。

验证结果：
- `npm ls postcss` 显示 Next、Tailwind、Autoprefixer 均使用 `postcss@8.5.15`。
- `npm audit --audit-level=moderate`：`found 0 vulnerabilities`。

### 9. [Low][已修复] Windows 默认 GBK 下读取 API requirements 失败

原问题：`apps/api/requirements.txt` 首行注释包含非 ASCII em dash，Windows 默认 GBK 下 `pip install -r requirements.txt` 可能触发 `UnicodeDecodeError`。

修复记录：
- `apps/api/requirements.txt`
  - 将首行注释中的 em dash 替换为 ASCII hyphen，降低 Windows 默认编码读取失败风险。

### 10. [Low][已记录] 本机全局 Python 环境存在 LangGraph/LangChain 依赖冲突风险

原问题：在非隔离全局 Python 环境中，已有包可能与项目 requirements 中的 LangChain/LangGraph 版本互相污染。

处理记录：
- 该问题属于本机环境隔离问题，不直接修改项目运行代码。
- 建议后续使用项目专用 venv，并补充 lock 文件或更严格的依赖 pin 策略。

## 额外构建修复

### [Low][已修复] Next.js standalone build workspace root 误判

现象：`npm run build` 通过，但 Next.js 检测到上级目录 `C:\Users\Admin\package-lock.json`，误选 workspace root，并输出 warning。

修复记录：
- `apps/web/next.config.ts`
  - 增加 `outputFileTracingRoot: path.resolve(__dirname)`，固定 standalone tracing 根目录为 web 应用目录。

验证结果：
- 重新执行 `npm run build` 后 warning 消失。

## 本次新增/修改的测试

- `apps/api/tests/test_cases.py`
  - 覆盖 `complaint_text` 返回。
  - 覆盖 viewer 创建/更新 case 被拒绝。
- `apps/api/tests/test_health.py`
  - 隔离 dev token 测试与真实数据库。
- `apps/api/tests/test_services_regressions.py`
  - 覆盖 workflow 入队失败、document ingestion 入队、review action 推进 workflow。

## 验证结果

已执行并通过：

- `apps/api`: `PYTHONUTF8=1 python -m pytest -q`
  - 结果：`30 passed in 1.63s`
  - 备注：pytest 输出 `pytest-asyncio` 默认 fixture loop scope 的 deprecation warning，不影响当前测试通过。
- `aus-finops-ai-copilot`: `PYTHONUTF8=1 python -m compileall apps packages scripts`
  - 结果：通过，未发现 Python 语法级错误。
- `apps/web`: `npm install`
  - 结果：`found 0 vulnerabilities`
- `apps/web`: `npm ls postcss`
  - 结果：所有路径解析到 `postcss@8.5.15`。
- `apps/web`: `npm audit --audit-level=moderate`
  - 结果：`found 0 vulnerabilities`
- `apps/web`: `npm run type-check`
  - 结果：通过。
- `apps/web`: `npm run build`
  - 结果：通过，9 个 app routes 成功生成/构建。

## 本地生成物提示

以下为执行安装/测试/构建产生或更新的本地文件/目录：

- `apps/web/node_modules/`
- `apps/web/.next/`
- `apps/web/package-lock.json`
- `apps/web/tsconfig.tsbuildinfo`
- Python `__pycache__/` 与 pytest cache

这些是验证过程中的常见生成物；项目目录当前不是 git 仓库，无法用 `git status` 自动区分源码改动与生成物。
## 2026-06-19 本地运行与上线前复查记录

### 11. [Medium][已修复] 前端端口自动切换到 3001 后被 API CORS 拒绝

现象：本机 3000 端口已被其他项目占用，Next.js 自动运行在 `http://localhost:3001`；前端 Dashboard 显示 `Failed to load cases — API unreachable`，API 预检返回 `Disallowed CORS origin`。

修复记录：
- `aus-finops-ai-copilot/apps/api/app/config.py`
  - 将本地默认 `allowed_origins` 从仅允许 `http://localhost:3000` 扩展为允许 `localhost` 和 `127.0.0.1` 的 3000/3001。
  - 复验 `OPTIONS /api/v1/cases`，`Origin: http://127.0.0.1:3001` 返回 200，并包含正确 `access-control-allow-origin`。

### 12. [Medium][已修复] 侧边栏 Settings 链接指向不存在的页面

现象：侧边栏存在 `Settings` 入口，但访问 `/admin/settings` 返回 404。

修复记录：
- `aus-finops-ai-copilot/apps/web/src/app/admin/settings/page.tsx`
  - 新增设置/上线检查页面，展示前端 API 地址、认证模式、必需环境变量、运行时检查项和生产配置说明。
  - 使用 Next standalone 生产模式复验，`/admin/settings` 返回 200，页面包含 `Required Configuration` 和 `OPENAI_API_KEY`。

### 13. [Medium][已修复] 检索接口缺少 OpenAI key 时返回 500 且异常日志递归

现象：未配置 `OPENAI_API_KEY` 时调用知识库检索会返回 500；全局异常日志调用传入了错误的 `exc_info` 对象，可能触发 Rich/structlog 异常格式化递归。

修复记录：
- `aus-finops-ai-copilot/apps/api/app/services/retrieval_service.py`
  - 在生成 embedding 前显式检查 `OPENAI_API_KEY`，缺失时返回 HTTP 503，并说明检索不可用。
- `aus-finops-ai-copilot/apps/api/app/main.py`
  - 将全局异常日志改为 `exc_info=True`，并单独记录 `error=str(exc)`。
- `aus-finops-ai-copilot/apps/api/tests/test_services_regressions.py`
  - 新增缺少 OpenAI key 时检索返回 503 的回归测试。

### 14. [Blocking][未修复-需要用户提供] AI 工作流无法完整验收

现象：Celery worker 已能接收 workflow 任务，但任务执行到 OpenAI embedding/LLM 调用时失败，错误为缺少 `OPENAI_API_KEY`。

处理记录：
- 本地 worker 已改用 Windows 可运行的 Celery `--pool=solo` 模式验证队列链路。
- API 能创建 case、触发 workflow、worker 能消费任务并将 run 标记为 failed。
- 由于缺少真实 `OPENAI_API_KEY`，无法完整验证分类、检索、草稿生成、citation verification 等 AI 功能。

用户需要提供：
- 有效的 `OPENAI_API_KEY`，并确认是否还需要 `ANTHROPIC_API_KEY` / `LANGSMITH_API_KEY`。

### 15. [Blocking][未修复-需要用户提供/安装] AWS 不能直接上线

现象：当前机器未安装 `aws` CLI 和 `terraform`，也无法验证 AWS 身份；项目 Terraform 还依赖预先存在的远端 state bucket 与 DynamoDB lock table。

检查记录：
- `aws --version`：命令不存在。
- `terraform version`：命令不存在。
- `aws sts get-caller-identity`：无法执行，因为 AWS CLI 未安装。
- Terraform 已包含 API/worker ECS Fargate、RDS PostgreSQL、ElastiCache Redis、S3、ALB 等资源骨架。

用户需要提供/完成：
- 安装并配置 AWS CLI。
- 安装 Terraform >= 1.7。
- 提供可部署到 `ap-southeast-2` 的 AWS 凭证/账户权限。
- 准备 Terraform backend：`aus-finops-terraform-state` S3 bucket 和 `aus-finops-terraform-locks` DynamoDB table，或允许我调整 backend。
- 提供 ACM 证书 ARN、域名/DNS 方案、API/worker/web 镜像仓库和镜像 URI。
- 将 `OPENAI_API_KEY`、`SECRET_KEY` 等生产密钥放入 AWS Secrets Manager。

## 2026-06-19 本轮验证结果

已执行并通过：
- `apps/api`: `PYTHONUTF8=1 python -m pytest -q`
  - 结果：`31 passed`。
- `apps/web`: `npm run type-check`
  - 结果：通过。
- `apps/web`: `npm run build`
  - 结果：通过，包含 `/admin/settings`。
- `apps/web`: `npm audit --audit-level=moderate`
  - 结果：`found 0 vulnerabilities`。
- 本地生产模式：
  - 使用 Next standalone `node .next/standalone/server.js` 启动 Web。
  - `http://127.0.0.1:3001/` 能加载 Dashboard 数据，显示 11 个案件。
  - `http://127.0.0.1:3001/admin/settings` 正常渲染，不再 404。

当前仍未能完整验证：
- AI workflow 成功路径，因为缺少 `OPENAI_API_KEY`。
- AWS 实际部署，因为本机缺少 AWS CLI、Terraform 和 AWS 凭证。
## 2026-06-20 AWS deployment notes

## 2026-06-21 AWS deployment continuation

### 28. [Blocking][Fixed] Domain was misspelled as `cyaufinancecomplain.com`
Issue: The deployed Route53 Hosted Zone, ACM certificate, and Terraform domain variables used `cyaufinancecomplain.com`, but the purchased domain is `cyaufinancecomplaint.com`.
Fix:
- Created the correct Route53 Hosted Zone for `cyaufinancecomplaint.com`.
- Requested and validated ACM certificate `arn:aws:acm:ap-southeast-2:555431941606:certificate/c016c8b0-6017-4483-bb99-55679e6dd779`.
- Updated Terraform `domain_name` and `route53_zone_id` to the correct domain and Hosted Zone.
- Replaced Route53 root, `www`, and `api` A records with records for `cyaufinancecomplaint.com`.
- Enabled ALB HTTPS listener and HTTP-to-HTTPS redirect.
Verification:
- `https://cyaufinancecomplaint.com/` returns 200.
- `http://cyaufinancecomplaint.com/` returns 301 redirect to HTTPS.
- `https://cyaufinancecomplaint.com/health` returns API health JSON.

### 23. [High][Fixed] API/Worker ECS tasks failed because database secret had no `AWSCURRENT` version during first deploy
Issue: API and Worker deployments failed with `ResourceInitializationError` while reading `finops/production/database`; the database secret did not yet have an `AWSCURRENT` version when the initial ECS deployment started.
Fix: After RDS finished and Terraform wrote the database secret version, forced new ECS deployments for API and Worker.
Verification:
- API service reached `COMPLETED`, desired 2 / running 2.
- API target group has healthy targets.
- `http://aus-finops-production-alb-167498568.ap-southeast-2.elb.amazonaws.com/health` returns 200.

### 24. [High][Fixed] Worker crashed on Redis TLS URL missing Celery SSL option
Issue: Worker crashed with `A rediss:// URL must have parameter ssl_cert_reqs`.
Fix: Updated Terraform Redis secret value to append `?ssl_cert_reqs=CERT_REQUIRED` to `REDIS_URL`, applied Terraform, and forced Worker redeploy.
Verification:
- Worker service reached `COMPLETED`, desired 2 / running 2.
- Worker logs show Celery connected to Redis over `rediss://` and both worker nodes are ready.

### 25. [Medium][Partially fixed] API readiness Redis check is not fully compatible with Celery-style Redis TLS URL
Issue: API `/readiness` returns HTTP 200 and database is ok, but the Redis readiness sub-check reports `error: ConnectionError`.
Fix attempted: Updated `apps/api/app/routers/health.py` so the API Redis readiness client converts `ssl_cert_reqs` from the URL into Python's `ssl.CERT_REQUIRED` constant. Rebuilt and deployed API image `555431941606.dkr.ecr.ap-southeast-2.amazonaws.com/aus-finops-api:20260621102713`.
Current status:
- API service is healthy and serving traffic.
- Worker/Celery is connected to Redis and ready.
- Redis readiness sub-check still reports `ConnectionError`, so this remains a non-blocking follow-up item for health-report accuracy.

### 26. [Blocking][Open] Custom domain and HTTPS still blocked by registrar DNS
Issue: Public DNS still returns `DNS name does not exist` for `cyaufinancecomplain.com`. ACM certificate remains `PENDING_VALIDATION`.
Current working URL:
- `http://aus-finops-production-alb-167498568.ap-southeast-2.elb.amazonaws.com/`
Still not working:
- `http://cyaufinancecomplain.com/`
- HTTPS on the custom domain.
Required user/registrar action: Confirm Namecheap nameservers are saved exactly as Route53 assigned:
- `ns-2035.awsdns-62.co.uk`
- `ns-701.awsdns-23.net`
- `ns-147.awsdns-18.com`
- `ns-1232.awsdns-26.org`

### 27. [Medium][Open] Production infrastructure was downgraded to fit AWS free-plan restrictions
Issue: The current AWS account rejected paid/production RDS settings.
Temporary deployment settings:
- RDS `db.t4g.micro`
- 20GB storage
- single-AZ
- backup retention `0`
- Performance Insights/enhanced monitoring disabled
Follow-up: Before real production use, upgrade the AWS account plan and restore Multi-AZ, backups, monitoring, and a larger RDS instance.

### 16. [Blocking][Partially fixed] Terraform could not use AWS CLI `aws login` credentials directly
Issue: Terraform AWS provider did not recognize the AWS CLI `login_session` config and failed with `No valid credential sources found`.
Fix: Used `aws configure export-credentials --format env` inside the same PowerShell session before running Terraform plan/apply. This allows Terraform to consume temporary AWS credentials without writing long-lived access keys.

### 17. [Medium][Fixed] Worker Docker image failed during editable install
Issue: Worker Docker build failed around editable package installation / setuptools backend handling.
Fix: Updated `apps/worker/Dockerfile` to use `PYTHONPATH=/app:/app/apps/api:/app/apps/worker` instead of editable installs for the monorepo packages. Worker image built and pushed successfully.

### 18. [Medium][Fixed] Web Docker build needed API URL build-time handling
Issue: Next.js build needed a stable API URL configuration during Docker build and runtime.
Fix: Updated `apps/web/Dockerfile` to accept `NEXT_PUBLIC_API_URL` as a build arg/env. Production web image now builds with same-origin API routing.

### 19. [High][Fixed with temporary production downgrade] RDS settings were incompatible with current AWS account limits
Issues:
- `backup_retention_period = 7` was rejected by the AWS free-plan restriction.
- `db.t4g.medium` was rejected by the AWS free-plan restriction.
- PostgreSQL `16.3` was not available in `ap-southeast-2`.
Fixes:
- Temporarily set backup retention to `0`.
- Temporarily changed RDS to `db.t4g.micro`, 20GB, single-AZ, with Performance Insights/enhanced monitoring disabled.
- Updated PostgreSQL engine version to `16.14`.
Follow-up: Before real production launch, upgrade the AWS account plan or use paid capacity, then restore backups, Multi-AZ, monitoring, and a larger DB size.

### 20. [Medium][Fixed] AWS Security Group descriptions contained non-ASCII characters
Issue: EC2 rejected security group descriptions containing an em dash / mojibake characters because AWS requires ASCII in that field.
Fix: Replaced Security Group descriptions with plain ASCII English text.

### 21. [Medium][Open] Domain DNS is not publicly resolving yet
Issue: `cyaufinancecomplain.com` still returns DNS name does not exist from public DNS, even after Route53 records were created. ACM certificate remains pending because public DNS cannot see the Route53 validation CNAME.
Current status:
- ALB URL works: `http://aus-finops-production-alb-167498568.ap-southeast-2.elb.amazonaws.com/` returns HTTP 200.
- Domain URL does not resolve yet: `http://cyaufinancecomplain.com/`.
Required user/registrar action: Confirm Namecheap nameservers are exactly:
- `ns-2035.awsdns-62.co.uk`
- `ns-701.awsdns-23.net`
- `ns-147.awsdns-18.com`
- `ns-1232.awsdns-26.org`

### 22. [High][Open] API target is returning 503 behind ALB
Issue: `http://aus-finops-production-alb-167498568.ap-southeast-2.elb.amazonaws.com/api/v1/health` returns HTTP 503, which usually means the API target group has no healthy targets.
Current blocker: AWS CLI session expired during health checks, so ECS service events and target health details could not be queried.
Required user action: Run `aws login` again in PowerShell, then re-check ECS services and target groups.
# 2026-06-21 - Workflow finalise node crash and missing progress visibility

## Bug
- Running a workflow for a case could fail with `name 'final_status' is not defined`.
- Root cause: `packages/graph/nodes.py` assigned `fina57l_status` in the `finalise` node, then later referenced `final_status`.
- The case detail page only showed a simple workflow run status card, so operators could not see step progress, current step completion, or whether a run was likely stuck.

## Fix
- Corrected the `final_status` variable name in the workflow finalise node.
- Added a regression test to prevent the misspelled variable from returning.
- Added a frontend workflow-step hook for `/workflow/runs/{run_id}/steps`.
- Replaced the run card with a progress view showing percentage, current node, completed steps, failed step errors, and queued/running stuck warnings.
- Fixed existing malformed JSX strings in the case detail page that broke TypeScript compilation.

## Verification
- Docker API tests passed: `tests/test_services_regressions.py` and `tests/test_workflow.py` (`13 passed`).
- Web TypeScript check passed with `npm run type-check`.
- Web production build passed in Docker.
- Deployed worker image `20260621112402` and web image `20260621113906` to ECS.
- Triggered production workflow run `7ab5a913-ff66-4bfc-86cf-219df593f15a`; it completed successfully.
- Verified workflow steps endpoint returns completed steps through `finalise`.
- Verified the case detail page shows the new run as `completed`, `100%`, and `11/11` steps. The older failed run remains visible as historical failure data.

# 2026-06-21 - Production cases page auth failure

## Bug
- The deployed Cases page showed `Failed to load cases — check API connection`.
- API logs showed `GET /api/v1/cases` returning `401 Unauthorized`.
- Root cause: the frontend still sends the Phase 1 development bearer token (`dev-token`), while the backend only accepted that token in `local` or `staging`. The AWS API service runs with `ENVIRONMENT=production`, so the request was rejected even though the API, HTTPS, ALB, and database were online.

## Fix
- Added explicit API config flags `DEMO_AUTH_ENABLED` and `DEMO_AUTH_TOKEN`.
- Updated backend auth so the seeded demo admin token can be accepted in production only when `DEMO_AUTH_ENABLED=true`.
- Updated ECS Terraform config to enable demo auth for the current temporary launch.
- Added regression tests covering both production rejection without demo auth and production acceptance when demo auth is explicitly enabled.

## Remaining Risk
- This is suitable for a controlled demo/smoke test launch, not a real public production authentication system.
- Before market-ready launch, replace demo token auth with proper login, user management, JWT issuance/refresh, password reset or identity-provider integration, and tenant/user administration.

# 2026-06-21 - Production database schema missing

## Bug
- After the auth fix, `GET /api/v1/cases` returned `500 Internal Server Error`.
- API logs showed `relation "cases" does not exist`.
- Root cause: the production RDS database had not run Alembic migrations, so application tables were missing.

## Fix
- Ran an ECS Fargate one-off task using the API task definition with command `alembic upgrade head`.
- Confirmed the migration task exited with code `0`.
- Ran the idempotent demo seed task with command `python /app/scripts/seed.py`.
- Verified `GET https://cyaufinancecomplaint.com/api/v1/cases?page=1&page_size=3` returns `200` and case data.
- Verified the browser page `https://cyaufinancecomplaint.com/cases` no longer shows `Failed to load cases` and displays `10 cases`.

## Remaining Risk
- Database migrations are still a manual deployment step. Add an automated pre-deploy migration job or CI/CD pipeline step before real production use.
- Seed data is demo content. Remove or clearly separate it before accepting real customer data.
