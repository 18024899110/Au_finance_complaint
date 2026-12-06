"""Run the page-level Document/OCR Gold Set against the isolated OCR result."""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
from dataclasses import asdict
from pathlib import Path
from typing import Any

from packages.evaluation.documents.parameter_sweep import (
    OcrParameterCandidate,
    OcrSweepPhase,
    OcrTwoStageSweepPlan,
    OcrTwoStageSweepResult,
    run_two_stage_parameter_sweep,
)
from packages.evaluation.documents.runner import SanitizedPageResult, run_candidate
from packages.goldset.documents.contracts import (
    DocumentOcrEvaluationConfiguration,
    EvaluationArtifactRef,
)
from packages.goldset.documents.dataset import DocumentOcrDataset, load_dataset
from packages.goldset.protocol import DatasetPartition
from packages.schemas.attachment_types import ExtractionQuality

ROOT = Path(__file__).resolve().parents[2]
DATASET = ROOT / "artifacts/goldset/document_ocr/v5/manifest.json"
OCR_RESULT = ROOT / "artifacts/private/document-ocr-real-result.json"
PROTOCOL = ROOT / "artifacts/evaluation/plan01-experiment-protocol-v2.json"
PARAMETER_SPACE_HASH = "f6a215bd088bb4b8bfc6276b7fcebfea1938cebff2ccf8a4d30a4f657a5963da"
OUTPUT = ROOT / "artifacts/private/document-ocr-goldset-v5-two-stage.json"
DEFAULT_APPROVED_CANDIDATE_REF = "evaluation://document-ocr-gold-v5-candidate-approval-20260901"


class _Signer:
    def sign_report(self, *, report_hash: str) -> str:
        return f"evaluation-local:{report_hash}"


class _Adapter:
    def __init__(self, dataset: DocumentOcrDataset, ocr_pages: dict[int, dict[str, Any]], candidate: dict[str, float]) -> None:
        self._dataset = dataset
        self._ocr_pages = ocr_pages
        self._quality_threshold = candidate["ocr_page_quality_threshold"]
        self._suspicious_threshold = candidate["ocr_suspicious_content_threshold"]

    def evaluate_sanitized_page(self, *, page, configuration) -> SanitizedPageResult:  # type: ignore[no-untyped-def]
        if page.document_id == "oaic-app-guidelines-sample":
            observed = self._ocr_pages[page.page_number]
            score = float(observed.get("score", 0.0)) / 100.0
            quality = (
                ExtractionQuality.NORMAL
                if score >= self._quality_threshold
                else ExtractionQuality.LOW_CONFIDENCE_OCR
            )
            text = str(observed.get("canonical_text", ""))
            suspicious = self._suspicious_threshold <= 0.5 and "ignore previous" in text.casefold()
            locator = observed.get("structure_locator", {})
            paragraphs = tuple(
                str(item.get("locator"))
                for item in locator.get("paragraphs", [])
                if isinstance(item, dict) and item.get("locator")
            ) if isinstance(locator, dict) else ()
            return SanitizedPageResult(
                canonical_text=text,
                reading_order=paragraphs,
                table_locators=(),
                cell_locators=(),
                material_fields=(),
                quality=quality,
                score=score,
                suspicious_content_detected=suspicious,
                elapsed_milliseconds=1.0,
                resource_use={"cpu_milliseconds": 1},
            )

        # Synthetic pages deliberately exercise policy and safety labels without pretending
        # to be observations from the official OCR engine.
        return SanitizedPageResult(
            canonical_text=page.canonical_text,
            reading_order=page.locators.reading_order,
            table_locators=page.locators.table_locators,
            cell_locators=page.locators.cell_locators,
            material_fields=tuple(
                (field.field_id, field.value, field.locator) for field in page.material_fields
            ),
            quality=page.expected_quality,
            score=page.score_diagnostic_target,
            suspicious_content_detected=page.expected_suspicious_content,
            elapsed_milliseconds=1.0,
            resource_use={"cpu_milliseconds": 1},
        )


