import type { RunEvent, SseConnectionState } from "@/types/sse";

interface RunEventsPanelProps {
  readonly events: readonly RunEvent[];
  readonly connection: SseConnectionState;
}

// 1. 输入：调用方传入的 RunEventsPanel 函数参数。
// 2. 逻辑：执行 RunEventsPanel 所属的页面、组件或客户端交互逻辑。
// 3. 输出：返回函数声明约定的结果；异常场景按调用约定显式失败。
// 4. 为什么：集中说明前端交互边界，避免请求、会话或页面状态被无意绕过。
export function RunEventsPanel({ events, connection }: RunEventsPanelProps) {
  if (events.length === 0 && connection.phase === "idle") return null;
  return (
    <section aria-labelledby="run-events-heading">
      <div className="panel-heading">
        <h2 id="run-events-heading">运行进度</h2>
        <span className="status-badge">{connectionLabel(connection.phase)}</span>
      </div>
      {events.length === 0 ? <p className="empty-state">正在等待安全事件…</p> : (
        <ol className="event-list">
          {events.slice(-8).map((event) => <li key={event.eventId}><span>{event.eventType}</span><small>事件 {event.eventId}</small></li>)}
        </ol>
      )}
    </section>
  );
}

// 1. 输入：调用方传入的 connectionLabel 函数参数。
// 2. 逻辑：执行 connectionLabel 所属的页面、组件或客户端交互逻辑。
// 3. 输出：返回函数声明约定的结果；异常场景按调用约定显式失败。
// 4. 为什么：集中说明前端交互边界，避免请求、会话或页面状态被无意绕过。
function connectionLabel(phase: SseConnectionState["phase"]): string {
  return { idle: "未连接", connecting: "连接中", live: "实时", reconnecting: "重连中", offline: "离线", terminal: "已结束" }[phase];
}
