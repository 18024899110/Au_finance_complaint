#!/usr/bin/env python3
"""
Offline evaluation benchmark for the AUS FinOps AI Copilot complaint workflow.

Usage:
    python scripts/evaluate.py [--examples N] [--output report.json]

Runs the 20-example evaluation dataset through the full LangGraph workflow
and computes classification accuracy, review routing correctness, risk flag
recall, unsupported claim rate, and average latency.

Requires:
    - DATABASE_URL pointing to a PostgreSQL instance with the schema loaded
    - OPENAI_API_KEY for LLM + embedding calls
    - Running Celery worker OR set EVALUATE_INLINE=true to run graphs inline
      (inline mode is slower but requires no Celery/Redis)

Output:
    - Prints a benchmark report to stdout
    - Writes JSON results to --output file (default: eval_results.json)
"""
import argparse
import json
import os
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

# ── Path setup ────────────────────────────────────────────────────────────────
_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(_ROOT / "apps" / "api"))
sys.path.insert(0, str(_ROOT))


def _get_sync_session():
    from sqlalchemy import create_engine
    from sqlalchemy.orm import sessionmaker
    db_url = os.environ.get("DATABASE_URL", "").replace(
        "postgresql+asyncpg://", "postgresql://"
    )
    if not db_url:
        raise RuntimeError("DATABASE_URL not set")
    engine = create_engine(db_url, pool_pre_ping=True)
    return sessionmaker(bind=engine)()


def run_single_example(example, session) -> "EvalResult":
    """Run one evaluation example through the LangGraph workflow synchronously."""
    from packages.evaluation.dataset import EvalExample
    from packages.evaluation.metrics import EvalResult
    from packages.schemas.workflow_state import ComplaintWorkflowState, WorkflowExecutionMetadata
    from packages.graph.nodes import ComplaintGraphRunner
    from packages.graph.graph import build_complaint_graph

    run_id = str(uuid.uuid4())
    t_start = time.monotonic()

    try:
        state = ComplaintWorkflowState(
            case_id=str(uuid.uuid4()),   # synthetic case ID for eval
            tenant_id=str(uuid.uuid4()),
            user_id=str(uuid.uuid4()),
            complaint_text=example.complaint_text,
            complaint_channel=example.complaint_channel,
            product_area=example.product_area,
            case_metadata={
                "is_vulnerable_customer": example.is_vulnerable_customer,
                "is_hardship_related": example.is_hardship_related,
                "customer_ref": None,
                "priority": "medium",
            },
            execution_metadata=WorkflowExecutionMetadata(
                run_id=run_id,
                started_at=datetime.now(timezone.utc).isoformat(),
            ),
        )

        # Build a runner without DB step tracking (eval mode: no DB writes)
        runner = _EvalGraphRunner(run_id=run_id, tenant_id=state.tenant_id)
        compiled = build_complaint_graph(runner)
        final_state = compiled.invoke(state)

        elapsed = time.monotonic() - t_start

        # Extract results
        cls = final_state.case_classification if hasattr(final_state, "case_classification") else None
        if isinstance(final_state, dict):
            cls_dict = final_state.get("case_classification")
            actual_category = cls_dict.category if cls_dict else None
            actual_review = final_state.get("review_required", False)
            actual_flags = [f.flag_type for f in (final_state.get("risk_flags") or [])]
            unsupported = final_state.get("unsupported_claims") or []
            citation_count = len(final_state.get("citations") or [])
        else:
            actual_category = cls.category if cls else None
            actual_review = getattr(final_state, "review_required", False)
            actual_flags = [f.flag_type for f in (getattr(final_state, "risk_flags") or [])]
            unsupported = getattr(final_state, "unsupported_claims") or []
            citation_count = len(getattr(final_state, "citations") or [])

        return EvalResult(
            complaint_id=example.complaint_id,
            expected_category=example.expected_category,
            actual_category=actual_category,
            expected_requires_review=example.expected_requires_review,
            actual_requires_review=actual_review,
            expected_risk_flags=example.expected_risk_flags,
            actual_risk_flags=actual_flags,
            unsupported_claims=unsupported,
            citation_count=citation_count,
            workflow_latency_s=elapsed,
        )

    except Exception as exc:
        elapsed = time.monotonic() - t_start
        print(f"  ERROR [{example.complaint_id}]: {exc}", flush=True)
        return EvalResult(
            complaint_id=example.complaint_id,
            expected_category=example.expected_category,
            actual_category=None,
            expected_requires_review=example.expected_requires_review,
            actual_requires_review=False,
            expected_risk_flags=example.expected_risk_flags,
            actual_risk_flags=[],
            workflow_latency_s=elapsed,
            error=str(exc)[:500],
        )


