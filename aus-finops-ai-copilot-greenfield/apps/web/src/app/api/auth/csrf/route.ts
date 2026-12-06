import { randomBytes } from "node:crypto";
import { NextResponse } from "next/server";

import {
  CSRF_COOKIE,
  csrfCookieOptions,
  isLocalSessionBridgeEnabled,
} from "@/lib/server/session-bridge";

// 1. 输入：调用方传入的 GET 函数参数。
// 2. 逻辑：执行 GET 所属的页面、组件或客户端交互逻辑。
// 3. 输出：返回函数声明约定的结果；异常场景按调用约定显式失败。
// 4. 为什么：集中说明前端交互边界，避免请求、会话或页面状态被无意绕过。
export function GET(): NextResponse {
  if (!isLocalSessionBridgeEnabled()) {
    return NextResponse.json({ detail: "local_session_bridge_disabled" }, { status: 404 });
  }
  const token = randomBytes(32).toString("hex");
  const response = NextResponse.json({ csrf_token: token });
  response.cookies.set(CSRF_COOKIE, token, csrfCookieOptions());
  return response;
}
