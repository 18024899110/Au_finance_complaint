# Document/OCR Gold Set v1

This is a metadata-only synthetic smoke dataset. It contains no customer document, customer name,
production attachment, OCR word/block/cell confidence, or runtime threshold.

`pages.jsonl` records page-level quality labels and exact synthetic locator truth. Its SHA-256 and a
canonical manifest hash are validated by `python -m packages.evaluation.documents.dataset validate`.

The `locked_holdout` partition is deliberately present for split validation but must not be evaluated
until a separately approved candidate evidence document exists. Any smoke report is non-activating.
