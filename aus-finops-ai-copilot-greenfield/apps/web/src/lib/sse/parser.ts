import type { RunEvent, RunEventType } from "@/types/sse";

export interface ParsedSseFrame {
  readonly id: string | null;
  readonly event: string;
  readonly data: string;
}

// 1. 输入：调用方传入的 parseSseFrames 函数参数。
// 2. 逻辑：执行 parseSseFrames 所属的页面、组件或客户端交互逻辑。
// 3. 输出：返回函数声明约定的结果；异常场景按调用约定显式失败。
// 4. 为什么：集中说明前端交互边界，避免请求、会话或页面状态被无意绕过。
export function parseSseFrames(buffer: string): { frames: readonly ParsedSseFrame[]; remainder: string } {
  const sections = buffer.split(/\r?\n\r?\n/);
  const remainder = sections.pop() ?? "";
  const frames = sections.flatMap(parseFrame);
  return { frames, remainder };
}

// 1. 输入：调用方传入的 parseFrame 函数参数。
// 2. 逻辑：执行 parseFrame 所属的页面、组件或客户端交互逻辑。
// 3. 输出：返回函数声明约定的结果；异常场景按调用约定显式失败。
// 4. 为什么：集中说明前端交互边界，避免请求、会话或页面状态被无意绕过。
function parseFrame(section: string): ParsedSseFrame[] {
  let id: string | null = null;
  let event = "message";
  const data: string[] = [];
  for (const line of section.split(/\r?\n/)) {
    if (line.startsWith("id:")) id = line.slice(3).trim();
    else if (line.startsWith("event:")) event = line.slice(6).trim();
    else if (line.startsWith("data:")) data.push(line.slice(5).trimStart());
  }
  return data.length > 0 ? [{ id, event, data: data.join("\n") }] : [];
}

// 1. 输入：调用方传入的 frameToRunEvent 函数参数。
// 2. 逻辑：执行 frameToRunEvent 所属的页面、组件或客户端交互逻辑。
// 3. 输出：返回函数声明约定的结果；异常场景按调用约定显式失败。
// 4. 为什么：集中说明前端交互边界，避免请求、会话或页面状态被无意绕过。
export function frameToRunEvent(frame: ParsedSseFrame, runId: string): RunEvent | null {
  if (frame.id === null) return null;
  const eventId = Number(frame.id);
  if (!Number.isSafeInteger(eventId) || eventId < 0) return null;
  try {
    const payload = JSON.parse(frame.data) as unknown;
    if (payload === null || typeof payload !== "object" || Array.isArray(payload)) return null;
    return {
      eventId,
      runId,
      eventType: frame.event as RunEventType,
      payload: payload as Readonly<Record<string, unknown>>,
    };
  } catch {
    return null;
  }
}
