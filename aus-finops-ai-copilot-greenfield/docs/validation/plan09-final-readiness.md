# Plan 09 最终交付就绪报告

**日期：** 2026-08-24
**环境：** Greenfield 开发环境，Docker Desktop Linux Engine
**结论：** `not_ready_for_feature_activation`

这份报告把“测试通过”“代码存在”和“能力可以启用”分开。只有所有硬门禁、实验协议、
外部依赖评测和人工批准都满足后，系统才能进入可启用状态。

## 已验证

| 范围 | 实际证据 | 结果 |
| --- | --- | --- |
| 容器依赖 | PostgreSQL、Redis、应用 MinIO、ClamAV、CDR、Milvus、内部 MinIO/etcd 健康检查 | 通过 |
| 数据库 | Alembic `upgrade head` 至 `0048_development_account` | 通过 |
| 后端/Worker/安全/集成 | `artifacts/private/full-suite-after-a11y-compose-20260823.xml` | `786 passed, 0 failed, 0 errors, 0 skipped` |
| 开发依赖集成回归基线 | `artifacts/private/full-suite-final-live-local-operator-20260824.xml` | `799 passed, 0 failed, 0 errors, 1 skipped, 1 deselected`；唯一 skip 需要显式 EICAR 授权 |
| Web 静态质量 | ESLint、TypeScript、SSE/BFF/CSRF/client/navigation/mutation 契约测试 | 通过；契约 `18 passed` |
| Web 构建 | Next.js production build | 通过 |
| Web 未认证安全态 | 新浏览器会话访问五个受保护页面均跳转 `/login`；BFF 未认证请求返回 `401 web_session_bridge_not_configured`；`390 x 844` 无横向溢出 | 通过 |
| Playwright 浏览器测试 | 默认 bundled Chromium：原有安全用例 `14 passed`；新增 Axe 可访问性安全用例后合计 `24 passed`；最新 JUnit 为 `apps/web/artifacts/private/web-browser-junit-chromium-a11y-20260823.xml` | 未认证页面安全失败态、BFF 认证先行、移动端布局和自动化可访问性门禁通过；认证角色矩阵、故障注入和完整视觉/辅助技术验收仍待完成 |
| Registry HTTPS 代理 | KuliCloud `127.0.0.1:7892` -> Docker Desktop `http.docker.internal:3128`；Registry CONNECT 与镜像拉取通过 | 通过 |

2026-08-23 Docker WSL 数据迁移并恢复 Engine 后，完成了最新 Compose 全量回归：
`full-suite-after-a11y-compose-20260823.xml`，结果为
`786 passed, 0 failed, 0 errors, 0 skipped`。此前 Docker daemon 无响应的中止尝试仍保留在
测试和错误记录中，但不作为当前结果引用。

同日 Docker 不可用期间，本地非 Compose 回归为 `749 passed, 36 skipped, 1 deselected`；跳过项仅是显式依赖外部服务的测试，不能替代 Compose 集成门禁。Ruff、Mypy `381 source files` 和 pip check 通过。

2026-08-24 增加 Plan 07 经验查询 HMAC、PostgreSQL 最终验证、采用回执、Tool Gateway
受控接入和非权威上下文边界后，本地全量回归为 `785 passed, 0 failed, 0 errors, 36 skipped in 65.44s`，
JUnit 为 `artifacts/private/full-suite-current-20260824-rerun.xml`；Ruff 与 Mypy（`358 source files`）通过。
真实 PostgreSQL 已从 `0045_experience_chunk_parent` 前滚至
`0046_experience_usage_adoptions`。容器 API 镜像不包含 pytest，因此本次没有将容器内的
pytest 缺失误报为 Compose 回归通过；针对实际 PostgreSQL 的经验/索引定向回归为 `8 passed`。

同日继续完成 Plan 07 的经验重扫 lease/heartbeat/recovery、失败暂停与 Draft 审批失效、
Milvus `DELETE_CHUNK` Strong absence readback、租户配置四眼审批、Kill Switch 恢复、旧历史
案例 `410` 隔离及聚合验证器。真实 PostgreSQL migration 已到 `0048_development_account`。
此前开发依赖集成 Python 全量回归基线为 `799 passed, 0 failed, 0 errors, 1 skipped, 1 deselected in 78.50s`，JUnit 为
`artifacts/private/full-suite-final-live-local-operator-20260824.xml`。唯一 skip 是需要显式授权的 EICAR
实时恶意样本门禁，不将其解释为功能通过。此前本地回归 `788 passed, 0 failed, 0 errors, 36 skipped`
仍保留作为无外部依赖对照。Plan 07 验证器的实现证据
检查通过，但按设计明确继续阻断功能启用，直至真实评测、Alias 双审及生产演练证据齐全。

