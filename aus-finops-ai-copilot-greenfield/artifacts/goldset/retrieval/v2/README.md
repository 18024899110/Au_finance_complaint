# Retrieval Gold Set v2

This is a synthetic, content-free retrieval evaluation fixture. It contains no customer Case,
attachment, policy, or production query data. The manifest binds the JSONL hash, a corpus manifest
hash, and the Plan 01 v2 fixed-model-baseline protocol reference.

The five source groups are isolated across `development`, `locked_holdout`, `hard_safety`,
`capacity`, and `business_uat`. `corpus-manifest.json` and `corpus.jsonl` are the synthetic,
evaluation-only PostgreSQL authority projection for this fixture; they contain no customer data
and are never the production database. The locked holdout is not an approval to tune or activate
a retrieval configuration. A parameter configuration must still pass the registered experiment
protocol, hard security gates, human review, and Plan 09 controlled enablement.

An evaluation run may provision `eval_retrieval_gold_<version>` with
`packages.evaluation.retrieval.milvus_seed`. This is a separate physical Collection with an
explicit schema, deterministic synthetic rows, Dense HNSW, and a Milvus-native BM25 function.
The module refuses non-evaluation Collection names and never creates or switches a production
Alias. Rows are an evaluation fixture only; the authority projection remains the source used to
validate every candidate before scoring.

`MilvusGoldSetCandidateAdapter` is the evaluation adapter for a real reader: it invokes the
Strong-consistency hybrid search and rejects any candidate that does not match the synthetic
authority projection. Its synthetic scope resolver exists only for this fixture and must not be
used as a production tenant/case resolver.
