import { NextResponse } from "next/server";

import { LOCAL_SESSION_COOKIE, isLocalSessionBridgeEnabled, sessionCookieOptions } from "@/lib/server/session-bridge";

interface LoginBody {
  readonly email?: unknown;
  readonly password?: unknown;
  readonly tenant_id?: unknown;
}

// 1. 输入：调用方传入的 POST 函数参数。
// 2. 逻辑：执行 POST 所属的页面、组件或客户端交互逻辑。
// 3. 输出：返回函数声明约定的结果；异常场景按调用约定显式失败。
// 4. 为什么：集中说明前端交互边界，避免请求、会话或页面状态被无意绕过。
export async function POST(request: Request): Promise<NextResponse> {
  if (!isLocalSessionBridgeEnabled()) {
    return NextResponse.json({ detail: "local_session_bridge_disabled" }, { status: 404 });
  }
  let body: LoginBody;
  try {
    body = (await request.json()) as LoginBody;
  } catch {
    return NextResponse.json({ detail: "invalid_credentials" }, { status: 401 });
  }
  if (typeof body.email !== "string" || typeof body.password !== "string") {
    return NextResponse.json({ detail: "invalid_credentials" }, { status: 401 });
  }
  const upstream = await fetch(new URL("/api/v1/auth/login", backendBaseUrl()), {
    method: "POST",
    headers: { "Content-Type": "application/json", Accept: "application/json" },
    body: JSON.stringify({ email: body.email, password: body.password, tenant_id: body.tenant_id }),
    cache: "no-store",
  });
  if (!upstream.ok) {
    return NextResponse.json({ detail: "invalid_credentials" }, { status: 401 });
  }
  const session = (await upstream.json()) as { readonly session_token?: unknown; readonly expires_at?: unknown };
  if (typeof session.session_token !== "string" || typeof session.expires_at !== "string") {
    return NextResponse.json({ detail: "authentication_unavailable" }, { status: 503 });
  }
  const response = NextResponse.json({ status: "signed_in", expires_at: session.expires_at });
  response.cookies.set(LOCAL_SESSION_COOKIE, session.session_token, sessionCookieOptions());
  return response;
}

// 1. 输入：调用方传入的 backendBaseUrl 函数参数。
// 2. 逻辑：执行 backendBaseUrl 所属的页面、组件或客户端交互逻辑。
// 3. 输出：返回函数声明约定的结果；异常场景按调用约定显式失败。
// 4. 为什么：集中说明前端交互边界，避免请求、会话或页面状态被无意绕过。
function backendBaseUrl(): string {
  return process.env.API_INTERNAL_BASE_URL ?? "http://127.0.0.1:8001";
}