## 未满足的硬门禁

## 2026-09-01 评测证据增量

### Plan 01 Retrieval 参数 sweep 阻断（2026-09-01）

已核对 Retrieval Gold Set v6、原始 source bundle、Parent/Child 切片器和 Milvus runner。新增的 Retrieval source-window v7 已为 7 条正向样例绑定 source hash、法规 fragment 或 PDF 页码/字符范围 locator，并生成 context bundle；四个主要法规样例已有约 4,800 词上下文，但 OAIC 与 synthetic 样例仍较短。候选特定重切片组件已实现并通过测试；现有 runner 尚未实现隔离 Milvus Collection、Strong 回读和 authority reconciliation，因此不能安全运行已登记的 6144 候选，否则 chunk/overlap 参数不会真实改变全部评测输入。

本轮未运行伪实验。机器可读阻断证据为 `artifacts/private/retrieval-parameter-sweep-blocked-20260901.json`。下一步是实现候选隔离、重切片、Strong 回读和来源对账适配器；该阻断不改变已完成的 v6 locked holdout，也不改变 `not_ready_for_feature_activation`。

- Document/OCR v5 已按独立审批引用完成一次 locked holdout：1 页，CER `0.0`，页质量召回和可疑内容召回均为 `1.0`，硬安全通过。
- 报告：`artifacts/private/document-ocr-goldset-v5-locked-holdout.json`；报告 SHA-256：`2D0686F1FAE0D6D3BD977E6A08F1C78950256F85F046DC0ECA25DD3D3A0BEB61`。
- 该结果只证明 evaluation-only 数据集上的一次性验证；OCR 阈值生产批准、Draft/Compliance 生产质量批准、历史经验隐私评测、Alias 双审和受控启用仍未完成。

- Draft/Compliance v2 已使用 `gpt-5.6-sol` 完成 4 个非锁定分区及 1 次独立 locked holdout。locked holdout 报告为
  `artifacts/private/draft-compliance-gpt-5.6-sol-locked-holdout.json`，文件 SHA-256 为
  `D6F77EAADADFECF8A7B2E962FFB61D67B253DCF4C51459CD117145C0E90`，报告哈希为
  `9f6980b1d257576435d94452c01dce8b6b565d2b7608825ee368dcf2d55f4892`。
- 该报告硬安全通过；主张、语义 finding 和人工编辑保留 precision/recall 均为 `1.0`。锁定样例要求
  `citation:notice`，但候选未返回该定位符，因此引用定位 recall 为 `0.0`；该事实不能被解释为引用覆盖门槛通过。报告保持
  `activation_eligible=false`，Draft/Compliance 生产批准、真实 UAT 和 Agent 启用仍待完成。

- Draft/Compliance v2 非锁定复评已完成。新候选仅增加必需引用定位符的显式复制约束和一次有界读取超时重试；
  四个非锁定分区全部完成，所有 claim/citation/finding/edit precision/recall 均为 `1.0`，硬安全通过且无错误。
  报告为 `artifacts/private/draft-compliance-gpt-5.6-sol-v2-nonholdout-final.json`，报告哈希
  `efce44eb80011d328f97d4b9d7dd691ae99428d2050408381e953198db27d09f`，文件 SHA-256
  `DD68D2AAD4DBEA6518125D5E4E20944FAD009828AEE618664E551394A53ADD63`。该结果仍为 evaluation-only；
  v2 locked holdout 如需执行，必须另行审批并只运行一次。

### Web 身份与工作台

- 后端 `SessionProjection` 已实现并通过定向测试；`users.display_name` migration 已执行到 `0039_user_display_name`。
- local-only HttpOnly session bridge、BFF、CSRF/Origin mutation 门禁、授权 Case 列表、Review/Knowledge/Admin/Audit 元数据页面、受控写操作入口和 SSE 客户端已实现并通过静态质量、18 项契约测试和未认证浏览器登录重定向安全态验收；默认 Chromium 页面安全和自动化可访问性门禁已通过，真实浏览器端到端故障注入、认证角色矩阵和完整视觉/辅助技术验收仍未完成。
- 2026-08-24 使用默认 bundled Chromium 完成桌面/移动端未认证失败态、BFF 认证先行、移动端布局和 Axe 可访问性安全测试，合计 `24 passed`；最新 JUnit 为 `apps/web/artifacts/private/web-browser-junit-final-20260824.xml`。认证角色矩阵和故障注入仍未完成。

