"""Retired generic retrieval entry point."""

from fastapi import APIRouter, Response, status

router = APIRouter(tags=["retrieval"])


# 1. 输入：HTTP 调用方传入的 无显式参数，以及认证和租户上下文。
# 2. 逻辑：完成请求层解析、依赖注入和权限前置检查，再调用对应 Domain Service 处理业务。
# 3. 输出：返回签名约定的 Response；业务异常转换为约定的 HTTP 错误响应。
# 4. 为什么：保持 Router 只负责 HTTP 适配，避免接口层绕过 Service、授权、事务或审计边界。
@router.post("/retrieval/search", status_code=status.HTTP_410_GONE)
async def retired_generic_search() -> Response:
    """Keep the legacy browser-controlled search API permanently unavailable."""
    return Response(status_code=status.HTTP_410_GONE)
