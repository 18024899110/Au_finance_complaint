"""In-memory Model Gateway input boundary checks."""

from __future__ import annotations

from packages.schemas.context_types import EphemeralAgentContext


class ModelInputRejected(ValueError):
    """The caller attempted to pass a credential or malformed trust boundary to a model."""


_SECRET_MARKERS = ("api_key", "api-key", "authorization: bearer", "-----begin private key", "sk-")


# 1. 输入：调用方传入的 system_contract、context。
# 2. 逻辑：执行该函数所属的 Agent/RAG 领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 None；异常场景按调用约定显式失败。
# 4. 为什么：将 Agent、检索和文档处理规则集中在此处，避免模型或上层调用扩大范围、绕过预算或跳过验证。
def require_safe_model_inputs(*, system_contract: str, context: EphemeralAgentContext) -> None:
    if not system_contract.strip():
        raise ModelInputRejected("model system contract is required")
    for value in (system_contract, *(section.text for section in context.sections)):
        if any(marker in value.lower() for marker in _SECRET_MARKERS):
            raise ModelInputRejected("credentials cannot be included in model input")
