"""Validate untrusted Evidence proposals before authoritative source checks."""
from __future__ import annotations

from dataclasses import dataclass

from packages.schemas.evidence_types import ProposedEvidenceChangeSet, ProposedEvidenceRelation


class EvidenceProposalError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class ValidatedEvidenceProposal:
    changeset: ProposedEvidenceChangeSet


class EvidenceProposalService:
    """Only validates proposal shape; it never grants scope or writes Evidence."""

    # 1. 输入：调用方传入的 self、changeset。
    # 2. 逻辑：验证输入和业务约束，并遵守 EvidenceProposalService 所属的业务约束。
    # 3. 输出：返回签名约定的 ValidatedEvidenceProposal；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    def validate(self, changeset: ProposedEvidenceChangeSet) -> ValidatedEvidenceProposal:
        if not changeset.items:
            raise EvidenceProposalError("An Evidence proposal must contain at least one item")
        references = tuple(item.client_ref for item in changeset.items)
        if any(not reference.strip() for reference in references):
            raise EvidenceProposalError("Every Evidence item requires a client_ref")
        if len(set(references)) != len(references):
            raise EvidenceProposalError("Evidence item client_ref values must be unique")
        for item in changeset.items:
            if item.valid_from is not None and item.valid_to is not None and item.valid_to < item.valid_from:
                raise EvidenceProposalError("Evidence validity range is invalid")
        for relation in changeset.relations:
            self._validate_relation(relation)
        return ValidatedEvidenceProposal(changeset=changeset)

    # 1. 输入：调用方传入的 relation。
    # 2. 逻辑：验证输入和业务约束，并遵守 EvidenceProposalService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    @staticmethod
    def _validate_relation(relation: ProposedEvidenceRelation) -> None:
        EvidenceProposalService._validate_endpoint(
            client_ref=relation.from_client_ref,
            evidence_id=relation.from_evidence_id,
            endpoint="from",
        )
        EvidenceProposalService._validate_endpoint(
            client_ref=relation.to_client_ref,
            evidence_id=relation.to_evidence_id,
            endpoint="to",
        )

    # 1. 输入：调用方传入的 client_ref、evidence_id、endpoint。
    # 2. 逻辑：验证输入和业务约束，并遵守 EvidenceProposalService 所属的业务约束。
    # 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
    # 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
    @staticmethod
    def _validate_endpoint(*, client_ref: str | None, evidence_id: object, endpoint: str) -> None:
        if (client_ref is None) == (evidence_id is None):
            raise EvidenceProposalError(
                f"Evidence relation {endpoint} endpoint must specify exactly one reference"
            )
