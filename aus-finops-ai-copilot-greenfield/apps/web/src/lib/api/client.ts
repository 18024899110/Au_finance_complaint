import type {
  ApiProblem,
  AuditEventListResponse,
  AttachmentReprocessResponse,
  AttachmentUploadResponse,
  CaseListResponse,
  ExportJobResponse,
  OfficialSourceMetadata,
  AttachmentListResponse,
  ConversationResponse,
  DraftListResponse,
  EffectiveComplianceResult,
  EvidenceListResponse,
  PolicyVersionRef,
  ReviewTaskListResponse,
  ResolvedReviewTaskResponse,
  TenantPolicyUploadResponse,
  TenantPolicyMetadataList,
} from "@/types/api";
import type { SessionView } from "@/types/session";
import type { CaseWorkspaceData } from "@/types/workspace";

export class ApiClientError extends Error implements ApiProblem {
  readonly status: number;
  readonly code: string;

  constructor(status: number, code: string) {
    super(code);
    this.name = "ApiClientError";
    this.status = status;
    this.code = code;
  }
}

export interface ApiClientOptions {
  readonly baseUrl?: string;
  readonly fetcher?: typeof fetch;
}

export interface ApiMutationOptions {
  readonly method?: "POST" | "PUT";
  readonly body?: BodyInit;
  readonly headers?: HeadersInit;
}

// 1. 输入：调用方传入的 apiTransportPath 函数参数。
// 2. 逻辑：执行 apiTransportPath 所属的页面、组件或客户端交互逻辑。
// 3. 输出：返回函数声明约定的结果；异常场景按调用约定显式失败。
// 4. 为什么：集中说明前端交互边界，避免请求、会话或页面状态被无意绕过。
export function apiTransportPath(path: string, baseUrl?: string): string {
  return baseUrl === undefined ? `/api/backend${path}` : path;
}

/**
 * The client deliberately sends no bearer token or tenant/case headers. In local development,
 * same-origin requests go through the allowlisted BFF, while the backend remains authoritative.
 */
export class CaseApiClient {
  private readonly fetcher: typeof fetch;
  private csrfToken: string | null = null;

  constructor(private readonly options: ApiClientOptions) {
    // Browser fetch requires its global receiver; keep injected test transports untouched.
    this.fetcher = options.fetcher ?? ((input, init) => fetch(input, init));
  }

  async loadWorkspace(caseId: string): Promise<CaseWorkspaceData> {
    const [conversation, attachments, evidence, drafts] = await Promise.all([
      this.getOptional<ConversationResponse>(`/api/v1/cases/${caseId}/conversation`),
      this.get<AttachmentListResponse>(`/api/v1/cases/${caseId}/attachments`),
      this.get<EvidenceListResponse>(`/api/v1/cases/${caseId}/evidence`),
      this.get<DraftListResponse>(`/api/v1/cases/${caseId}/drafts`),
    ]);
    const draft = drafts.drafts.at(-1) ?? null;
    const compliance = draft
      ? await this.getOptional<EffectiveComplianceResult>(
          `/api/v1/drafts/${draft.version.draft_version_id}/compliance`,
        )
      : null;

    return {
      caseId,
      conversation,
      attachments: attachments.attachments,
      evidence: evidence.evidence,
      draft,
      compliance,
    };
  }

  async loadSession(): Promise<SessionView> {
    return this.get<SessionView>("/api/v1/session");
  }

  async listCases(): Promise<CaseListResponse> {
    return this.get<CaseListResponse>("/api/v1/cases");
  }

  async createCase(): Promise<CaseListResponse["cases"][number]> {
    return this.requestMutation<CaseListResponse["cases"][number]>("/api/v1/cases");
  }

  async listReviewTasks(): Promise<ReviewTaskListResponse> {
    return this.get<ReviewTaskListResponse>("/api/v1/review-tasks");
  }

  async listPolicies(): Promise<TenantPolicyMetadataList> {
    return this.get<TenantPolicyMetadataList>("/api/v1/policies");
  }

  async listOfficialSources(): Promise<readonly OfficialSourceMetadata[]> {
    return this.get<readonly OfficialSourceMetadata[]>("/admin/official-sources");
  }

  async listAuditEvents(): Promise<AuditEventListResponse> {
    return this.get<AuditEventListResponse>("/api/v1/audit/events");
  }

  async uploadAttachment(caseId: string, file: File): Promise<AttachmentUploadResponse> {
    return this.requestMutation<AttachmentUploadResponse>(`/api/v1/cases/${caseId}/attachments`, {
      body: file,
      headers: {
        "Content-Type": file.type || "application/octet-stream",
        "X-Content-Length": String(file.size),
        "Idempotency-Key": crypto.randomUUID(),
      },
    });
  }

