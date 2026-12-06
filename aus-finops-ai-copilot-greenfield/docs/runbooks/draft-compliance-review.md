# Draft And Compliance Review

## Purpose

This runbook covers the internal complaint Draft review path. It does not permit a reviewer to
alter a Draft in place, waive a hard block, or use an approval to bypass Citation, Compliance,
tenant scope, Case scope, or the runtime capability gate.

## Preconditions

1. The Draft is the current immutable version, its basis is fresh, Citation validation is complete,
   and effective Compliance has passed without a blocking Finding.
2. The Case Handler has Case scope and submits the exact Draft version, content hash and Compliance
   evaluation for final approval.
3. The assigned reviewer is an active, available human Compliance Reviewer with Case scope. They
   are not the submitter or the human author of that Draft version.

## Review Actions

- Resolve a reviewable Finding only through the Review Task service. The protected reason is not
  placed in run state, task events, Outbox, SSE or ordinary audit data.
- For a required content change, request a revision. The next version reruns full Citation and
  Compliance validation; the prior approval never transfers.
- Approve or reject only the exact submitted Draft/content-hash/evaluation triplet. An approval
  is invalidated immediately when its Case, Evidence, policy, Citation, Compliance or Draft basis
  changes.
- Critical Findings, unsupported claims, unresolved policy gaps and hard blocks cannot be waived.

## Capability Status

The development runtime is normally disabled. Enabling it requires the evidence-bound Plan 05/06
snapshot and all normal Kill Switch checks. A missing or changed evidence hash is a fail-closed
condition, not a reviewer override path.

Legacy Draft, Citation and Review rows are labelled `legacy_reference` and cannot be submitted,
approved, converted into Evidence, or exported through this workflow.
