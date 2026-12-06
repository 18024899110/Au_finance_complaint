import { NextResponse } from "next/server";
import { cookies } from "next/headers";

import {
  LOCAL_SESSION_COOKIE,
  isLocalSessionBridgeEnabled,
  sessionCookieOptions,
} from "@/lib/server/session-bridge";

interface LocalSessionBody {
  readonly access_token?: unknown;
}

// 1. 输入：调用方传入的 POST 函数参数。
// 2. 逻辑：执行 POST 所属的页面、组件或客户端交互逻辑。
// 3. 输出：返回函数声明约定的结果；异常场景按调用约定显式失败。
// 4. 为什么：集中说明前端交互边界，避免请求、会话或页面状态被无意绕过。
export async function POST(request: Request): Promise<NextResponse> {
  if (!isLocalSessionBridgeEnabled()) {
    return NextResponse.json({ detail: "local_session_bridge_disabled" }, { status: 404 });
  }
  let body: LocalSessionBody;
  try {
    body = (await request.json()) as LocalSessionBody;
  } catch {
    return NextResponse.json({ detail: "invalid_session_request" }, { status: 400 });
  }
  if (typeof body.access_token !== "string" || body.access_token.length < 32) {
    return NextResponse.json({ detail: "invalid_session_request" }, { status: 400 });
  }

  const response = NextResponse.json({ status: "session_cookie_set" });
  response.cookies.set(LOCAL_SESSION_COOKIE, body.access_token, sessionCookieOptions());
  return response;
}

// 1. 输入：调用方传入的 DELETE 函数参数。
// 2. 逻辑：执行 DELETE 所属的页面、组件或客户端交互逻辑。
// 3. 输出：返回函数声明约定的结果；异常场景按调用约定显式失败。
// 4. 为什么：集中说明前端交互边界，避免请求、会话或页面状态被无意绕过。
export async function DELETE(): Promise<NextResponse> {
  if (!isLocalSessionBridgeEnabled()) {
    return NextResponse.json({ detail: "local_session_bridge_disabled" }, { status: 404 });
  }
  const token = (await cookies()).get(LOCAL_SESSION_COOKIE)?.value;
  if (token !== undefined) {
    await fetch(new URL("/api/v1/auth/logout", backendBaseUrl()), {
      method: "POST",
      headers: { "X-Development-Session": token },
      cache: "no-store",
    }).catch(() => undefined);
  }
  const response = NextResponse.json({ status: "signed_out" });
  response.cookies.set(LOCAL_SESSION_COOKIE, "", { ...sessionCookieOptions(), maxAge: 0 });
  return response;
}

// 1. 输入：调用方传入的 backendBaseUrl 函数参数。
// 2. 逻辑：执行 backendBaseUrl 所属的页面、组件或客户端交互逻辑。
// 3. 输出：返回函数声明约定的结果；异常场景按调用约定显式失败。
// 4. 为什么：集中说明前端交互边界，避免请求、会话或页面状态被无意绕过。
function backendBaseUrl(): string {
  return process.env.API_INTERNAL_BASE_URL ?? "http://127.0.0.1:8001";
}