  async reprocessAttachment(caseId: string, attachmentId: string): Promise<AttachmentReprocessResponse> {
    return this.requestMutation<AttachmentReprocessResponse>(
      `/api/v1/cases/${caseId}/attachments/${attachmentId}/reprocess`,
    );
  }

  async startConversation(caseId: string, message: string): Promise<ConversationResponse> {
    return this.requestJsonMutation<ConversationResponse>(
      `/api/v1/cases/${caseId}/conversation/start`,
      { message },
      { "Idempotency-Key": crypto.randomUUID() },
    );
  }

  async createTurn(conversationId: string, message: string, turnType: string): Promise<ConversationResponse> {
    return this.requestJsonMutation<ConversationResponse>(
      `/api/v1/conversations/${conversationId}/turns`,
      { message, turn_type: turnType },
      { "Idempotency-Key": crypto.randomUUID() },
    );
  }

  async claimReviewTask(taskId: string, expectedTaskVersion: number): Promise<unknown> {
    return this.requestJsonMutation(`/api/v1/review-tasks/${taskId}/claim`, {
      expected_task_version: expectedTaskVersion,
    });
  }

  async resolveReviewTask(
    taskId: string,
    expectedTaskVersion: number,
    resolution: string,
    reason: string,
  ): Promise<ResolvedReviewTaskResponse> {
    return this.requestJsonMutation<ResolvedReviewTaskResponse>(
      `/api/v1/review-tasks/${taskId}/resolve`,
      {
        resolution,
        reason,
        expected_task_version: expectedTaskVersion,
        client_request_id: crypto.randomUUID(),
      },
    );
  }

  async uploadPolicy(
    file: File,
    metadata: {
      readonly title: string;
      readonly productArea: string;
      readonly jurisdiction: string;
      readonly effectiveFrom: string;
      readonly effectiveTo?: string;
    },
  ): Promise<TenantPolicyUploadResponse> {
    return this.requestMutation<TenantPolicyUploadResponse>("/api/v1/policies", {
      body: file,
      headers: {
        "Content-Type": file.type || "application/octet-stream",
        "X-Content-Length": String(file.size),
        "Idempotency-Key": crypto.randomUUID(),
        "X-Policy-Title": metadata.title,
        "X-Policy-Product-Area": metadata.productArea,
        "X-Policy-Jurisdiction": metadata.jurisdiction,
        "X-Policy-Effective-From": metadata.effectiveFrom,
        ...(metadata.effectiveTo === undefined ? {} : { "X-Policy-Effective-To": metadata.effectiveTo }),
        "X-Original-Filename": file.name,
      },
    });
  }

  async reviewPolicy(
    policyId: string,
    sourceVersionId: string,
    decision: "approve" | "reject",
    reason: string,
    expectedVersion: number,
  ): Promise<PolicyVersionRef> {
    const response = await this.requestJsonMutation<TenantPolicyUploadResponse>(
      `/api/v1/policies/${policyId}/versions/${sourceVersionId}/review`,
      { decision, reason, expected_version: expectedVersion },
    );
    return response.policy;
  }

  async requestExport(draftVersionId: string, format: "docx" | "pdf"): Promise<ExportJobResponse> {
    return this.requestJsonMutation<ExportJobResponse>(`/api/v1/drafts/${draftVersionId}/exports`, {
      format,
      client_request_id: crypto.randomUUID(),
    });
  }

  async proposeOfficialSource(input: {
    readonly authority: string;
    readonly jurisdiction: string;
    readonly httpsOrigin: string;
    readonly pathPrefixes: readonly string[];
    readonly entrypointUrl: string;
    readonly expectedContentTypes: readonly string[];
    readonly syncScheduleRef: string;
  }): Promise<OfficialSourceMetadata> {
    return this.requestJsonMutation<OfficialSourceMetadata>("/admin/official-sources", {
      client_request_id: crypto.randomUUID(),
      authority: input.authority,
      jurisdiction: input.jurisdiction,
      https_origin: input.httpsOrigin,
      path_prefixes: input.pathPrefixes,
      entrypoint_url: input.entrypointUrl,
      expected_content_types: input.expectedContentTypes,
      sync_schedule_ref: input.syncScheduleRef,
    });
  }

  async decideOfficialSource(
    sourceId: string,
    decision: "approve" | "reject",
    reason: string,
    expectedVersion: number,
  ): Promise<OfficialSourceMetadata> {
    return this.requestJsonMutation<OfficialSourceMetadata>(`/admin/official-sources/${sourceId}/approve`, {
      decision,
      reason,
      expected_version: expectedVersion,
    });
  }

