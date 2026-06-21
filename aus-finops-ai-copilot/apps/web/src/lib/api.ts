/**
 * API client + typed React Query hooks for the AUS FinOps AI Copilot backend.
 *
 * All mutations return typed data; all queries use stale-while-revalidate.
 * Token is dev-token for Phase 1-8; Phase 9 will wire JWT from auth context.
 */
import axios from "axios";
import { useQuery, useMutation, useQueryClient, UseQueryOptions } from "@tanstack/react-query";

const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

export const apiClient = axios.create({
  baseURL: `${API_URL}/api/v1`,
  headers: {
    "Content-Type": "application/json",
    Authorization: "Bearer dev-token",
  },
  timeout: 30_000,
});

apiClient.interceptors.response.use(
  (response) => response,
  (error) => {
    const message =
      error.response?.data?.detail ??
      error.response?.data?.message ??
      error.message ??
      "An unexpected error occurred";
    return Promise.reject(new Error(message));
  }
);

// ── Types ──────────────────────────────────────────────────────────────────────

export interface RiskFlag {
  flag_type: string;
  description: string;
  severity: string;
}

export interface CaseClassification {
  category: string;
  product_area: string;
  confidence: number;
  risk_score: number;
  requires_review: boolean;
  risk_flags: RiskFlag[];
}

export interface Case {
  case_id: string;
  tenant_id: string;
  complaint_text: string;
  complaint_channel: string;
  product_area: string;
  status: string;
  priority: string;
  is_vulnerable_customer: boolean;
  is_hardship_related: boolean;
  customer_ref: string | null;
  classification: CaseClassification | null;
  created_at: string;
  updated_at: string;
  created_by: string;
  assigned_to: string | null;
  current_run_id: string | null;
  metadata: Record<string, unknown>;
}

export interface CaseListResponse {
  items: Case[];
  total: number;
  page: number;
  page_size: number;
  pages: number;
}

export interface CaseEvent {
  event_id: string;
  case_id: string;
  event_type: string;
  actor_id: string;
  payload: Record<string, unknown>;
  occurred_at: string;
}

export interface CaseCreatePayload {
  complaint_text: string;
  complaint_channel: string;
  product_area: string;
  priority?: string;
  is_vulnerable_customer?: boolean;
  is_hardship_related?: boolean;
  customer_ref?: string;
  metadata?: Record<string, unknown>;
}

export interface CaseUpdatePayload {
  priority?: string;
  product_area?: string;
  assigned_to?: string;
  is_vulnerable_customer?: boolean;
  is_hardship_related?: boolean;
  metadata?: Record<string, unknown>;
}

export interface WorkflowRun {
  run_id: string;
  case_id: string;
  status: string;
  triggered_by: string;
  started_at: string | null;
  completed_at: string | null;
  current_node: string | null;
  langsmith_trace_url: string | null;
  risk_flags: string[];
  review_required: boolean;
  error_message: string | null;
  state_snapshot: Record<string, unknown> | null;
}

export interface Citation {
  citation_id: string;
  case_id: string;
  draft_id: string;
  chunk_id: string;
  claim_text: string;
  source_document_title: string;
  source_section: string | null;
  support_type: "direct" | "inferred" | "partial" | "unsupported";
  verified: boolean;
  created_at: string;
}

export interface WorkflowStep {
  step_id: string;
  run_id: string;
  node_name: string;
  status: string;
  input_summary: Record<string, unknown> | null;
  output_summary: Record<string, unknown> | null;
  tool_calls: Record<string, unknown>[];
  started_at: string | null;
  completed_at: string | null;
  duration_ms: number | null;
  error: string | null;
}

export interface ReviewTask {
  task_id: string;
  case_id: string;
  run_id: string;
  status: string;
  action: string | null;
  reviewer_id: string | null;
  comment: string | null;
  risk_flags: string[];
  escalation_reason: string | null;
  created_at: string;
  updated_at: string;
}

export interface ReviewListResponse {
  items: ReviewTask[];
  total: number;
  page: number;
  page_size: number;
}

export interface Document {
  document_id: string;
  tenant_id: string;
  title: string;
  document_type: string;
  product_area: string;
  sensitivity: string;
  ingestion_status: string;
  current_version_id: string | null;
  chunk_count: number;
  uploaded_by: string;
  created_at: string;
  updated_at: string;
}

