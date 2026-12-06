# Plan 03 Document/OCR Experiment

The Document/OCR Gold Set follows the registered `plan01-v1` experiment protocol. It uses only synthetic or
governance-approved rights-cleared inputs, grouped so a source group cannot appear in more than one
partition. No raw customer document or unredacted Case content is stored in the dataset or report.

The dataset stores canonical text and page/table/cell locator truth only where needed for measurement.
It stores one page-level OCR quality label: `normal` or `low_confidence_ocr`. It does not store
word, block, or cell confidence. Optional OCR scores are diagnostic only and are never interpreted as
fact-truth probabilities.

The runner accepts only an already-sanitized page adapter. It cannot bypass CDR, update an attachment,
select a threshold, or activate a configuration. A report is activation-ineligible even when all
metrics pass. A real report must receive its signature reference from an external signing boundary.

Before locked-holdout execution, an approver must register exact engine, sanitizer, preprocessing,
environment, candidate, protocol and dataset evidence in a separately approved candidate artifact.
That approval permits evaluation only; it does not approve any business threshold or attachment
readiness configuration.
