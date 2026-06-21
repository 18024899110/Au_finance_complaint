# ADR 002 — LangGraph as Workflow Backbone

**Date:** 2026-03-27
**Status:** Accepted

## Context

The complaint analysis process is multi-step, stateful, and requires conditional branching and human-in-the-loop interruptions. We need an orchestration layer for the AI workflow.

## Options Considered

1. **Sequential LangChain chain** — simple linear chain
2. **Custom state machine** — hand-written Python state machine
3. **LangGraph** — purpose-built stateful workflow graph for LLM applications
4. **Temporal / Airflow** — general-purpose workflow orchestrators

## Decision

LangGraph as the workflow backbone, with LangChain for tool/model integration within nodes.

## Rationale

- **State persistence**: LangGraph's typed state (`ComplaintWorkflowState`) maps directly to the complaint handling domain. Every node reads and updates a shared, auditable state object.
- **Interrupt/resume**: LangGraph supports checkpoint-based interruption for human review gates. This is a first-class requirement for a regulated financial system.
- **Conditional routing**: The `route_review` node uses conditional edges to branch between auto-finalize and human review — cleanly expressed in LangGraph.
- **Observability**: LangSmith natively traces LangGraph runs, showing every node execution, tool call, and state transition.
- **Agent scope control**: LangGraph does not force every node to be an agent. Deterministic nodes (citation verification, risk guardrails) run as plain Python functions — the agent only operates in designated nodes (`plan_evidence_retrieval`, `analyze_case`, `draft_response`).

## Consequences

- The team must understand LangGraph's state/edge model.
- Workflow state changes require schema migration if persisted (Phase 2).
- LangSmith is a de-facto companion — consider it a required dependency for production observability.
