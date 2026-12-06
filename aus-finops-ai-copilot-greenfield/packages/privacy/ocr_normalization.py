"""Conservative normalization for OCR-confused identifier detection."""

import re


# 1. 输入：调用方传入的 value。
# 2. 逻辑：规范化输入数据，并遵守 当前模块 所属的业务约束。
# 3. 输出：返回签名约定的 str；异常场景按调用约定显式失败。
# 4. 为什么：将安全、来源、运行时和数据契约规则集中在此处，避免上层调用绕过校验、隔离或版本边界。
def normalize_ocr_text(value: str) -> str:
    """Normalize separators and common OCR confusions without changing stored content."""

    collapsed = re.sub(r"[\u00a0\t\r\n]+", " ", value)
    return collapsed.translate(str.maketrans("Ｏ０１２３４５６７８９Ｉ", "O0123456789I"))
