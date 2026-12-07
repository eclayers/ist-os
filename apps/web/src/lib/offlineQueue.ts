import { del, get, set } from "idb-keyval";
import {
  createTicketRouteApiV1OpsTicketsPost,
  respondBroadcastRouteApiV1OpsBroadcastsBroadcastIdRespondPost,
  type CreateTicketRequest,
} from "@ist-os/contracts";
import {
  apiClient,
  getInMemorySession,
  refreshAccessTokenSingleFlight,
} from "./apiClient";

const QUEUE_KEY = "ist_os_offline_action_queue_v1";
let flushInFlight: Promise<{ flushed: number; remaining: number }> | null = null;

export type OfflineActionInput =
  | {
      kind: "RESPOND_BROADCAST";
      broadcastId: string;
      actionTaken: string;
    }
  | {
      kind: "CREATE_TICKET";
      payload: CreateTicketRequest;
    };

export type OfflineQueuedAction = OfflineActionInput & {
  id: string;
  createdAt: string;
};

export async function readOfflineQueue(): Promise<OfflineQueuedAction[]> {
  if (typeof window === "undefined") return [];
  const items = await get<OfflineQueuedAction[]>(QUEUE_KEY);
  return Array.isArray(items) ? items : [];
}

export async function enqueueOfflineAction(
  action: OfflineActionInput
): Promise<OfflineQueuedAction[]> {
  const existing = await readOfflineQueue();
  const nextItem: OfflineQueuedAction = {
    ...action,
    id:
      typeof crypto !== "undefined" && "randomUUID" in crypto
        ? crypto.randomUUID()
        : `${Date.now()}-${Math.random().toString(16).slice(2)}`,
    createdAt: new Date().toISOString(),
  } as OfflineQueuedAction;
  const updated = [...existing, nextItem];
  await set(QUEUE_KEY, updated);
  return updated;
}

export async function clearOfflineQueue(): Promise<void> {
  await del(QUEUE_KEY);
}

export async function flushOfflineQueue(): Promise<{
  flushed: number;
  remaining: number;
}> {
  if (flushInFlight) {
    return flushInFlight;
  }
  flushInFlight = (async () => {
    const queue = await readOfflineQueue();
    if (queue.length === 0) {
      return { flushed: 0, remaining: 0 };
    }

    if (!getInMemorySession()) {
      await refreshAccessTokenSingleFlight();
    }

    const remaining: OfflineQueuedAction[] = [];
    let flushed = 0;

    for (const item of queue) {
      try {
        if (item.kind === "RESPOND_BROADCAST") {
          const res =
            await respondBroadcastRouteApiV1OpsBroadcastsBroadcastIdRespondPost({
              client: apiClient,
              path: { broadcast_id: item.broadcastId },
              body: {
                action_taken: item.actionTaken,
                payload: {
                  offline_queued_id: item.id,
                  queued_at: item.createdAt,
                },
              },
            });
          if (res.response.ok) {
            flushed += 1;
          } else if (res.response.status >= 400 && res.response.status < 500) {
            // Drop non-retryable client error
          } else {
            remaining.push(item);
          }
        } else if (item.kind === "CREATE_TICKET") {
          const res = await createTicketRouteApiV1OpsTicketsPost({
            client: apiClient,
            body: item.payload,
          });
          if (res.response.ok) {
            flushed += 1;
          } else if (res.response.status >= 400 && res.response.status < 500) {
            // Drop non-retryable client error
          } else {
            remaining.push(item);
          }
        }
      } catch {
        remaining.push(item);
      }
    }

    await set(QUEUE_KEY, remaining);
    return { flushed, remaining: remaining.length };
  })().finally(() => {
    flushInFlight = null;
  });

  return flushInFlight;
}
