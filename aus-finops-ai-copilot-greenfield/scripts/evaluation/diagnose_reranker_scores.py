"""Print bounded reranker scores for a synthetic query; evaluation-only diagnostics."""

from __future__ import annotations

import argparse
import asyncio
import json
from dataclasses import asdict
from pathlib import Path

from packages.retrieval.reranker import RerankCandidate, SelfHostedBgeReranker


async def run(args: argparse.Namespace) -> None:
    corpus = [
        json.loads(line)
        for line in args.corpus.read_text(encoding="utf-8").splitlines()
        if line.strip()
    ]
    reranker = SelfHostedBgeReranker.from_environment(
        configuration_version="plan01-fixed-baseline-v2-self-hosted-reranker"
    )
    scores = await reranker.rerank(
        query_text=args.query,
        candidates=tuple(
            RerankCandidate(candidate_id=row["entity_id"], text=row["canonical_text"])
            for row in corpus
        ),
        config_version="plan01-fixed-baseline-v2-self-hosted-reranker",
        max_candidates=len(corpus),
        batch_size=16,
        timeout_seconds=30,
    )
    print(json.dumps([asdict(score) for score in scores], indent=2))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--corpus", type=Path, required=True)
    parser.add_argument("--query", required=True)
    asyncio.run(run(parser.parse_args()))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