export interface DocumentListResponse {
  items: Document[];
  total: number;
  page: number;
  page_size: number;
  pages: number;
}

export interface AuditLog {
  log_id: string;
  tenant_id: string;
  actor_id: string | null;
  action: string;
  object_type: string;
  object_id: string;
  before_summary: Record<string, unknown> | null;
  after_summary: Record<string, unknown> | null;
  metadata: Record<string, unknown>;
  occurred_at: string;
}

export interface AuditLogListResponse {
  items: AuditLog[];
  total: number;
  page: number;
  page_size: number;
}

// ── Raw API calls ──────────────────────────────────────────────────────────────

export const casesApi = {
  list: (params?: Record<string, unknown>): Promise<CaseListResponse> =>
    apiClient.get("/cases", { params }).then((r) => r.data),
  get: (id: string): Promise<Case> =>
    apiClient.get(`/cases/${id}`).then((r) => r.data),
  create: (data: CaseCreatePayload): Promise<Case> =>
    apiClient.post("/cases", data).then((r) => r.data),
  update: (id: string, data: CaseUpdatePayload): Promise<Case> =>
    apiClient.patch(`/cases/${id}`, data).then((r) => r.data),
  getEvents: (id: string): Promise<CaseEvent[]> =>
    apiClient.get(`/cases/${id}/events`).then((r) => r.data),
  triggerWorkflow: (id: string): Promise<{ case_id: string; run_id: string }> =>
    apiClient.post(`/cases/${id}/run-workflow`).then((r) => r.data),
};

export const documentsApi = {
  list: (params?: Record<string, unknown>): Promise<DocumentListResponse> =>
    apiClient.get("/documents", { params }).then((r) => r.data),
  get: (id: string): Promise<Document> =>
    apiClient.get(`/documents/${id}`).then((r) => r.data),
  upload: (formData: FormData): Promise<Document> =>
    apiClient.post("/documents", formData, {
      headers: { "Content-Type": "multipart/form-data" },
    }).then((r) => r.data),
};

export const reviewsApi = {
  getQueue: (params?: Record<string, unknown>): Promise<ReviewListResponse> =>
    apiClient.get("/reviews/queue", { params }).then((r) => r.data),
  getTask: (id: string): Promise<ReviewTask> =>
    apiClient.get(`/reviews/tasks/${id}`).then((r) => r.data),
  submitAction: (
    id: string,
    data: { action: string; comment?: string; edited_draft?: string }
  ): Promise<ReviewTask> =>
    apiClient.post(`/reviews/tasks/${id}/action`, data).then((r) => r.data),
};

export const workflowApi = {
  getRun: (id: string): Promise<WorkflowRun> =>
    apiClient.get(`/workflow/runs/${id}`).then((r) => r.data),
  getSteps: (id: string): Promise<WorkflowStep[]> =>
    apiClient.get(`/workflow/runs/${id}/steps`).then((r) => r.data),
  listCaseRuns: (caseId: string): Promise<WorkflowRun[]> =>
    apiClient.get(`/workflow/cases/${caseId}/runs`).then((r) => r.data),
};

export const retrievalApi = {
  getCitations: (caseId: string, draftId?: string): Promise<Citation[]> =>
    apiClient.get(`/retrieval/citations/${caseId}`, {
      params: draftId ? { draft_id: draftId } : undefined,
    }).then((r) => r.data),
};

export const adminApi = {
  listAuditLogs: (params?: Record<string, unknown>): Promise<AuditLogListResponse> =>
    apiClient.get("/admin/audit-logs", { params }).then((r) => r.data),
};

// ── React Query hooks ─────────────────────────────────────────────────────────

export const QUERY_KEYS = {
  cases: (params?: Record<string, unknown>) => ["cases", params] as const,
  case: (id: string) => ["case", id] as const,
  caseEvents: (id: string) => ["caseEvents", id] as const,
  caseRuns: (id: string) => ["caseRuns", id] as const,
  citations: (caseId: string, draftId?: string) => ["citations", caseId, draftId] as const,
  reviewQueue: (params?: Record<string, unknown>) => ["reviewQueue", params] as const,
  documents: (params?: Record<string, unknown>) => ["documents", params] as const,
  auditLogs: (params?: Record<string, unknown>) => ["auditLogs", params] as const,
} as const;

