"""
LangGraph StateGraph construction — 13-node complaint analysis workflow.

Graph topology:
  load_case → redact_pii → classify_case → plan_retrieval → retrieve_evidence
  → rerank_evidence → analyse_complaint → draft_response → verify_citations
  → check_risk ──[review_required=True]──→ create_review_task → finalise
               ──[review_required=False]─────────────────────→ finalise

build_complaint_graph() returns a compiled graph that accepts an initial
ComplaintWorkflowState and executes all nodes synchronously (Celery context).
"""
from langgraph.graph import StateGraph, END

from packages.schemas.workflow_state import ComplaintWorkflowState
from packages.graph.nodes import ComplaintGraphRunner


def route_outcome(state: ComplaintWorkflowState) -> str:
    """
    Conditional edge after check_risk.
    Routes to human review queue or directly to finalise.
    """
    return "create_review_task" if state.review_required else "finalise"


def build_complaint_graph(runner: ComplaintGraphRunner):
    """
    Build and compile the complaint analysis StateGraph.

    Args:
        runner: ComplaintGraphRunner instance with injected DB session and LLM.

    Returns:
        A compiled LangGraph that can be invoked with ComplaintWorkflowState.
    """
    graph = StateGraph(ComplaintWorkflowState)

    # ── Register all 12 nodes (13th is the conditional branch) ───────────────
    graph.add_node("load_case",           runner.load_case)
    graph.add_node("redact_pii",          runner.redact_pii)
    graph.add_node("classify_case",       runner.classify_case)
    graph.add_node("plan_retrieval",      runner.plan_retrieval)
    graph.add_node("retrieve_evidence",   runner.retrieve_evidence)
    graph.add_node("rerank_evidence",     runner.rerank_evidence)
    graph.add_node("analyse_complaint",   runner.analyse_complaint)
    graph.add_node("generate_draft",      runner.draft_response)
    graph.add_node("verify_citations",    runner.verify_citations)
    graph.add_node("check_risk",          runner.check_risk)
    graph.add_node("create_review_task",  runner.create_review_task)
    graph.add_node("finalise",            runner.finalise)

    # ── Linear edges ──────────────────────────────────────────────────────────
    graph.set_entry_point("load_case")
    graph.add_edge("load_case",          "redact_pii")
    graph.add_edge("redact_pii",         "classify_case")
    graph.add_edge("classify_case",      "plan_retrieval")
    graph.add_edge("plan_retrieval",     "retrieve_evidence")
    graph.add_edge("retrieve_evidence",  "rerank_evidence")
    graph.add_edge("rerank_evidence",    "analyse_complaint")
    graph.add_edge("analyse_complaint",  "generate_draft")
    graph.add_edge("generate_draft",     "verify_citations")
    graph.add_edge("verify_citations",   "check_risk")

    # ── Conditional edge after risk check ─────────────────────────────────────
    graph.add_conditional_edges(
        "check_risk",
        route_outcome,
        {
            "create_review_task": "create_review_task",
            "finalise":           "finalise",
        },
    )

    # ── Convergence to terminal node ──────────────────────────────────────────
    graph.add_edge("create_review_task", "finalise")
    graph.add_edge("finalise",           END)

    return graph.compile()
