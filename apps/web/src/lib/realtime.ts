"use client";

import { useEffect, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";

export interface AttendanceLiveEvent {
  type: "CHECKIN_ACCEPTED" | "ping";
  session_id?: string;
  status?: string;
  source?: string;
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
