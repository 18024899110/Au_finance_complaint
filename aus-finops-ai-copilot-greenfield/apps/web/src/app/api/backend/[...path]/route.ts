import { NextRequest, NextResponse } from "next/server";

import {
  CSRF_COOKIE,
  isLocalSessionBridgeEnabled,
  readLocalSessionToken,
} from "@/lib/server/session-bridge";
import { isAllowedBackendRequest, isTrustedMutationOrigin } from "@/app/api/backend/bff-policy";

type RouteContext = { readonly params: Promise<{ readonly path: readonly string[] }> };

// 1. 输入：调用方传入的 backendBaseUrl 函数参数。
// 2. 逻辑：执行 backendBaseUrl 所属的页面、组件或客户端交互逻辑。
// 3. 输出：返回函数声明约定的结果；异常场景按调用约定显式失败。
// 4. 为什么：集中说明前端交互边界，避免请求、会话或页面状态被无意绕过。
function backendBaseUrl(): string {
  return process.env.API_INTERNAL_BASE_URL ?? "http://127.0.0.1:8001";
}

// 1. 输入：调用方传入的 GET 函数参数。
// 2. 逻辑：执行 GET 所属的页面、组件或客户端交互逻辑。
// 3. 输出：返回函数声明约定的结果；异常场景按调用约定显式失败。
// 4. 为什么：集中说明前端交互边界，避免请求、会话或页面状态被无意绕过。
export async function GET(request: NextRequest, context: RouteContext): Promise<Response> {
  return forward(request, context, "GET");
}

// 1. 输入：调用方传入的 POST 函数参数。
// 2. 逻辑：执行 POST 所属的页面、组件或客户端交互逻辑。
// 3. 输出：返回函数声明约定的结果；异常场景按调用约定显式失败。
// 4. 为什么：集中说明前端交互边界，避免请求、会话或页面状态被无意绕过。
export async function POST(request: NextRequest, context: RouteContext): Promise<Response> {
  return forward(request, context, "POST");
}

// 1. 输入：调用方传入的 PUT 函数参数。
// 2. 逻辑：执行 PUT 所属的页面、组件或客户端交互逻辑。
// 3. 输出：返回函数声明约定的结果；异常场景按调用约定显式失败。
// 4. 为什么：集中说明前端交互边界，避免请求、会话或页面状态被无意绕过。
export async function PUT(request: NextRequest, context: RouteContext): Promise<Response> {
  return forward(request, context, "PUT");
}

// 1. 输入：调用方传入的 forward 函数参数。
// 2. 逻辑：执行 forward 所属的页面、组件或客户端交互逻辑。
// 3. 输出：返回函数声明约定的结果；异常场景按调用约定显式失败。
// 4. 为什么：集中说明前端交互边界，避免请求、会话或页面状态被无意绕过。
async function forward(
  request: NextRequest,
  context: RouteContext,
  method: "GET" | "POST" | "PUT",
): Promise<Response> {
  if (!isLocalSessionBridgeEnabled()) {
    return NextResponse.json({ detail: "local_session_bridge_disabled" }, { status: 404 });
  }
  const token = await readLocalSessionToken();
  if (token === null) {
    return NextResponse.json({ detail: "web_session_bridge_not_configured" }, { status: 401 });
  }
  const { path } = await context.params;
  const backendPath = `/${path.join("/")}`;
  if (!isAllowedBackendRequest(backendPath, request.nextUrl.search, method)) {
    return NextResponse.json({ detail: "backend_path_not_allowlisted" }, { status: 410 });
  }

  if (method !== "GET") {
    const csrfCookie = request.cookies.get(CSRF_COOKIE)?.value;
    const csrfHeader = request.headers.get("x-csrf-token");
    if (csrfCookie === undefined || csrfHeader === null || csrfCookie !== csrfHeader) {
      return NextResponse.json({ detail: "csrf_validation_failed" }, { status: 403 });
    }
    if (
      !isTrustedMutationOrigin(
        request.headers.get("origin"),
        request.nextUrl.origin,
        process.env.WEB_PUBLIC_ORIGIN,
        (process.env.WEB_ENVIRONMENT ?? process.env.APP_ENVIRONMENT ?? "development") === "development",
      )
    ) {
      return NextResponse.json({ detail: "untrusted_mutation_origin" }, { status: 403 });
    }
  }

  const headers = new Headers({
    Accept: request.headers.get("accept") ?? "application/json",
    Authorization: `Bearer ${token}`,
    "X-Development-Session": token,
  });
  for (const name of ["content-type", "content-length", "idempotency-key", "last-event-id"]) {
    const value = request.headers.get(name);
    if (value !== null) headers.set(name, value);
  }
  const browserDeclaredLength = request.headers.get("x-content-length");
  if (browserDeclaredLength !== null && headers.get("content-length") === null) {
    headers.set("content-length", browserDeclaredLength);
  }
  const upstream = await fetch(new URL(backendPath, backendBaseUrl()), {
    method,
    headers,
    body: method === "GET" ? undefined : request.body,
    cache: "no-store",
    ...(method === "GET" ? {} : { duplex: "half" as const }),
  });
  const responseHeaders = new Headers();
  for (const name of ["content-type", "cache-control", "x-accel-buffering", "location"]) {
    const value = upstream.headers.get(name);
    if (value !== null) responseHeaders.set(name, value);
  }
  return new Response(upstream.body, { status: upstream.status, headers: responseHeaders });
}
