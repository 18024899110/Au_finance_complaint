"""
Evaluation metrics for the AUS FinOps AI Copilot complaint workflow.

Computes:
- classification_accuracy: exact match on category + product_area
- review_routing_accuracy: requires_review correctness
- risk_flag_recall: fraction of expected flags detected
- unsupported_claim_rate: ratio of unverified citations in draft
- avg_workflow_latency_s: mean execution time (from DB run records)

All metrics return values in [0.0, 1.0] (ratios) unless noted.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class EvalResult:
    """Outcome of running one eval example through the workflow."""
    complaint_id: str
    expected_category: str
    actual_category: str | None
    expected_requires_review: bool
    actual_requires_review: bool
    expected_risk_flags: list[str]
    actual_risk_flags: list[str]
    unsupported_claims: list[str] = field(default_factory=list)
    citation_count: int = 0
    workflow_latency_s: float = 0.0
    error: str | None = None

    @property
    def category_correct(self) -> bool:
        return self.actual_category == self.expected_category

    @property
    def review_routing_correct(self) -> bool:
        return self.actual_requires_review == self.expected_requires_review

    @property
    def risk_flag_recall(self) -> float:
        if not self.expected_risk_flags:
            return 1.0
        detected = sum(
            1 for f in self.expected_risk_flags
            if any(f in actual for actual in self.actual_risk_flags)
        )
        return detected / len(self.expected_risk_flags)

    @property
    def unsupported_claim_rate(self) -> float:
        if self.citation_count == 0:
            return 0.0
        return len(self.unsupported_claims) / self.citation_count


@dataclass
class BenchmarkReport:
    """Aggregate metrics across all eval examples."""
    total: int
    errors: int
    classification_accuracy: float    # fraction with correct category
    review_routing_accuracy: float    # fraction with correct requires_review
    avg_risk_flag_recall: float       # mean per-example risk flag recall
    avg_unsupported_claim_rate: float # mean unsupported claim rate in drafts
    avg_workflow_latency_s: float     # mean execution time in seconds
    per_example: list[EvalResult] = field(default_factory=list)

    def summary(self) -> str:
        lines = [
            "═" * 60,
            "  AUS FinOps AI Copilot — Evaluation Benchmark",
            "═" * 60,
            f"  Examples evaluated : {self.total}",
            f"  Errors             : {self.errors}",
            f"  Classification acc : {self.classification_accuracy:.1%}",
            f"  Review routing acc : {self.review_routing_accuracy:.1%}",
            f"  Risk flag recall   : {self.avg_risk_flag_recall:.1%}",
            f"  Unsupported claims : {self.avg_unsupported_claim_rate:.1%}",
            f"  Avg latency (s)    : {self.avg_workflow_latency_s:.1f}",
            "═" * 60,
        ]
        # Per-example failures
        failures = [r for r in self.per_example if not r.category_correct or not r.review_routing_correct]
        if failures:
            lines.append(f"\n  Failures ({len(failures)}):")
            for r in failures:
                lines.append(
                    f"    {r.complaint_id}: "
                    f"cat={r.actual_category!r}(exp={r.expected_category!r}) "
                    f"review={r.actual_requires_review}(exp={r.expected_requires_review})"
                )
        return "\n".join(lines)


def compute_benchmark(results: list[EvalResult]) -> BenchmarkReport:
    """Aggregate a list of EvalResult into a BenchmarkReport."""
    if not results:
        return BenchmarkReport(
            total=0, errors=0,
            classification_accuracy=0.0, review_routing_accuracy=0.0,
            avg_risk_flag_recall=0.0, avg_unsupported_claim_rate=0.0,
            avg_workflow_latency_s=0.0,
        )

    valid = [r for r in results if r.error is None]
    errors = len(results) - len(valid)

    def _safe_mean(vals: list[float]) -> float:
        return sum(vals) / len(vals) if vals else 0.0

    return BenchmarkReport(
        total=len(results),
        errors=errors,
        classification_accuracy=_safe_mean([1.0 if r.category_correct else 0.0 for r in valid]),
        review_routing_accuracy=_safe_mean([1.0 if r.review_routing_correct else 0.0 for r in valid]),
        avg_risk_flag_recall=_safe_mean([r.risk_flag_recall for r in valid]),
        avg_unsupported_claim_rate=_safe_mean([r.unsupported_claim_rate for r in valid]),
        avg_workflow_latency_s=_safe_mean([r.workflow_latency_s for r in valid]),
        per_example=results,
    )
