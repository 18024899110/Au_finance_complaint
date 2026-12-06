const UUID = "[0-9a-fA-F-]{36}";

const ALLOWED_READ_PATHS = [
  new RegExp(`^/api/v1/session$`),
  new RegExp(`^/api/v1/cases$`),
  new RegExp(`^/api/v1/policies$`),
  new RegExp(`^/api/v1/review-tasks$`),
  new RegExp(`^/admin/official-sources$`),
  new RegExp(`^/api/v1/audit/events$`),
  new RegExp(`^/api/v1/cases/${UUID}/(conversation|attachments|evidence|drafts)$`),
  new RegExp(`^/api/v1/cases/${UUID}/attachments/${UUID}/status$`),
  new RegExp(`^/api/v1/drafts/${UUID}/compliance$`),
  new RegExp(`^/api/v1/runs/${UUID}$`),
  new RegExp(`^/api/v1/runs/${UUID}/events$`),
];

const ALLOWED_MUTATION_PATHS = [
  new RegExp(`^/api/v1/cases$`),
  new RegExp(`^/api/v1/cases/${UUID}/conversation/start$`),
  new RegExp(`^/api/v1/conversations/${UUID}/turns$`),
  new RegExp(`^/api/v1/cases/${UUID}/attachments$`),
  new RegExp(`^/api/v1/cases/${UUID}/attachments/${UUID}/reprocess$`),
  new RegExp(`^/api/v1/runs/${UUID}/(cancel|retry)$`),
  new RegExp(`^/api/v1/review-tasks/${UUID}/(claim|resolve)$`),
  new RegExp(`^/api/v1/drafts/${UUID}/(manual-edits|submit|exports)$`),
  new RegExp(`^/api/v1/draft-submissions/${UUID}/decision$`),
  new RegExp(`^/api/v1/policies$`),
  new RegExp(`^/api/v1/policies/${UUID}/versions/${UUID}/review$`),
  new RegExp(`^/admin/official-sources$`),
  new RegExp(`^/admin/official-sources/${UUID}/(approve|suspend|reenable)$`),
];

// 1. 输入：调用方传入的 isAllowedBackendPath 函数参数。
// 2. 逻辑：执行 isAllowedBackendPath 所属的页面、组件或客户端交互逻辑。
// 3. 输出：返回函数声明约定的结果；异常场景按调用约定显式失败。
// 4. 为什么：集中说明前端交互边界，避免请求、会话或页面状态被无意绕过。
export function isAllowedBackendPath(path: string): boolean {
  return ALLOWED_READ_PATHS.some((pattern) => pattern.test(path));
}

// 1. 输入：调用方传入的 isAllowedBackendMutationPath 函数参数。
// 2. 逻辑：执行 isAllowedBackendMutationPath 所属的页面、组件或客户端交互逻辑。
// 3. 输出：返回函数声明约定的结果；异常场景按调用约定显式失败。
// 4. 为什么：集中说明前端交互边界，避免请求、会话或页面状态被无意绕过。
export function isAllowedBackendMutationPath(path: string): boolean {
  return ALLOWED_MUTATION_PATHS.some((pattern) => pattern.test(path));
}

// 1. 输入：调用方传入的 isAllowedBackendRequest 函数参数。
// 2. 逻辑：执行 isAllowedBackendRequest 所属的页面、组件或客户端交互逻辑。
// 3. 输出：返回函数声明约定的结果；异常场景按调用约定显式失败。
// 4. 为什么：集中说明前端交互边界，避免请求、会话或页面状态被无意绕过。
export function isAllowedBackendRequest(
  path: string,
  search: string,
  method = "GET",
): boolean {
  if (search.length !== 0) return false;
  return method === "GET" ? isAllowedBackendPath(path) : method === "POST" || method === "PUT"
    ? isAllowedBackendMutationPath(path)
    : false;
}

// 1. 输入：调用方传入的 isTrustedMutationOrigin 函数参数。
// 2. 逻辑：执行 isTrustedMutationOrigin 所属的页面、组件或客户端交互逻辑。
// 3. 输出：返回函数声明约定的结果；异常场景按调用约定显式失败。
// 4. 为什么：集中说明前端交互边界，避免请求、会话或页面状态被无意绕过。
export function isTrustedMutationOrigin(
  requestOrigin: string | null,
  requestUrlOrigin: string,
  configuredOrigin?: string,
  allowDevelopmentLoopbackAliases = false,
): boolean {
  if (requestOrigin === null || requestOrigin.length === 0) return false;
  const expectedOrigin = configuredOrigin?.trim() || requestUrlOrigin;
  if (requestOrigin === expectedOrigin) return true;

  // Local development may be opened through either loopback hostname. Keep the
  // exception narrow: HTTP only, identical port, and both origins loopback.
  return allowDevelopmentLoopbackAliases && areDevelopmentLoopbackAliases(requestOrigin, expectedOrigin);
}

// 1. 输入：调用方传入的 areDevelopmentLoopbackAliases 函数参数。
// 2. 逻辑：执行 areDevelopmentLoopbackAliases 所属的页面、组件或客户端交互逻辑。
// 3. 输出：返回函数声明约定的结果；异常场景按调用约定显式失败。
// 4. 为什么：集中说明前端交互边界，避免请求、会话或页面状态被无意绕过。
function areDevelopmentLoopbackAliases(left: string, right: string): boolean {
  try {
    const leftUrl = new URL(left);
    const rightUrl = new URL(right);
    return (
      leftUrl.protocol === "http:" &&
      rightUrl.protocol === "http:" &&
      leftUrl.port === rightUrl.port &&
      isLoopbackHostname(leftUrl.hostname) &&
      isLoopbackHostname(rightUrl.hostname)
    );
  } catch {
    return false;
  }
}

// 1. 输入：调用方传入的 isLoopbackHostname 函数参数。
// 2. 逻辑：执行 isLoopbackHostname 所属的页面、组件或客户端交互逻辑。
// 3. 输出：返回函数声明约定的结果；异常场景按调用约定显式失败。
// 4. 为什么：集中说明前端交互边界，避免请求、会话或页面状态被无意绕过。
function isLoopbackHostname(hostname: string): boolean {
  return hostname === "localhost" || hostname === "127.0.0.1" || hostname === "::1";
}