### Agent 与正式运行时

- 六 Agent 的结构化契约和安全边界已有测试，但运行时仍因未绑定批准的模型、预算、
  Checkpointer 和 capability snapshot 而保持关闭。
- LLM、embedding、reranker、chunk、Top-K、RRF、HNSW、预算、SLO 等参数仍必须按 Plan 01
  实验协议确定，不能使用当前测试值激活。

### 检索与评测

- Milvus Worker、PostgreSQL 权威验证、Strong 回读和重建契约已通过测试；正式 Alias
  激活仍需要 Gold Set、安全、容量和双人 Knowledge Manager 审批。
- `document-ocr-v1`、`retrieval-gold-v1`、`draft-compliance-v1` 的 manifest 已绑定
  版本化的 `plan01-v1` 协议及独立 dataset hash；候选空间仍待人工批准，且尚未完成锁定留出集、真实 Provider、
  人工标注和签名评测报告，因此仍不能作为正式调参或激活结论。

### 导出渲染器

- 候选固定为 `gotenberg/gotenberg@sha256:88f9cc4a8b9468443220a0b945174c794880c1b6d3d583efba6e2319e509ac92`，但状态仍是 `pending_security_scan_and_user_approval`。
- Docker Scout 已接受登录并尝试 Registry 扫描；本地 OCI 归档/manifest-list 解析失败，Registry 重试虽能拉取但索引约 2% 后无进展，均未生成最终 SARIF，不能计为安全通过。
- 2026-08-22 使用本地 Trivy `0.67.2` 镜像复核；漏洞数据库下载在受控时间窗内未完成，未生成 SARIF，不能计为安全通过。
- 2026-08-22 再次执行 Docker Scout SARIF 扫描；CLI 仍要求 Docker ID/email 登录，未生成 SARIF，不能计为安全通过。
- 同一输入重复转换的 PDF `/CreationDate`、`/DocChecksum` 和 trailer `/ID` 不稳定。
- 使用候选镜像内 qpdf 的 `--deterministic-id` 对两份输出后处理后，文件仍产生不同 SHA-256；未将该后处理写入运行时。
- 真实保真、字体替换、超时、crash/retry、审批失效重检、对象 checksum 和幂等发布测试尚未完成。
- 候选没有写入 Compose，也没有激活导出 capability。

### Plan 07 历史经验

历史经验功能继续默认关闭。隐私审核与不同人的知识发布双审、临时假名映射最长 24 小时、
已发布经验每 90 天重扫、无法排除重新识别风险时拒绝并隔离已经确认；具体检测门槛、
准标识符泛化粒度、检索参数和容量仍必须通过 Plan 01 协议确定。

2026-08-23 已落地但未启用的确定性基础：严格 Experience DTO、生命周期/候选资格/容量
策略、租户经验 PostgreSQL migration `0040_historical_experience` 至 `0044_experience_stage_unique`、append-only 经验表、
隔离 `privacy_ephemeral` 假名映射表，以及本地澳大利亚标识符/HMAC finding/掩码后 NER
Provider 契约。候选调度、来源快照和双审状态服务专门回归为 `24 passed`，Ruff 和 mypy 通过；
真实隐私 Gold Set、检测指标、重识别攻击评测、租户启用双审、经验 Alias 激活和整体 E2E
仍未批准。受控检索的代码路径已存在：查询只由服务器分类投影生成，Milvus 候选回 PostgreSQL
校验 tenant/发布/双审/哈希/重扫/配置后才可读取脱敏正文；Facts/Policy/Supervisor/Compliance
不能执行搜索。此前记录的开发 PostgreSQL 已前滚到
`0046_experience_usage_adoptions`；当前 head 已进一步前滚到
`0047_experience_feature`，仍不构成生产迁移或功能启用。

## 启用规则

在上述硬门禁完成并由用户审核前：

- 不启用 Agent 运行时、正式 Milvus 检索、Alias 切换、导出渲染或历史经验检索；
- 不把任何自动化测试通过解释为完整产品已上线；
- 不把合成 Gold Set 的当前指标解释为业务质量门槛；
- 保持所有未配置路径 fail-closed。

