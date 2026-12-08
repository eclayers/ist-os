"use client";

import {
  getRoomClockRouteApiV1RoomsRoomIdClockGet,
  type RoomClockStateResponse,
} from "@ist-os/contracts";
import { useEffect, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import { apiClient } from "./apiClient";

export interface AttendanceLiveEvent {
  type: "CHECKIN_ACCEPTED" | "ping";
  session_id?: string;
  status?: string;
  source?: string;
  channel?: string;
  marked_at?: string;
}

export interface OpsSlaRadarTicketEvent {
  ticket_id: string;
  severity: string;
  status: string;
  escalation_level: number;
  sla_due_at: string;
}

function resolveWsOrigin(): string {
  if (process.env.NEXT_PUBLIC_WS_ORIGIN) {
    return process.env.NEXT_PUBLIC_WS_ORIGIN;
  }
  if (typeof window !== "undefined") {
    const proto = window.location.protocol === "https:" ? "wss:" : "ws:";
    const host = window.location.hostname || "localhost";
    return `${proto}//${host}:8000`;
  }
  return "ws://localhost:8000";
}

export function useAttendanceLiveSocket(
  sessionId: string | null,
  wsTicket: string | null,
  onCheckin: (ev: AttendanceLiveEvent) => void
): { connected: boolean } {
  const [connected, setConnected] = useState(false);

  useEffect(() => {
    if (!sessionId || !wsTicket) {
      setConnected(false);
      return;
    }

    let cancelled = false;
    let ws: WebSocket | null = null;
    let retryTimer: ReturnType<typeof setTimeout> | null = null;
    let attempt = 0;

    const connect = () => {
      if (cancelled) return;
      const url = `${resolveWsOrigin()}/ws/v1/attendance/${sessionId}?ticket=${encodeURIComponent(wsTicket)}`;
      ws = new WebSocket(url);

      ws.onopen = () => {
        if (!cancelled) {
          attempt = 0;
          setConnected(true);
        }
      };

      ws.onmessage = (event) => {
        try {
          const parsed = JSON.parse(String(event.data)) as AttendanceLiveEvent;
          if (parsed.type === "CHECKIN_ACCEPTED") {
            onCheckin(parsed);
          }
        } catch {
          // ignore malformed WS frames
        }
      };

      ws.onclose = () => {
        if (cancelled) return;
        setConnected(false);
        attempt += 1;
        if (attempt <= 3) {
          const delayMs = Math.min(1000 * 2 ** attempt, 8000);
          retryTimer = setTimeout(connect, delayMs);
        }
      };

      ws.onerror = () => {
        ws?.close();
      };
    };

    connect();
    return () => {
      cancelled = true;
      setConnected(false);
      if (retryTimer) clearTimeout(retryTimer);
      ws?.close();
    };
  }, [sessionId, wsTicket, onCheckin]);

  return { connected };
}

export function useOpsSlaRadarStream(enabled: boolean): {
  streamStatus: "idle" | "connected" | "reconnecting";
  snapshotTickets: OpsSlaRadarTicketEvent[];
  lastTickIso: string | null;
} {
  const queryClient = useQueryClient();
  const [streamStatus, setStreamStatus] = useState<
    "idle" | "connected" | "reconnecting"
  >("idle");
  const [snapshotTickets, setSnapshotTickets] = useState<
    OpsSlaRadarTicketEvent[]
  >([]);
  const [lastTickIso, setLastTickIso] = useState<string | null>(null);

  useEffect(() => {
    if (!enabled) {
      setStreamStatus("idle");
      return;
    }

    const es = new EventSource("/sse/v1/ops/sla-radar", {
      withCredentials: true,
    });

    es.onopen = () => {
      setStreamStatus("connected");
    };

    es.addEventListener("snapshot", (ev) => {
      try {
        const parsed = JSON.parse((ev as MessageEvent<string>).data) as {
          tickets?: OpsSlaRadarTicketEvent[];
        };
        if (Array.isArray(parsed.tickets)) {
          setSnapshotTickets(parsed.tickets);
        }
        void queryClient.invalidateQueries({ queryKey: ["ops", "tickets"] });
      } catch {
        // ignore invalid payload
      }
    });

    es.addEventListener("sla_event", () => {
      void queryClient.invalidateQueries({ queryKey: ["ops", "tickets"] });
    });

    es.addEventListener("tick", (ev) => {
      try {
        const parsed = JSON.parse((ev as MessageEvent<string>).data) as {
          ts?: string;
        };
        if (parsed.ts) setLastTickIso(parsed.ts);
      } catch {
        // ignore
      }
    });

    es.onerror = () => {
      setStreamStatus("reconnecting");
    };

    return () => {
      es.close();
      setStreamStatus("idle");
    };
  }, [enabled, queryClient]);

  return { streamStatus, snapshotTickets, lastTickIso };
}

export interface RoomSseEvent {
  type: "MODE_SWITCHED" | "CLOCK_SYNC" | "QUEUE_UPDATED";
  room_id: string;
  active_mode?: string;
  track_id?: string;
  track_title?: string;
  started_at_ms?: number;
  offset_ms?: number;
  state?: string;
  pomodoro_phase?: string;
  pomodoro_duration_ms?: number;
  active_singer_id?: string;
}

export function useRoomEventsStream(
  roomId: string | null,
  enabled: boolean,
  onEvent: (ev: RoomSseEvent) => void,
  onSnapshot?: (clock: RoomClockStateResponse) => void
): { connected: boolean } {
  const [connected, setConnected] = useState(false);

  useEffect(() => {
    if (!roomId || !enabled) {
      setConnected(false);
      return;
    }

    const es = new EventSource(`/sse/v1/rooms/${roomId}/events`, {
      withCredentials: true,
    });

    es.onopen = () => setConnected(true);
    es.onerror = () => setConnected(false);

    es.addEventListener("room_snapshot", (ev) => {
      try {
        const parsed = JSON.parse(
          (ev as MessageEvent<string>).data
        ) as RoomClockStateResponse;
        onSnapshot?.(parsed);
      } catch {
        // ignore malformed snapshot
      }
    });

    es.addEventListener("room_event", (ev) => {
      try {
        const parsed = JSON.parse(
          (ev as MessageEvent<string>).data
        ) as RoomSseEvent;
        onEvent(parsed);
      } catch {
        // ignore malformed event
      }
    });

    return () => {
      es.close();
      setConnected(false);
    };
  }, [roomId, enabled, onEvent, onSnapshot]);

  return { connected };
}

export function usePulseEventsStream(
  enabled: boolean,
  onSuppressed: () => void
): void {
  const queryClient = useQueryClient();

  useEffect(() => {
    if (!enabled) return;

    const es = new EventSource("/sse/v1/pulse/stream", {
      withCredentials: true,
    });

    es.addEventListener("pulse_post", () => {
      void queryClient.invalidateQueries({ queryKey: ["pulse", "feed"] });
    });

    es.addEventListener("suppressed", () => {
      onSuppressed();
    });

    return () => {
      es.close();
    };
  }, [enabled, onSuppressed, queryClient]);
}

export interface ClockSyncEstimate {
  clockOffsetMs: number;
  minRttMs: number;
  latestClock: RoomClockStateResponse;
}

/**
 * 3-ping NTP RTT clock-skew estimator against Valkey room:clock:{room_id}.
 * Selects minimum-RTT sample to bound asymmetry and compute target_playhead:
 * target_playhead = (Date.now() + clockOffsetMs - started_at_ms) + offset_ms.
 */
export async function measureClockSkew3Ping(
  roomId: string
): Promise<ClockSyncEstimate> {
  let bestRtt = Number.POSITIVE_INFINITY;
  let bestOffset = 0;
  let latestClock: RoomClockStateResponse | null = null;

  for (let i = 0; i < 3; i += 1) {
    const t0Epoch = Date.now();
    const t0Perf = performance.now();
    const res = await getRoomClockRouteApiV1RoomsRoomIdClockGet({
      client: apiClient,
      path: { room_id: roomId },
      throwOnError: true,
    });
    const t1Perf = performance.now();
    const rttMs = Math.max(0, t1Perf - t0Perf);
    const localEndMs = t0Epoch + rttMs;
    const estServerMs = res.data.server_now_ms + rttMs / 2;
    const offset = estServerMs - localEndMs;
    latestClock = res.data;

    if (rttMs < bestRtt) {
      bestRtt = rttMs;
      bestOffset = offset;
    }
  }

  if (!latestClock) {
    throw new Error("Unable to fetch room clock state.");
  }

  return {
    clockOffsetMs: Math.round(bestOffset),
    minRttMs: Math.round(bestRtt * 100) / 100,
    latestClock,
  };
}
