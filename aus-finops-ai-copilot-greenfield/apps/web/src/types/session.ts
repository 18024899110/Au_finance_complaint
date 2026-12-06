export type HumanRole =
  | "case_handler"
  | "compliance_reviewer"
  | "knowledge_manager"
  | "system_administrator"
  | "audit_risk_reader";

export type Capability =
  | "case.list"
  | "case.create"
  | "case.read"
  | "conversation.turn.create"
  | "attachment.upload"
  | "attachment.reprocess"
  | "evidence.read"
  | "evidence.review"
  | "draft.read"
  | "draft.edit"
  | "draft.submit"
  | "draft.approve"
  | "draft.export"
  | "policy.manage"
  | "policy.upload"
  | "policy.read"
  | "policy.review"
  | "search_collection.read"
  | "search_collection.propose_activation"
  | "official_source.read_metadata"
  | "official_source.propose"
  | "official_source.approve"
  | "official_source.suspend"
  | "tenant.config.read"
  | "tenant.config.manage"
  | "tenant.kill_switch.engage"
  | "tenant.kill_switch.restore"
  | "review.read"
  | "review.submit"
  | "evidence.attest"
  | "audit.read_operational"
  | "audit.read_case"
  | "official_source.manage"
  | "configuration.manage"
  | "audit.read";

/**
 * A presentation-only projection. It is intentionally not an authentication mechanism and does
 * not contain Case grants, tokens, or approval authority.
 */
export interface SessionView {
  readonly userId: string;
  readonly tenantId: string;
  readonly displayName: string;
  readonly roles: readonly HumanRole[];
  readonly capabilities: readonly Capability[];
  readonly environment: "local_development";
  readonly expiresAt: string;
}
