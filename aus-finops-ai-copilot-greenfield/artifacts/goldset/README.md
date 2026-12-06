# Gold Set Assets

This directory stores versioned, content-addressed Gold Set inputs. A Gold Set is the governed
standard question set and expected truth used to evaluate a candidate; it is not an evaluation
report or an activation decision.

- `document_ocr/`: CDR and OCR page-level truth.
- `retrieval/`: query, expected Chunk, source-version, coverage, no-answer, and hard-safety truth.
- `draft_compliance/`: structured Draft and Compliance truth.
- `raw_sources/`: versioned, unsliced public source files used only for evaluation traceability.

当前下载源候选为 `raw_sources/v1`，绑定的 Gold Set 候选为 Retrieval `v5` 和 Document/OCR `v5`
（v4 保留为历史候选）。Document/OCR v5 的 OAIC 前三页与真实 OCR 使用同页范围的独立文本真值。
这些版本仍是 `evaluation-only`，不会进入生产知识库、Milvus 正式 Collection 或运行时配置；
来源还需要按正式来源审批流程复核后才能用于生产知识。

Candidate configurations remain in `../evaluation/`. Generated or historical candidate reports are
stored in `../evaluation_reports/`. Private local test output remains under `../private/` and is
ignored by Git.