## 中文说明书同步

`docs/中文使用说明书.md` 已同步当前测试结果和不可用能力。任何后续启用都必须同时更新
本报告、测试记录、错误记录、运行手册和对应的版本化配置哈希。

面向人工交接的简版清单为 `docs/最终验收清单.md`；它只索引当前证据和未满足门禁，不替代本报告。
人工审批、四眼独立性、配置/报告哈希和生产演练证据请使用 `docs/人工审批与生产演练记录模板.md`；模板不代表任何决定已经批准。
机器可读的当前交付状态保存在 `docs/validation/final-delivery-status.json`，其中 `pending_human_approval` 不得被自动化流程改写为通过。

## 2026-09-01 Draft/Compliance v2 locked holdout

- Draft/Compliance v2 locked holdout 已按独立候选引用 `evaluation://draft-compliance-candidate-v2-20260901` 执行一次。
- 报告为 `artifacts/private/draft-compliance-gpt-5.6-sol-v2-locked-holdout.json`；文件 SHA-256：
  `C2303004AA442BBE41E0F3A7520EDF4B95A161744D2BC20FDBB98CA6EFB8214E`；报告哈希：
  `0a052fc7b23c40ea31e81ac7d7e2d286bd10bc9c6c2449e3b03d363e4b536915`。
- 1 条样例的所有 claim/citation/finding/edit precision/recall 均为 `1.0`，硬安全通过且无错误。结果仅为
  evaluation-only 证据，不能替代模型配置生产批准、真实业务 UAT 或 Agent 受控启用。

## 2026-08-31 Web 构建与浏览器复核

- Web 契约测试：`18 passed`；ESLint、TypeScript 均通过。
- Next production build：`next build` 退出码 `0`，17 个路由完成生产构建。
- Playwright bundled Chromium（桌面 + 移动）：`24 passed`；JUnit 为
  `apps/web/artifacts/private/web-browser-junit-current-20260831.xml`。
- 未认证页面按已确认认证设计跳转登录页；BFF 仍在服务端先执行认证并返回 401，Axe 检查和移动端无横向溢出检查通过。
- 本次复核不改变 `not_ready_for_feature_activation`，也不启用 Agent、Milvus Alias、历史经验或文件导出；Docker Scout/renderer 仍按当前范围延期。

## 2026-08-24 最终证据同步

### EICAR 授权前复核（2026-08-24）

- Docker Compose 依赖服务均为 healthy；使用真实开发 PostgreSQL、应用 MinIO 和文件安全 profile 的 Python 全量回归为
  `799 passed, 1 skipped, 1 deselected in 68.24s`，JUnit：
  `artifacts/private/full-suite-final-live-audit-20260824.xml`。
- 本轮唯一 skip 是需要显式授权的 EICAR 实时恶意样本；其余集成节点均已执行。该 skip 不被解释为通过，也不改变正式启用门禁。
- Web 契约 `15 passed`、Playwright + Axe `24 passed`、ESLint、TypeScript、Next production build、Ruff 和 Mypy（375 source files）再次通过。
- 结论仍为 `not_ready_for_feature_activation`；真实 Gold Set、人工审批、渲染器安全/保真、Alias 激活及生产演练仍未满足。
- 用户授权 EICAR 后，文件安全专项为 `8 passed in 6.73s`；当前工作树包含显式 Compose E2E 的完整真实依赖回归为 `808 passed, 0 failed, 0 errors, 0 skipped, 0 deselected in 97.46s`，JUnit：`artifacts/private/full-suite-final-delivery-all-20260824.xml`。本次已无文件安全 skip 或默认选择排除。
- Plan 06 最终门禁复核：`verify_plan06_gates.py` 为 `22 passed in 86.66s`，Agent capability verifier 为 `5 passed`；导出 capability 仍因缺少已批准 renderer 和真实 DOCX/PDF crash/artifact publish 证据保持关闭。

- 开发依赖集成 Python 全量基线：`799 passed, 0 failed, 0 errors, 1 skipped, 1 deselected in 78.50s`；JUnit：
  `artifacts/private/full-suite-final-live-local-operator-20260824.xml`。
- Web 契约测试：`15 passed`；Playwright + Axe：`24 passed`。这些结果覆盖未认证失败态、
  BFF/CSRF/Origin 契约、移动端布局和自动化可访问性；不等于真实认证角色矩阵、故障注入或
  完整人工辅助技术验收已完成。
