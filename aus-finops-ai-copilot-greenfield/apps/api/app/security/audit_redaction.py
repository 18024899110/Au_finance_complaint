from collections.abc import Mapping

type JsonScalar = str | int | float | bool | None
type JsonValue = JsonScalar | list[JsonValue] | dict[str, JsonValue]

_SECRET_KEYS = frozenset({"authorization", "password", "secret", "secret_key", "token"})
_FORBIDDEN_CONTENT_KEYS = frozenset(
    {
        "complaint_text",
        "document_text",
        "ocr_text",
        "query_text",
        "raw_query",
        "hidden_reasoning",
        "chain_of_thought",
    }
)


class AuditPayloadError(ValueError):
    """Audit payload is unsafe or not valid JSON data."""


# 1. 输入：调用方传入的 value。
# 2. 逻辑：执行该函数所属的领域职责，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 JsonValue；异常场景按调用约定显式失败。
# 4. 为什么：将规则集中在此处，避免上层调用方绕过权限、状态或一致性边界。
def redact_audit_value(value: object) -> JsonValue:
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, list):
        return [redact_audit_value(item) for item in value]
    if isinstance(value, Mapping):
        output: dict[str, JsonValue] = {}
        for key, item in value.items():
            if not isinstance(key, str):
                raise AuditPayloadError("Audit keys must be strings")
            normalised = key.lower()
            if normalised in _FORBIDDEN_CONTENT_KEYS:
                raise AuditPayloadError(f"Raw content is forbidden in audit: {key}")
            if normalised not in _SECRET_KEYS:
                output[key] = redact_audit_value(item)
        return output
    raise AuditPayloadError(f"Unsupported audit value type: {type(value).__name__}")
