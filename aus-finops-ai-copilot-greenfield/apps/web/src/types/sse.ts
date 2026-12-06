export type RunEventType =
  | "run_queued"
  | "run_started"
  | "agent_step_started"
  | "agent_step_completed"
  | "draft_version_created"
  | "compliance_completed"
  | "human_review_required"
  | "run_cancelling"
  | "run_cancelled"
  | "resource_limit_reached"
  | "run_failed"
  | "run_completed"
  | "export_queued"
  | "export_completed"
  | "export_failed";

export interface RunEvent {
  readonly eventId: number;
  readonly runId: string;
  readonly eventType: RunEventType;
  readonly payload: Readonly<Record<string, unknown>>;
  readonly createdAt?: string;
}

export interface SseConnectionState {
  readonly phase: "idle" | "connecting" | "live" | "reconnecting" | "offline" | "terminal";
  readonly lastCursor: number | null;
  readonly retryCount: number;
  readonly lastErrorCode: string | null;
}