  async suspendOfficialSource(
    sourceId: string,
    reason: string,
    expectedVersion: number,
  ): Promise<OfficialSourceMetadata> {
    return this.requestJsonMutation<OfficialSourceMetadata>(`/admin/official-sources/${sourceId}/suspend`, {
      reason,
      expected_version: expectedVersion,
    });
  }

  async reenableOfficialSource(sourceId: string, expectedVersion: number): Promise<OfficialSourceMetadata> {
    return this.requestJsonMutation<OfficialSourceMetadata>(`/admin/official-sources/${sourceId}/reenable`, {
      client_request_id: crypto.randomUUID(),
      expected_version: expectedVersion,
    });
  }

  async requestMutation<T>(path: string, options: ApiMutationOptions = {}): Promise<T> {
    const headers = new Headers(options.headers);
    headers.set("Accept", "application/json");
    if (this.options.baseUrl === undefined) {
      headers.set("X-CSRF-Token", await this.ensureCsrfToken());
    }
    const response = await this.fetcher(
      new URL(apiTransportPath(path, this.options.baseUrl), this.options.baseUrl ?? window.location.origin),
      {
        method: options.method ?? "POST",
        credentials: "include",
        headers,
        body: options.body,
        cache: "no-store",
      },
    );
    if (!response.ok) {
      throw new ApiClientError(response.status, await problemCode(response));
    }
    return (await response.json()) as T;
  }

  private async requestJsonMutation<T>(path: string, body: unknown, headers: HeadersInit = {}): Promise<T> {
    return this.requestMutation<T>(path, {
      headers: { "Content-Type": "application/json", ...headers },
      body: JSON.stringify(body),
    });
  }

  private async get<T>(path: string): Promise<T> {
    const transportPath = apiTransportPath(path, this.options.baseUrl);
    const response = await this.fetcher(new URL(transportPath, this.options.baseUrl ?? window.location.origin), {
      credentials: "include",
      headers: { Accept: "application/json" },
      cache: "no-store",
    });
    if (!response.ok) {
      throw new ApiClientError(response.status, await problemCode(response));
    }
    return (await response.json()) as T;
  }

  private async getOptional<T>(path: string): Promise<T | null> {
    try {
      return await this.get<T>(path);
    } catch (error) {
      if (error instanceof ApiClientError && error.status === 404) {
        return null;
      }
      throw error;
    }
  }

  private async ensureCsrfToken(): Promise<string> {
    if (this.csrfToken !== null) return this.csrfToken;
    const cookieToken = readCookie("au_case_csrf");
    if (cookieToken !== null) {
      this.csrfToken = cookieToken;
      return cookieToken;
    }
    const response = await this.fetcher("/api/auth/csrf", {
      credentials: "include",
      headers: { Accept: "application/json" },
      cache: "no-store",
    });
    if (!response.ok) {
      throw new ApiClientError(response.status, await problemCode(response));
    }
    const body = (await response.json()) as { readonly csrf_token?: unknown };
    if (typeof body.csrf_token !== "string" || body.csrf_token.length < 32) {
      throw new ApiClientError(502, "invalid_csrf_token_response");
    }
    this.csrfToken = body.csrf_token;
    return body.csrf_token;
  }
}

// 1. 输入：调用方传入的 readCookie 函数参数。
// 2. 逻辑：执行 readCookie 所属的页面、组件或客户端交互逻辑。
// 3. 输出：返回函数声明约定的结果；异常场景按调用约定显式失败。
// 4. 为什么：集中说明前端交互边界，避免请求、会话或页面状态被无意绕过。
function readCookie(name: string): string | null {
  if (typeof document === "undefined") return null;
  const prefix = `${name}=`;
  const value = document.cookie.split(";").map((item) => item.trim()).find((item) => item.startsWith(prefix));
  return value === undefined ? null : decodeURIComponent(value.slice(prefix.length));
}

// 1. 输入：调用方传入的 problemCode 函数参数。
// 2. 逻辑：执行 problemCode 所属的页面、组件或客户端交互逻辑。
// 3. 输出：返回函数声明约定的结果；异常场景按调用约定显式失败。
// 4. 为什么：集中说明前端交互边界，避免请求、会话或页面状态被无意绕过。
async function problemCode(response: Response): Promise<string> {
  const body: unknown = await response.json().catch(() => null);
  if (body && typeof body === "object") {
    if ("code" in body && typeof body.code === "string") return body.code;
    if ("detail" in body && typeof body.detail === "string") return body.detail;
  }
  return `http_${response.status}`;
}