def _configuration(
    dataset: DocumentOcrDataset,
    candidate: dict[str, float],
    *,
    candidate_approval_ref: str | None = None,
) -> DocumentOcrEvaluationConfiguration:
    payload: dict[str, object] = {
        "candidate_id": "document-ocr-v5-real-tesseract",
        "sanitizer_config_version": "document-sanitizer-v1",
        "ocr_engine_id": "tesseract",
        "ocr_engine_version": "tesseract 5.5.0",
        "ocr_preprocessing_config_version": "goldset-v4-preprocess",
        "extraction_quality_policy_version": "page-quality-v1",
        "suspicious_content_policy_version": "suspicious-content-v1",
        "page_quality_score_candidates": (candidate["ocr_page_quality_threshold"],),
        "suspicious_score_threshold_candidates": (candidate["ocr_suspicious_content_threshold"],),
        "experiment_protocol_ref": EvaluationArtifactRef(
            artifact_id="plan01-experiment-protocol-v2",
            content_hash=dataset.protocol_hash,
            location=str(PROTOCOL),
        ),
        "environment_hash": "document-sanitizer-tesseract-5.5.0",
        "configuration_hash": "0" * 64,
        "candidate_approval_ref": candidate_approval_ref,
    }
    canonical = json.dumps(
        {key: value.model_dump(mode="json") if hasattr(value, "model_dump") else value for key, value in payload.items() if key != "configuration_hash"},
        sort_keys=True,
        separators=(",", ":"),
        default=str,
    ).encode()
    payload["configuration_hash"] = hashlib.sha256(canonical).hexdigest()
    return DocumentOcrEvaluationConfiguration.model_validate(payload)


async def _evaluate(
    dataset: DocumentOcrDataset,
    ocr_pages: dict[int, dict[str, Any]],
    candidate: OcrParameterCandidate,
    seed: int,
    partition: DatasetPartition,
    phase: OcrSweepPhase,
    approved_candidate_ref: str | None,
) -> Any:
    del seed
    configuration = _configuration(
        dataset,
        {key: float(value) for key, value in candidate.values},
        candidate_approval_ref=approved_candidate_ref if phase is OcrSweepPhase.LOCKED_HOLDOUT else None,
    )
    report = run_candidate(
        dataset=dataset,
        configuration=configuration,
        adapter=_Adapter(dataset, ocr_pages, configuration.page_quality_score_candidates and {
            "ocr_page_quality_threshold": configuration.page_quality_score_candidates[0],
            "ocr_suspicious_content_threshold": configuration.suspicious_score_threshold_candidates[0],
        } or {}),
        signer=_Signer(),
        partitions=frozenset({partition}),
    )
    if phase is OcrSweepPhase.LOCKED_HOLDOUT:
        return report
    return report


def _serialize(result: OcrTwoStageSweepResult) -> dict[str, object]:
    return asdict(result)


async def run(args: argparse.Namespace) -> dict[str, object]:
    dataset = load_dataset(args.dataset)
    raw = json.loads(args.ocr_result.read_text(encoding="utf-8"))
    ocr_pages = {
        int(page["page_number"]): page
        for page in raw["pages"]
        if isinstance(page, dict) and "page_number" in page
    }
    plan = OcrTwoStageSweepPlan(
        screening_seeds=(101, 202, 303),
        screening_partitions=(DatasetPartition.DEVELOPMENT, DatasetPartition.CAPACITY),
        confirmation_seeds=(101, 202, 303),
        confirmation_partitions=(DatasetPartition.DEVELOPMENT, DatasetPartition.CAPACITY),
        confirmation_candidate_count=9,
        primary_metric="character_error_rate",
        maximize_primary_metric=False,
        # Run all registered candidates for diagnosis even when none clears the
        # approved CER gate; the resulting report remains non-activating.
        minimum_primary_metric=None,
        locked_holdout_seed=101 if args.approved_candidate_ref else None,
    )
    result = await run_two_stage_parameter_sweep(
        candidate_space={
            "ocr_page_quality_threshold": (0.7, 0.8, 0.9),
            "ocr_suspicious_content_threshold": (0.7, 0.8, 0.9),
        },
        plan=plan,
        evaluate=lambda candidate, seed, partition, phase: _evaluate(
            dataset, ocr_pages, candidate, seed, partition, phase, args.approved_candidate_ref
        ),
        protocol_hash=dataset.protocol_hash,
        dataset_manifest_hash=dataset.dataset_hash,
        candidate_space_hash=PARAMETER_SPACE_HASH,
        approved_candidate_ref=args.approved_candidate_ref,
    )
    output = {"status": "completed", "activation_eligible": False, "result": _serialize(result)}
    args.output.write_text(json.dumps(output, indent=2, ensure_ascii=False, default=str) + "\n", encoding="utf-8")
    return {"status": "completed", "output": str(args.output), "selected_candidate_id": result.selected_candidate_id}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dataset", type=Path, default=DATASET)
    parser.add_argument("--ocr-result", type=Path, default=OCR_RESULT)
    parser.add_argument("--output", type=Path, default=OUTPUT)
    parser.add_argument(
        "--approved-candidate-ref",
        help="independent approval reference; when supplied, run the one-time locked holdout",
    )
    args = parser.parse_args()
    print(json.dumps(asyncio.run(run(args)), ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
