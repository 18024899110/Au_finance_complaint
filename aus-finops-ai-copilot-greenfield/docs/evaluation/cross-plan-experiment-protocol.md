# Cross-Plan Experiment Protocol

Protocol artifact `plan01-v1` remains immutable historical evidence. The current shared, content-free
contract is `plan01-v2-fixed-model-baseline`, which governs Document/OCR, retrieval,
Draft/Compliance, privacy, capacity and UAT evaluation. It records how evidence is collected;
it does not approve feature activation.

The current parameter-space artifact is deliberately bounded and pre-registered. Model comparison is
deferred: `gpt-5.6-terra`, DashScope `text-embedding-v4` at 1024 dimensions, and
`BAAI/bge-reranker-v2-m3` are fixed development-evaluation conditions. Child/parent chunk size,
overlap, retrieval limits, RRF, HNSW, reranker cutoff and OCR values remain alternatives to measure.
The fixed baseline and parameter-space artifacts still require human approval before locked-holdout
execution. A model, Provider, dimension or reranker-version change requires a new baseline and a new
parameter evaluation; old results cannot be reused.

Every dataset is grouped before splitting by its highest applicable Case, attachment, source-version
or source-document identity. A source group may occur in only one partition. Locked holdout data is
never used for tuning; changing membership requires a new dataset version and hash.

Deterministic candidates require ordered reproducibility. Stochastic candidates require a pilot
variance record, distinct seeds, repetitions and a declared confidence interval. Latency measures
both cold and warm paths with explicit workload and resource ceilings. High-risk labels require
independent judgment and append-only adjudication. Hard security, privacy, legal and data-handling
failures reject a candidate regardless of average quality.

Reports are content-free, hash-bound and non-activating. A human decision and the existing versioned
configuration service remain necessary before any controlled development capability can be enabled.

On 2026-09-01 the user confirmed the initial development quality gates and a two-stage experiment
strategy. The immutable approval receipt is
`artifacts/evaluation/plan01-quality-gate-approval-20260901.json`. Hard safety and data-handling
gates remain absolute; OCR error-rate and cold/warm latency thresholds remain pending sufficient
labelled and capacity data.
