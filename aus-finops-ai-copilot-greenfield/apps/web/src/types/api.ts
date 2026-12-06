export interface CaseProjection {
  readonly case_id: string;
  readonly technical_state: string;
  readonly version: number;
  readonly created_at: string;
  readonly updated_at: string;
}

export interface CaseListResponse {
  readonly cases: readonly CaseProjection[];
}

export interface ReviewTaskProjection {
  readonly task_id: string;
  readonly case_id: string;
  readonly draft_version_id: string;
  readonly task_type: string;
  readonly status: string;
  readonly state_version: number;
  readonly assigned_to: string | null;
  readonly created_at: string;
  readonly updated_at: string;
}

export interface ReviewTaskListResponse {
  readonly tasks: readonly ReviewTaskProjection[];
}

export interface ResolvedReviewTaskResponse {
  readonly task_id: string;
}

export interface TenantPolicyMetadata {
  readonly policy_id: string;
  readonly title: string;
  readonly product_area: string;
  readonly jurisdiction: string;
  readonly lifecycle_status: string;
  readonly current_policy_version_id: string | null;
  readonly pending_policy_version_id: string | null;
  readonly version: number;
}

export interface TenantPolicyMetadataList {
  readonly policies: readonly TenantPolicyMetadata[];
}

export interface PolicyVersionRef {
  readonly policy_id: string;
  readonly source_id: string;
  readonly source_version_id: string;
  readonly approval_status: string;
  readonly activation_status: string;
  readonly applicability: {
    readonly product_area: string;
    readonly jurisdiction: string;
    readonly effective_from: string;
    readonly effective_to?: string | null;
  };
  readonly version: number;
}

export interface TenantPolicyUploadResponse {
  readonly policy: PolicyVersionRef;
}

export interface OfficialSourceMetadata {
  readonly source_id: string;
  readonly authority: string;
  readonly jurisdiction: string;
  readonly https_origin: string | null;
  readonly path_prefixes: readonly string[];
  readonly entrypoint_url: string | null;
  readonly status: string;
  readonly current_config_version_id: string | null;
  readonly pending_config_version_id: string | null;
  readonly current_configuration_hash: string | null;
  readonly pending_configuration_hash: string | null;
  readonly version: number;
}

export interface AuditEventProjection {
  readonly audit_id: string;
  readonly action: string;
  readonly object_type: string;
  readonly object_id: string;
  readonly data_classification: string;
  readonly event_version: number;
  readonly created_at: string;
}

export interface AuditEventListResponse {
  readonly events: readonly AuditEventProjection[];
}

export interface AttachmentUploadResponse {
  readonly attachment_id: string;
  readonly source_id: string;
  readonly source_version_id: string;
  readonly processing_job_id: string;
  readonly status: string;
  readonly was_duplicate: boolean;
}

export interface AttachmentReprocessResponse {
  readonly source_version_id: string;
  readonly processing_job_id: string;
  readonly status: string;
}

export interface ExportJobResponse {
  readonly export: {
    readonly export_job_id: string;
    readonly status: string;
    readonly format: "docx" | "pdf";
    readonly version: number;
  };
}

/**
 * These interfaces mirror the currently exported Plan 06 OpenAPI wire projections. They are kept
 * deliberately narrow until the Plan 08 OpenAPI artifact and generated client are approved.
 */

export interface AttachmentProjection {
  readonly attachment_id: string;
  readonly source_id: string;
  readonly current_source_version_id: string | null;
  readonly pending_source_version_id: string | null;
  readonly processing_status: string;
  readonly lifecycle_status: string;
  readonly authoritative_bytes: number | null;
  readonly authoritative_page_count: number | null;
  readonly extraction_quality: string | null;
  readonly failure_code: string | null;
  readonly warning_codes: readonly string[];
  readonly version: number;
}

export interface AttachmentListResponse {
  readonly attachments: readonly AttachmentProjection[];
}

export interface ConversationResponse {
  readonly conversation_id: string;
  readonly case_id: string;
  readonly status: string;
  readonly active_turn_id: string | null;
  readonly active_run_id?: string | null;
  readonly active_run_status?: string | null;
  readonly summary_cursor: number;
  readonly version: number;
}

export interface EvidenceProjection {
  readonly evidence_id: string;
  readonly source_id: string;
  readonly source_version_id: string;
  readonly statement: string;
  readonly claim_type: string;
  readonly verification_status: string;
  readonly extraction_quality: string | null;
  readonly materiality: string;
  readonly lifecycle_status: string;
  readonly locator: Readonly<Record<string, unknown>>;
  readonly valid_from: string | null;
  readonly valid_to: string | null;
  readonly created_at: string;
  readonly source_view_receipt_id: string | null;
}

export interface EvidenceListResponse {
  readonly evidence: readonly EvidenceProjection[];
}

export interface DraftSectionView {
  readonly section_id: string;
  readonly section_key: string;
  readonly ordinal: number;
  readonly heading_key: string;
  readonly text: string;
  readonly text_hash: string;
}

export interface DraftView {
  readonly version: {
    readonly draft_version_id: string;
    readonly version_no: number;
    readonly content_hash: string;
    readonly state_version: number;
  };
  readonly origin: "agent_generated" | "human_edited" | "repaired";
  readonly parent_version_id: string | null;
  readonly basis: {
    readonly snapshot_id: string;
    readonly snapshot_hash: string;
    readonly case_version: number;
    readonly fact_evidence_count: number;
    readonly policy_evidence_count: number;
  };
  readonly sections: readonly DraftSectionView[];
  readonly capabilities: {
    readonly can_copy: boolean;
    readonly can_download: boolean;
    readonly can_export: boolean;
    readonly denial_reason_codes: readonly string[];
  };
}

export interface DraftListResponse {
  readonly drafts: readonly DraftView[];
}

export interface EffectiveComplianceResult {
  readonly evaluation: {
    readonly evaluation_id: string;
    readonly draft_version_id: string;
    readonly evaluation_hash: string;
    readonly status: "blocked" | "passed" | "requires_human_review" | "running";
    readonly state_version: number;
  };
  readonly effective_blocking_finding_ids: readonly string[];
  readonly warning_finding_ids: readonly string[];
  readonly accepted_reviewable_finding_ids: readonly string[];
}

export interface ApiProblem {
  readonly status: number;
  readonly code: string;
}
