import Link from "next/link";

import { visibleNavigation } from "@/lib/navigation";
import type { SessionView } from "@/types/session";

interface RoleNavigationProps {
  readonly session: SessionView | null;
}

// 1. 输入：调用方传入的 RoleNavigation 函数参数。
// 2. 逻辑：执行 RoleNavigation 所属的页面、组件或客户端交互逻辑。
// 3. 输出：返回函数声明约定的结果；异常场景按调用约定显式失败。
// 4. 为什么：集中说明前端交互边界，避免请求、会话或页面状态被无意绕过。
export function RoleNavigation({ session }: RoleNavigationProps) {
  if (!session) {
    return <p className="navigation-status">未建立受控会话</p>;
  }

  return (
    <nav aria-label="主导航">
      <ul className="navigation-list">
        {visibleNavigation(session).map((item) => (
          <li key={item.id}>
            <Link href={item.href}>{item.label}</Link>
          </li>
        ))}
      </ul>
    </nav>
  );
}
