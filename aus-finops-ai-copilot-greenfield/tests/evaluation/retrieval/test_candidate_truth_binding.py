from pathlib import Path

from packages.evaluation.retrieval.candidate_truth_binding import build_candidate_corpus_and_bind
from packages.goldset.retrieval.dataset import load_dataset
from packages.goldset.retrieval.source_windows import load_source_windows

ROOT = Path(__file__).resolve().parents[3]


def test_candidate_truth_binding_replaces_fixed_chunk_ids() -> None:
    dataset = load_dataset(ROOT / "artifacts/goldset/retrieval/v6/manifest.json")
    bundle = load_source_windows(ROOT / "artifacts/goldset/retrieval/v7/context/manifest.json")
    bound, corpus = build_candidate_corpus_and_bind(
        dataset,
        bundle=bundle,
        parent_max_tokens=1024,
        child_max_tokens=256,
        child_overlap_tokens=32,
    )
    positive = [example for example in bound.examples if not example.expected_no_answer]
    assert positive
    assert all(example.expected_chunk_ids <= {record.child_chunk_id for record in corpus.records} for example in positive)
    assert all(
        example.expected_no_answer == original.expected_no_answer
        for example, original in zip(bound.examples, dataset.examples, strict=True)
    )
