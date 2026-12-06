"""Deterministic metadata-only input routing for Agent plans."""

from __future__ import annotations

from uuid import UUID

from packages.agent_graph.input_types import InputRouterFeatures, TurnRequestKind
from packages.schemas.agent_types import TurnIntent


class InputRouter:
    """Maps a server-validated request mode to fixed plan features without choosing a plan."""

    # 1. 输入：调用方传入的 self、request_kind、manual_edit_ref。
    # 2. 逻辑：执行该函数所属的后台处理职责，并遵守 InputRouter 所属的业务约束。
    # 3. 输出：返回签名约定的 InputRouterFeatures；异常场景按调用约定显式失败。
    # 4. 为什么：将后台规则集中在此处，避免投递、租约、权限或一致性边界被上层绕过。
    def route(
        self, *, request_kind: TurnRequestKind, manual_edit_ref: UUID | None = None
    ) -> InputRouterFeatures:
        if request_kind is TurnRequestKind.MANUAL_EDIT and manual_edit_ref is None:
            raise ValueError("manual edit routing requires an immutable edit reference")
        if request_kind is not TurnRequestKind.MANUAL_EDIT and manual_edit_ref is not None:
            raise ValueError("only manual edit routing accepts an edit reference")
        intents, question, revision, fact_claim = _ROUTE_FEATURES[request_kind]
        return InputRouterFeatures(
            request_kind=request_kind,
            candidate_intents=intents,
            contains_question=question,
            contains_revision_request=revision,
            contains_possible_fact_claim=fact_claim,
            manual_edit_ref=manual_edit_ref,
        )


_ROUTE_FEATURES: dict[TurnRequestKind, tuple[tuple[TurnIntent, ...], bool, bool, bool]] = {
    TurnRequestKind.INITIAL_COMMAND: ((TurnIntent.INITIAL_ANALYSIS,), False, False, False),
    TurnRequestKind.QUESTION: ((TurnIntent.CASE_QUESTION,), True, False, False),
    TurnRequestKind.REVISION: ((TurnIntent.DRAFT_REVISION,), False, True, False),
    TurnRequestKind.MANUAL_EDIT: ((TurnIntent.MANUAL_EDIT_VALIDATION,), False, True, False),
    TurnRequestKind.FACT_CLAIM: ((TurnIntent.NEW_FACT_CLAIM,), False, False, True),
    TurnRequestKind.MIXED: (
        (TurnIntent.NEW_FACT_CLAIM, TurnIntent.DRAFT_REVISION, TurnIntent.CASE_QUESTION),
        True,
        True,
        True,
    ),
}
