import type {
  AttachmentProjection,
  ConversationResponse,
  DraftView,
  EffectiveComplianceResult,
  EvidenceProjection,
} from "@/types/api";

export interface CaseWorkspaceData {
  readonly caseId: string;
  readonly conversation: ConversationResponse | null;
  readonly attachments: readonly AttachmentProjection[];
  readonly evidence: readonly EvidenceProjection[];
  readonly draft: DraftView | null;
  readonly compliance: EffectiveComplianceResult | null;
}