class _EvalGraphRunner:
    """
    Lightweight runner for eval mode — skips DB writes but runs all LLM nodes.
    Inherits node implementations from ComplaintGraphRunner but stubs out
    all DB-write helpers (step tracking, run updates, finalise DB writes).
    """

    def __init__(self, run_id: str, tenant_id: str):
        import os
        from langchain_openai import ChatOpenAI
        from packages.ingestion.embedder import EmbeddingClient

        self.run_id = uuid.UUID(run_id)
        self.tenant_id = uuid.UUID(tenant_id)
        self._step_counter = 0
        self.session = None  # No DB in eval mode
        self.llm = ChatOpenAI(
            model=os.environ.get("LLM_MODEL", "gpt-4o-mini"),
            temperature=0, timeout=60, max_retries=2,
        )
        self._embedder_instance = EmbeddingClient()

    @property
    def _embedder(self):
        return self._embedder_instance

    # Stub out step tracking (no DB in eval mode)
    def _start_step(self, node_name, input_snapshot=None):
        import structlog
        structlog.get_logger().info("eval.node", node=node_name)
        self._step_counter += 1
        return uuid.uuid4(), datetime.now(timezone.utc)

    def _complete_step(self, step_id, started_at, output_snapshot=None): pass
    def _fail_step(self, step_id, started_at, error): pass

    # Borrow all node implementations from ComplaintGraphRunner
    def __getattr__(self, name):
        from packages.graph.nodes import ComplaintGraphRunner
        method = getattr(ComplaintGraphRunner, name, None)
        if method and callable(method):
            import types
            return types.MethodType(method, self)
        raise AttributeError(name)

    # Override DB-writing nodes to skip persistence
    def create_review_task(self, state) -> dict:
        """Eval mode: skip DB write, just signal review_required in state."""
        return {}

    def finalise(self, state) -> dict:
        """Eval mode: skip all DB writes, just return final_status."""
        final_status = "review_required" if state.review_required else "draft_ready"
        return {"final_status": final_status}

    def load_case(self, state) -> dict:
        """Eval mode: case is already in state, skip DB validation."""
        return {}


def main():
    parser = argparse.ArgumentParser(description="Run evaluation benchmark")
    parser.add_argument("--examples", type=int, default=None,
                        help="Number of examples to run (default: all 20)")
    parser.add_argument("--output", default="eval_results.json",
                        help="Path to write JSON results (default: eval_results.json)")
    parser.add_argument("--langsmith-experiment", default=None,
                        help="LangSmith experiment name for tracing")
    args = parser.parse_args()

    from packages.evaluation.dataset import EVAL_DATASET
    from packages.evaluation.metrics import compute_benchmark

    examples = EVAL_DATASET[:args.examples] if args.examples else EVAL_DATASET

    # Configure LangSmith experiment if requested
    if args.langsmith_experiment and os.environ.get("LANGSMITH_API_KEY"):
        os.environ["LANGCHAIN_TRACING_V2"] = "true"
        os.environ["LANGCHAIN_PROJECT"] = args.langsmith_experiment
        print(f"LangSmith tracing: project={args.langsmith_experiment}")

    print(f"\nRunning {len(examples)} evaluation examples...\n")

    results = []
    for i, example in enumerate(examples, 1):
        print(f"  [{i:02d}/{len(examples)}] {example.complaint_id}: {example.description[:60]}")
        result = run_single_example(example, session=None)
        status = "✓" if (result.category_correct and result.review_routing_correct) else "✗"
        print(f"         {status} cat={result.actual_category!r} review={result.actual_requires_review} "
              f"latency={result.workflow_latency_s:.1f}s")
        results.append(result)

    report = compute_benchmark(results)
    print(f"\n{report.summary()}\n")

    # Write JSON output
    output_path = Path(args.output)
    output_data = {
        "run_at": datetime.now(timezone.utc).isoformat(),
        "total": report.total,
        "errors": report.errors,
        "metrics": {
            "classification_accuracy": round(report.classification_accuracy, 4),
            "review_routing_accuracy": round(report.review_routing_accuracy, 4),
            "avg_risk_flag_recall": round(report.avg_risk_flag_recall, 4),
            "avg_unsupported_claim_rate": round(report.avg_unsupported_claim_rate, 4),
            "avg_workflow_latency_s": round(report.avg_workflow_latency_s, 2),
        },
        "examples": [
            {
                "complaint_id": r.complaint_id,
                "category_correct": r.category_correct,
                "actual_category": r.actual_category,
                "expected_category": r.expected_category,
                "review_routing_correct": r.review_routing_correct,
                "actual_requires_review": r.actual_requires_review,
                "expected_requires_review": r.expected_requires_review,
                "risk_flag_recall": round(r.risk_flag_recall, 4),
                "unsupported_claim_rate": round(r.unsupported_claim_rate, 4),
                "latency_s": round(r.workflow_latency_s, 2),
                "error": r.error,
            }
            for r in results
        ],
    }
    output_path.write_text(json.dumps(output_data, indent=2))
    print(f"Results written to {output_path}")


if __name__ == "__main__":
    main()
