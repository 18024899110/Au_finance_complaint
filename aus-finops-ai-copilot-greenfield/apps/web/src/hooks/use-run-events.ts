"use client";

import { useEffect, useMemo, useRef, useState } from "react";

import { frameToRunEvent, parseSseFrames } from "@/lib/sse/parser";
import { acceptRunEvents, nextConnectionState, nextCursor } from "@/lib/sse/reducer";
import type { RunEvent, SseConnectionState } from "@/types/sse";

const INITIAL_STATE: SseConnectionState = {
  phase: "idle",
  lastCursor: null,
  retryCount: 0,
  lastErrorCode: null,
};

interface UseRunEventsResult {
  readonly events: readonly RunEvent[];
  readonly connection: SseConnectionState;
}

// 1. 输入：调用方传入的 useRunEvents 函数参数。
// 2. 逻辑：执行 useRunEvents 所属的页面、组件或客户端交互逻辑。
// 3. 输出：返回函数声明约定的结果；异常场景按调用约定显式失败。
// 4. 为什么：集中说明前端交互边界，避免请求、会话或页面状态被无意绕过。
export function useRunEvents(runId: string | null): UseRunEventsResult {
  const [events, setEvents] = useState<readonly RunEvent[]>([]);
  const [connection, setConnection] = useState<SseConnectionState>(INITIAL_STATE);
  const cursorRef = useRef<number | null>(null);

  useEffect(() => {
    if (runId === null) {
      setEvents([]);
      cursorRef.current = null;
      setConnection(INITIAL_STATE);
      return;
    }

    const controller = new AbortController();
    let cancelled = false;
    let retryTimer: ReturnType<typeof setTimeout> | undefined;

    // 1. 输入：调用方传入的 connect 函数参数。
    // 2. 逻辑：执行 connect 所属的页面、组件或客户端交互逻辑。
    // 3. 输出：返回函数声明约定的结果；异常场景按调用约定显式失败。
    // 4. 为什么：集中说明前端交互边界，避免请求、会话或页面状态被无意绕过。
    const connect = async () => {
      if (cancelled) return;
      setConnection((current) => nextConnectionState(current, "connect"));
      const headers: Record<string, string> = { Accept: "text/event-stream" };
      if (cursorRef.current !== null) headers["Last-Event-ID"] = String(cursorRef.current);
      try {
        const response = await fetch(`/api/backend/api/v1/runs/${runId}/events`, {
          headers,
          credentials: "include",
          cache: "no-store",
          signal: controller.signal,
        });
        if (!response.ok || response.body === null) {
          throw new Error(`sse_http_${response.status}`);
        }
        setConnection((current) => nextConnectionState(current, "connected"));
        const reader = response.body.getReader();
        const decoder = new TextDecoder();
        let buffer = "";
        for (;;) {
          const chunk = await reader.read();
          if (chunk.done) break;
          buffer += decoder.decode(chunk.value, { stream: true });
          const parsed = parseSseFrames(buffer);
          buffer = parsed.remainder;
          const received = parsed.frames
            .map((frame) => frameToRunEvent(frame, runId))
            .filter((event): event is RunEvent => event !== null);
          if (received.length > 0) {
            setEvents((current) => {
              const next = acceptRunEvents(current, received);
              cursorRef.current = nextCursor(next, cursorRef.current);
              return next;
            });
          }
          if (received.some((event) => ["run_completed", "run_failed", "run_cancelled"].includes(event.eventType))) {
            setConnection((current) => nextConnectionState(current, "terminal"));
            return;
          }
        }
        if (!cancelled) {
          setConnection((current) => nextConnectionState(current, "disconnect"));
          retryTimer = setTimeout(connect, 1_000);
        }
      } catch (error: unknown) {
        if (cancelled || (error instanceof DOMException && error.name === "AbortError")) return;
        setConnection((current) => ({ ...nextConnectionState(current, "retry"), lastErrorCode: "sse_unavailable" }));
        retryTimer = setTimeout(connect, 1_000);
      }
    };

    void connect();
    return () => {
      cancelled = true;
      controller.abort();
      if (retryTimer !== undefined) clearTimeout(retryTimer);
    };
  }, [runId]);

  return useMemo(() => ({ events, connection }), [connection, events]);
}
