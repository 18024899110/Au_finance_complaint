import { cookies } from "next/headers";

export const LOCAL_SESSION_COOKIE = "au_case_local_session";
export const CSRF_COOKIE = "au_case_csrf";
const LOCAL_SESSION_MAX_AGE_SECONDS = parseSessionLifetime(
  process.env.WEB_SESSION_ABSOLUTE_SECONDS,
  2_592_000,
);

// 1. 输入：调用方传入的 parseSessionLifetime 函数参数。
// 2. 逻辑：执行 parseSessionLifetime 所属的页面、组件或客户端交互逻辑。
// 3. 输出：返回函数声明约定的结果；异常场景按调用约定显式失败。
// 4. 为什么：集中说明前端交互边界，避免请求、会话或页面状态被无意绕过。
function parseSessionLifetime(value: string | undefined, fallback: number): number {
  const parsed = Number(value);
  return Number.isInteger(parsed) && parsed >= 60 ? parsed : fallback;
}

// 1. 输入：调用方传入的 isLocalSessionBridgeEnabled 函数参数。
// 2. 逻辑：执行 isLocalSessionBridgeEnabled 所属的页面、组件或客户端交互逻辑。
// 3. 输出：返回函数声明约定的结果；异常场景按调用约定显式失败。
// 4. 为什么：集中说明前端交互边界，避免请求、会话或页面状态被无意绕过。
export function isLocalSessionBridgeEnabled(): boolean {
  return (process.env.WEB_ENVIRONMENT ?? process.env.APP_ENVIRONMENT ?? "development") === "development";
}

// 1. 输入：调用方传入的 readLocalSessionToken 函数参数。
// 2. 逻辑：执行 readLocalSessionToken 所属的页面、组件或客户端交互逻辑。
// 3. 输出：返回函数声明约定的结果；异常场景按调用约定显式失败。
// 4. 为什么：集中说明前端交互边界，避免请求、会话或页面状态被无意绕过。
export async function readLocalSessionToken(): Promise<string | null> {
  if (!isLocalSessionBridgeEnabled()) {
    return null;
  }
  return (await cookies()).get(LOCAL_SESSION_COOKIE)?.value ?? null;
}

// 1. 输入：调用方传入的 sessionCookieOptions 函数参数。
// 2. 逻辑：执行 sessionCookieOptions 所属的页面、组件或客户端交互逻辑。
// 3. 输出：返回函数声明约定的结果；异常场景按调用约定显式失败。
// 4. 为什么：集中说明前端交互边界，避免请求、会话或页面状态被无意绕过。
export function sessionCookieOptions() {
  return {
    httpOnly: true,
    sameSite: "strict" as const,
    secure: false,
    path: "/",
    maxAge: LOCAL_SESSION_MAX_AGE_SECONDS,
  };
}

// 1. 输入：调用方传入的 csrfCookieOptions 函数参数。
// 2. 逻辑：执行 csrfCookieOptions 所属的页面、组件或客户端交互逻辑。
// 3. 输出：返回函数声明约定的结果；异常场景按调用约定显式失败。
// 4. 为什么：集中说明前端交互边界，避免请求、会话或页面状态被无意绕过。
export function csrfCookieOptions() {
  return {
    httpOnly: false,
    sameSite: "strict" as const,
    secure: false,
    path: "/",
    maxAge: LOCAL_SESSION_MAX_AGE_SECONDS,
  };
}
