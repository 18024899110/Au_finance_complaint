import type { RunEvent, SseConnectionState } from "@/types/sse";

// 1. 输入：调用方传入的 acceptRunEvents 函数参数。
// 2. 逻辑：执行 acceptRunEvents 所属的页面、组件或客户端交互逻辑。
// 3. 输出：返回函数声明约定的结果；异常场景按调用约定显式失败。
// 4. 为什么：集中说明前端交互边界，避免请求、会话或页面状态被无意绕过。
export function acceptRunEvents(
  existing: readonly RunEvent[],
  incoming: readonly RunEvent[],
): readonly RunEvent[] {
  const byId = new Map(existing.map((event) => [event.eventId, event]));
  for (const event of incoming) {
    if (!byId.has(event.eventId)) byId.set(event.eventId, event);
  }
  return [...byId.values()].sort((left, right) => left.eventId - right.eventId);
}

// 1. 输入：调用方传入的 nextCursor 函数参数。
// 2. 逻辑：执行 nextCursor 所属的页面、组件或客户端交互逻辑。
// 3. 输出：返回函数声明约定的结果；异常场景按调用约定显式失败。
// 4. 为什么：集中说明前端交互边界，避免请求、会话或页面状态被无意绕过。
export function nextCursor(events: readonly RunEvent[], current: number | null): number | null {
  return events.reduce<number | null>((cursor, event) => {
    if (cursor === null || event.eventId > cursor) return event.eventId;
    return cursor;
  }, current);
}

// 1. 输入：调用方传入的 nextConnectionState 函数参数。
// 2. 逻辑：执行 nextConnectionState 所属的页面、组件或客户端交互逻辑。
// 3. 输出：返回函数声明约定的结果；异常场景按调用约定显式失败。
// 4. 为什么：集中说明前端交互边界，避免请求、会话或页面状态被无意绕过。
export function nextConnectionState(
  state: SseConnectionState,
  action: "connect" | "connected" | "disconnect" | "retry" | "terminal" | "offline",
): SseConnectionState {
  if (action === "connect") return { ...state, phase: "connecting", lastErrorCode: null };
  if (action === "connected") return { ...state, phase: "live", lastErrorCode: null };
  if (action === "disconnect") return { ...state, phase: "reconnecting" };
  if (action === "retry") return { ...state, phase: "reconnecting", retryCount: state.retryCount + 1 };
  if (action === "terminal") return { ...state, phase: "terminal" };
  return { ...state, phase: "offline", lastErrorCode: "sse_unavailable" };
}