export function useCases(params?: Record<string, unknown>) {
  return useQuery({
    queryKey: QUERY_KEYS.cases(params),
    queryFn: () => casesApi.list(params),
    staleTime: 15_000,
  });
}

export function useCase(id: string) {
  return useQuery({
    queryKey: QUERY_KEYS.case(id),
    queryFn: () => casesApi.get(id),
    enabled: !!id,
  });
}

export function useCaseEvents(id: string) {
  return useQuery({
    queryKey: QUERY_KEYS.caseEvents(id),
    queryFn: () => casesApi.getEvents(id),
    enabled: !!id,
    staleTime: 10_000,
  });
}

export function useCaseRuns(caseId: string) {
  return useQuery({
    queryKey: QUERY_KEYS.caseRuns(caseId),
    queryFn: () => workflowApi.listCaseRuns(caseId),
    enabled: !!caseId,
    refetchInterval: (query) => {
      // Poll every 5s while a run is queued or running
      const runs = query.state.data;
      const hasActiveRun = Array.isArray(runs) &&
        runs.some((r: WorkflowRun) => ["queued", "running"].includes(r.status));
      return hasActiveRun ? 5_000 : false;
    },
  });
}

export function useWorkflowSteps(runId: string, isActive = false) {
  return useQuery({
    queryKey: ["workflowSteps", runId] as const,
    queryFn: () => workflowApi.getSteps(runId),
    enabled: !!runId,
    staleTime: isActive ? 0 : 30_000,
    refetchInterval: isActive ? 5_000 : false,
  });
}

export function useCitations(caseId: string, draftId?: string) {
  return useQuery({
    queryKey: QUERY_KEYS.citations(caseId, draftId),
    queryFn: () => retrievalApi.getCitations(caseId, draftId),
    enabled: !!caseId,
    staleTime: 60_000,
  });
}

export function useReviewQueue(params?: Record<string, unknown>) {
  return useQuery({
    queryKey: QUERY_KEYS.reviewQueue(params),
    queryFn: () => reviewsApi.getQueue(params),
    staleTime: 15_000,
  });
}

export function useDocuments(params?: Record<string, unknown>) {
  return useQuery({
    queryKey: QUERY_KEYS.documents(params),
    queryFn: () => documentsApi.list(params),
    staleTime: 30_000,
    refetchInterval: (query) => {
      // Poll while any doc is processing
      const data = query.state.data as DocumentListResponse | undefined;
      const hasProcessing = data?.items.some(
        (d) => d.ingestion_status === "processing" || d.ingestion_status === "pending"
      );
      return hasProcessing ? 5_000 : false;
    },
  });
}

export function useAuditLogs(params?: Record<string, unknown>) {
  return useQuery({
    queryKey: QUERY_KEYS.auditLogs(params),
    queryFn: () => adminApi.listAuditLogs(params),
    staleTime: 30_000,
  });
}

// ── Mutations ──────────────────────────────────────────────────────────────────

export function useCreateCase() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: casesApi.create,
    onSuccess: () => qc.invalidateQueries({ queryKey: ["cases"] }),
  });
}

export function useUpdateCase(id: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (data: CaseUpdatePayload) => casesApi.update(id, data),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: QUERY_KEYS.case(id) });
      qc.invalidateQueries({ queryKey: ["cases"] });
    },
  });
}

export function useTriggerWorkflow(caseId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: () => casesApi.triggerWorkflow(caseId),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: QUERY_KEYS.case(caseId) });
      qc.invalidateQueries({ queryKey: QUERY_KEYS.caseRuns(caseId) });
    },
  });
}

export function useSubmitReviewAction(taskId: string) {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: (data: { action: string; comment?: string; edited_draft?: string }) =>
      reviewsApi.submitAction(taskId, data),
    onSuccess: () => {
      qc.invalidateQueries({ queryKey: ["reviewQueue"] });
    },
  });
}

export function useUploadDocument() {
  const qc = useQueryClient();
  return useMutation({
    mutationFn: documentsApi.upload,
    onSuccess: () => qc.invalidateQueries({ queryKey: ["documents"] }),
  });
}