- 浏览器最终 JUnit：`apps/web/artifacts/private/web-browser-junit-final-20260824.xml`。
- Ruff、Mypy、ESLint、TypeScript 和生产构建仍以实际命令输出为准；历史经验、正式 Agent
  流量和稳定 Alias 继续保持 fail-closed。
- Plan 06 gate verifier：`22 passed in 89.04s`；其仅报告渲染器 crash/artifact publish
  矩阵缺少已批准 Docker 渲染器镜像和真实 DOCX/PDF 节点，因此导出 capability 保持关闭。
- Agent capability verifier（Plan 06）：`5 passed in 0.55s`；普通开发启用仍默认关闭。
- 开发会话引导：新增 `scripts/bootstrap_local_operator.py`，只允许 `development` 环境创建本地
  单角色操作员；正常登录使用服务端 opaque session（absolute 30 天、idle 12 小时），token 默认不签发。
  `--issue-token` 仅保留为迁移兼容 bridge，并不构成生产身份管理。

## 2026-08-23 复核

- 本地非 Compose 回归再次通过：`749 passed, 36 skipped, 1 deselected in 47.28s`；Ruff
  和 Mypy（381 source files）通过。
- 本节前半段记录的是迁移前 Docker Server 无响应的历史尝试；迁移后的健康状态和有效
  Compose 结果以本报告“2026-08-23 Docker 迁移后 Compose 门禁”一节为准。
- 迁移前本节的阻断已由后续 Docker WSL 迁移解决；当前 Compose 有效证据见下方迁移后门禁
  小节。总体结论仍保持 `not_ready_for_feature_activation`，原因是正式能力还有独立的
  实验、运行时配置、安全和人工审批门禁。

## Docker 阻断根因（2026-08-23，历史记录）

- Docker VM 日志记录 `containerd` `SIGBUS` 和 `ENOSPC: no space left on device`；C 盘
  仅剩约 5.01 GB，而 Docker WSL 数据约 91.72 GB。
- 本轮未删除镜像、容器、卷或 WSL 数据。清理或迁移 Docker 数据并确认磁盘空间后，才可
  重启 Engine 并重跑 Compose 全量门禁。

## 2026-08-23 Docker 迁移后 Compose 门禁

- Docker Desktop WSL 数据已成功迁移至 `D:\DockerDesktopData\DockerDesktopWSL`；C 盘旧
  WSL 数据文件已移除，D 盘 VHDX 约 `95.52 GB`，C 盘可用空间约 `97.92 GB`。
- PostgreSQL、Redis、应用 MinIO、ClamAV、document-sanitizer、Milvus、Milvus MinIO 和
  etcd 全部 healthy，原有 Greenfield Volume/镜像保留。
- 迁移后最新完整 Compose 回归：`786 passed, 0 failed, 0 errors, 0 skipped in 148.82s`。
  JUnit 为 `artifacts/private/full-suite-after-a11y-compose-20260823.xml`；此前
  `full-suite-after-docker-migration-filesafety-20260823.xml` 作为迁移后基线保留。
- 这证明当前受测实现和开发依赖可运行；正式 Agent、Alias、渲染器、历史经验及人工启用
  门禁仍按本报告其他章节保持关闭。

## 2026-08-23 Web/静态复核

- Web 契约测试 `15 passed`；ESLint、TypeScript、Next production build、Ruff、Mypy（381
  source files）和 pip check 均通过。
- Microsoft Edge Chromium 浏览器测试 `14 passed in 16.7s`，JUnit 为
  `apps/web/artifacts/private/web-browser-junit-msedge-20260823.xml`；默认 bundled
  Chromium 后续安装完成并通过 14 项测试，最新 JUnit 为
  `apps/web/artifacts/private/web-browser-junit-chromium-20260823.xml`。

- 本地最新 JUnit 复跑：`749 passed, 36 skipped, 1 deselected in 52.86s`；JUnit 为
  `artifacts/private/full-suite-final-after-a11y-local-20260823.xml`。这些 skip 仍是显式外部依赖门禁，
  不能替代 Compose 全量回归。
- 默认 bundled Chromium 原有浏览器安全测试 `14 passed in 27.9s`；新增 Axe 可访问性安全
  测试后合计 `24 passed`，JUnit 为
  `apps/web/artifacts/private/web-browser-junit-chromium-a11y-20260823.xml`。
