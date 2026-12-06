import { NextResponse } from "next/server";

import { isLocalSessionBridgeEnabled } from "@/lib/server/session-bridge";

// 1. 输入：调用方传入的 POST 函数参数。
// 2. 逻辑：执行 POST 所属的页面、组件或客户端交互逻辑。
// 3. 输出：返回函数声明约定的结果；异常场景按调用约定显式失败。
// 4. 为什么：集中说明前端交互边界，避免请求、会话或页面状态被无意绕过。
export async function POST(request: Request): Promise<NextResponse> {
  if (!isLocalSessionBridgeEnabled()) {
    return NextResponse.json({ detail: "local_session_bridge_disabled" }, { status: 404 });
  }
  const body = await request.text();
  const upstream = await fetch(new URL("/api/v1/auth/register", backendBaseUrl()), {
    method: "POST",
    headers: { "Content-Type": "application/json", Accept: "application/json" },
    body,
    cache: "no-store",
  });
  const responseBody = await upstream.text();
  return new NextResponse(responseBody, {
    status: upstream.status,
    headers: { "Content-Type": upstream.headers.get("content-type") ?? "application/json" },
  });
}

// 1. 输入：调用方传入的 backendBaseUrl 函数参数。
// 2. 逻辑：执行 backendBaseUrl 所属的页面、组件或客户端交互逻辑。
// 3. 输出：返回函数声明约定的结果；异常场景按调用约定显式失败。
// 4. 为什么：集中说明前端交互边界，避免请求、会话或页面状态被无意绕过。
function backendBaseUrl(): string {
  return process.env.API_INTERNAL_BASE_URL ?? "http://127.0.0.1:8001";
}
