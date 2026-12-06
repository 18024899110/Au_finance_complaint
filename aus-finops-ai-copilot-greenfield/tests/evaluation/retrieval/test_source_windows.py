from pathlib import Path

from packages.evaluation.retrieval.source_window_chunking import (
    candidate_corpus_from_windows,
    rechunk_source_windows,
)
from packages.goldset.retrieval.source_windows import load_source_windows

ROOT = Path(__file__).resolve().parents[3]


def test_v7_source_windows_are_content_addressed_and_located() -> None:
    bundle = load_source_windows(ROOT / "artifacts/goldset/retrieval/v7/manifest.json")
    assert bundle.version == "v7"
    assert len(bundle.source_windows) == 7
    assert {window.locator_type for window in bundle.source_windows} == {
        "legal_fragment",
        "pdf_page_span",
        "synthetic_inline",
    }


def test_v7_context_bundle_contains_long_source_context_for_primary_legal_slices() -> None:
    bundle = load_source_windows(ROOT / "artifacts/goldset/retrieval/v7/context/manifest.json")
    lengths = {window.example_id: len(window.chunking_text.split()) for window in bundle.source_windows}
    assert all(lengths[name] >= 2048 for name in ("corp-s912a", "corp-s912a-records", "privacy-app6", "privacy-app11"))


def test_candidate_chunk_parameters_change_primary_source_layout() -> None:
    bundle = load_source_windows(ROOT / "artifacts/goldset/retrieval/v7/context/manifest.json")
    small = rechunk_source_windows(bundle, parent_max_tokens=1024, child_max_tokens=256, child_overlap_tokens=32)
    large = rechunk_source_windows(bundle, parent_max_tokens=2048, child_max_tokens=512, child_overlap_tokens=64)
    assert len(small["corp-s912a"].children) > len(large["corp-s912a"].children)
    assert small["corp-s912a"].parents[0].chunk_id != large["corp-s912a"].parents[0].chunk_id


def test_candidate_corpus_isolated_records_are_authority_shaped() -> None:
    bundle = load_source_windows(ROOT / "artifacts/goldset/retrieval/v7/context/manifest.json")
    corpus = candidate_corpus_from_windows(
        bundle, parent_max_tokens=1024, child_max_tokens=256, child_overlap_tokens=32
    )
    assert corpus.corpus_id.startswith("retrieval-candidate-v7-")
    assert corpus.records
    assert len({record.child_chunk_id for record in corpus.records}) == len(corpus.records)
    assert all(record.index_visibility == "searchable" for record in corpus.records)
