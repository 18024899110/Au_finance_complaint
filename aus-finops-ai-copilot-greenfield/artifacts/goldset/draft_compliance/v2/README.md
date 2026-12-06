# Draft/Compliance Gold Set v2

This metadata-only smoke dataset contains synthetic identifiers and hashes only. It contains no
customer data, actual Draft content, Evidence text, policy text, private human-review reason, or
model output.

The evaluation-only relay adapter uses the separately versioned synthetic fixture sidecar
`content.json` (SHA-256 is recorded in `manifest.json`) transiently in memory. It is not a
production Case source and is never written into the evaluation report.

It is source-group isolated across Plan 01 partitions. The `locked_holdout` partition exists only
to validate split governance. It cannot be evaluated until an approved, bounded parameter-space
artifact is supplied. This version uses the Plan 01 v2 fixed-model baseline. Every generated report
is non-activating.
