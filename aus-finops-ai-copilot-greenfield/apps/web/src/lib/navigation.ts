import type { Capability, SessionView } from "@/types/session";

export interface NavigationItem {
  readonly id: string;
  readonly href: string;
  readonly label: string;
  readonly requiredAny: readonly Capability[];
}

export const navigationItems: readonly NavigationItem[] = [
  {
    id: "cases",
    href: "/cases",
    label: "案件工作台",
    requiredAny: ["case.read"],
  },
  {
    id: "reviews",
    href: "/reviews",
    label: "合规复核",
    requiredAny: ["review.read", "draft.approve", "evidence.attest", "policy.review"],
  },
  {
    id: "knowledge",
    href: "/knowledge",
    label: "知识治理",
    requiredAny: ["policy.manage", "policy.upload", "policy.read", "search_collection.read"],
  },
  {
    id: "admin",
    href: "/admin",
    label: "系统管理",
    requiredAny: [
      "official_source.manage",
      "official_source.read_metadata",
      "configuration.manage",
      "tenant.config.manage",
    ],
  },
  {
    id: "audit",
    href: "/audit",
    label: "审计与风险",
    requiredAny: ["audit.read", "audit.read_operational", "audit.read_case"],
  },
];

// 1. 输入：调用方传入的 visibleNavigation 函数参数。
// 2. 逻辑：执行 visibleNavigation 所属的页面、组件或客户端交互逻辑。
// 3. 输出：返回函数声明约定的结果；异常场景按调用约定显式失败。
// 4. 为什么：集中说明前端交互边界，避免请求、会话或页面状态被无意绕过。
export function visibleNavigation(
  session: Pick<SessionView, "capabilities">,
  items: readonly NavigationItem[] = navigationItems,
): readonly NavigationItem[] {
  const capabilities = new Set(session.capabilities);
  return items.filter((item) => item.requiredAny.some((capability) => capabilities.has(capability)));
}
