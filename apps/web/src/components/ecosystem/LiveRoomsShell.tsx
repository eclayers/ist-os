"use client";

import { HocuspocusProvider } from "@hocuspocus/provider";
import type { RoomJoinResponse, RoomSummary } from "@ist-os/contracts";
import { Room as LiveKitRoom, RoomEvent } from "livekit-client";
import { Radio, Video, WifiOff } from "lucide-react";
import { useCallback, useEffect, useMemo, useState } from "react";
import * as Y from "yjs";
import {
  useCreateRoomMutation,
  useJoinRoomMutation,
  useRoomsListQuery,
  useSwitchRoomModeMutation,
} from "../../lib/queries";
import { useRoomEventsStream, type RoomSseEvent } from "../../lib/realtime";
import { NeoCard } from "../primitives/NeoCard";
import { BuildRoomView } from "./BuildRoomView";
import { GamingRoomView } from "./GamingRoomView";
import { KaraokeJamView } from "./KaraokeJamView";
import { StudyLibraryView } from "./StudyLibraryView";

type RoomMode = RoomSummary["active_mode"];

const MODES: readonly RoomMode[] = [
  "BUILD",
  "KARAOKE_JAM",
  "GAMING",
  "STUDY_LIBRARY",
];

export function LiveRoomsShell({
  enabled,
  initialRoomId = null,
  replicaIndex = 0,
}: {
  enabled: boolean;
  initialRoomId?: string | null;
  replicaIndex?: number;
}) {
  const roomsQuery = useRoomsListQuery(enabled);
  const createRoomMut = useCreateRoomMutation();
  const joinRoomMut = useJoinRoomMutation();
  const switchModeMut = useSwitchRoomModeMutation();

  const [roomTitle, setRoomTitle] = useState("");
  const [selectedReplica, setSelectedReplica] = useState(replicaIndex);
  const [activeJoin, setActiveJoin] = useState<RoomJoinResponse | null>(null);
  const [activeMode, setActiveMode] = useState<RoomMode>("BUILD");
  const [mediaStatus, setMediaStatus] = useState<
    "disconnected" | "connecting" | "connected" | "degraded"
  >("disconnected");
  const [crdtStatus, setCrdtStatus] = useState("disconnected");
  const [provider, setProvider] = useState<HocuspocusProvider | null>(null);

  const activeRoomId = activeJoin?.room.id ?? null;
  const ydoc = useMemo(() => {
    void activeRoomId;
    return new Y.Doc();
  }, [activeRoomId]);

  // Connect Hocuspocus 4.9.0 CRDT provider
  useEffect(() => {
    if (!activeJoin) {
      setProvider(null);
      setCrdtStatus("disconnected");
      return;
    }

    const urls = activeJoin.hocuspocus_ws_urls;
    const targetUrl =
      urls[selectedReplica % Math.max(1, urls.length)] ?? "ws://localhost:1234";

    const hp = new HocuspocusProvider({
      url: targetUrl,
      name: activeJoin.room.id,
      document: ydoc,
      token: activeJoin.hocuspocus_token,
      onStatus: ({ status }) => {
        setCrdtStatus(status);
      },
      onSynced: () => {
        setCrdtStatus("synced");
      },
    });
    setProvider(hp);

    return () => {
      hp.destroy();
      setProvider(null);
    };
  }, [activeJoin, selectedReplica, ydoc]);

  // Connect LiveKit SFU with clean non-blocking fallback if UDP/WebRTC is blocked
  useEffect(() => {
    if (!activeJoin) {
      setMediaStatus("disconnected");
      return;
    }

    let cancelled = false;
    setMediaStatus("connecting");
    const lkRoom = new LiveKitRoom();

    lkRoom.on(RoomEvent.Connected, () => {
      if (!cancelled) setMediaStatus("connected");
    });
    lkRoom.on(RoomEvent.Disconnected, () => {
      if (!cancelled) setMediaStatus("degraded");
    });
    lkRoom.on(RoomEvent.MediaDevicesError, () => {
      if (!cancelled) setMediaStatus("degraded");
    });

    const timeoutHandle = window.setTimeout(() => {
      if (!cancelled && lkRoom.state !== "connected") {
        setMediaStatus("degraded");
      }
    }, 3500);

    void lkRoom
      .connect(activeJoin.livekit_ws_url, activeJoin.livekit_token, {
        autoSubscribe: true,
      })
      .then(() => {
        if (!cancelled) setMediaStatus("connected");
      })
      .catch(() => {
        if (!cancelled) setMediaStatus("degraded");
      });

    return () => {
      cancelled = true;
      window.clearTimeout(timeoutHandle);
      void lkRoom.disconnect();
    };
  }, [activeJoin]);

  // Auto-join initialRoomId from query param if supplied
  const joinInitialRoom = joinRoomMut.mutate;
  useEffect(() => {
    if (enabled && initialRoomId && !activeJoin) {
      joinInitialRoom(initialRoomId, {
        onSuccess: (res) => {
          setActiveJoin(res);
          setActiveMode(res.room.active_mode);
        },
      });
    }
  }, [enabled, initialRoomId, activeJoin, joinInitialRoom]);

  const handleRoomSse = useCallback((ev: RoomSseEvent) => {
    if (ev.type === "MODE_SWITCHED" && ev.active_mode) {
      setActiveMode(ev.active_mode as RoomMode);
    } else if (ev.type === "CLOCK_SYNC") {
      setActiveJoin((prev) =>
        prev
          ? {
              ...prev,
              clock: {
                ...prev.clock,
                state: (ev.state as RoomJoinResponse["clock"]["state"]) ?? prev.clock.state,
                track_id: ev.track_id ?? prev.clock.track_id,
                track_title: ev.track_title ?? prev.clock.track_title,
                started_at_ms: ev.started_at_ms ?? prev.clock.started_at_ms,
                offset_ms: ev.offset_ms ?? prev.clock.offset_ms,
              },
            }
          : prev
      );
    }
  }, []);

  const sseStream = useRoomEventsStream(
    activeRoomId,
    Boolean(activeRoomId),
    handleRoomSse
  );

  const rooms = roomsQuery.data?.rooms ?? [];

  const handleCreateRoom = (e: React.FormEvent) => {
    e.preventDefault();
    const title = roomTitle.trim() || "Cross-Campus Build Studio";
    createRoomMut.mutate(
      { title, active_mode: "BUILD", is_cross_campus: true },
      {
        onSuccess: (joined) => {
          setRoomTitle("");
          setActiveJoin(joined);
          setActiveMode(joined.room.active_mode);
        },
      }
    );
  };

  return (
    <div className="space-y-5" data-testid="live-rooms-shell">
      <NeoCard accent="signal" className="space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-sm font-semibold flex items-center gap-2">
              <Video className="h-4 w-4 text-signal" aria-hidden="true" />
              Multi-Mode Live Rooms (LiveKit v1.9 + Hocuspocus 4.9.0 CRDT)
            </h2>
            <p className="text-xs text-muted mt-0.5">
              One WebRTC + Yjs shell swapping Build, Karaoke/Jam, Gaming, and
              Study Library plugins atomically.
            </p>
          </div>

          <div className="flex items-center gap-2">
            <label className="flex items-center gap-1.5 font-mono text-[11px] text-muted">
              <span>REPLICA:</span>
              <select
                value={selectedReplica}
                onChange={(e) => setSelectedReplica(Number(e.target.value))}
                data-testid="rooms-replica-select"
                aria-label="Hocuspocus Replica Node"
                className="border border-crisp bg-canvas px-2 py-1 text-xs font-mono text-ink"
              >
                <option value={0}>yjs-sync-1 (:1234)</option>
                <option value={1}>yjs-sync-2 (:1236)</option>
              </select>
            </label>
          </div>
        </div>

        <form onSubmit={handleCreateRoom} className="flex flex-wrap gap-2">
          <input
            type="text"
            value={roomTitle}
            onChange={(e) => setRoomTitle(e.target.value)}
            data-testid="rooms-title-input"
            aria-label="Live Room Title"
            placeholder="Room title (e.g. Pune-BLR Systems Jam)"
            className="flex-1 min-w-[220px] border border-crisp bg-canvas px-3 py-2 text-xs text-ink"
          />
          <button
            type="submit"
            disabled={createRoomMut.isPending}
            data-testid="rooms-create-btn"
            className="border border-signal bg-signal/15 px-4 py-2 text-xs font-mono text-signal hover:bg-signal/25"
          >
            {createRoomMut.isPending ? "OPENING..." : "+ LAUNCH LIVE ROOM"}
          </button>
        </form>

        {rooms.length > 0 ? (
          <div className="flex flex-wrap gap-2">
            {rooms.map((rm) => (
              <button
                key={rm.id}
                type="button"
                data-testid={`room-join-btn-${rm.id}`}
                onClick={() =>
                  joinRoomMut.mutate(rm.id, {
                    onSuccess: (res) => {
                      setActiveJoin(res);
                      setActiveMode(res.room.active_mode);
                    },
                  })
                }
                className={`border px-3 py-1.5 text-xs font-mono transition-colors ${
                  activeRoomId === rm.id
                    ? "border-signal bg-subtle text-signal"
                    : "border-crisp bg-canvas text-muted hover:text-ink"
                }`}
              >
                {rm.title} [{rm.active_mode}]
              </button>
            ))}
          </div>
        ) : null}
      </NeoCard>

      {mediaStatus === "degraded" ? (
        <div
          role="status"
          data-testid="media-degraded-banner"
          className="border border-warn/60 bg-warn/10 px-4 py-2.5 flex items-center justify-between gap-3 text-xs font-mono text-warn"
        >
          <span className="flex items-center gap-2">
            <WifiOff className="h-4 w-4" aria-hidden="true" />
            WEBRTC MEDIA DEGRADED (UDP BLOCKED) — Reconnecting SFU media;
            Hocuspocus Yjs CRDT code &amp; whiteboard remain 100% functional.
          </span>
          <span className="text-[11px]">CRDT: {crdtStatus}</span>
        </div>
      ) : null}

      {activeJoin ? (
        <div className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-3 border border-crisp bg-elevated px-4 py-2.5">
            <div className="flex items-center gap-3">
              <span className="font-mono text-xs font-semibold text-ink">
                {activeJoin.room.title}
              </span>
              <span
                data-testid="room-active-mode-badge"
                className="font-mono text-[11px] border border-signal/50 bg-signal/10 px-2 py-0.5 text-signal"
              >
                MODE: {activeMode}
              </span>
              <span className="font-mono text-[11px] text-muted flex items-center gap-1">
                <Radio className="h-3 w-3 text-signal" aria-hidden="true" />
                SSE: {sseStream.connected ? "LIVE" : "SYNC"} // MEDIA:{" "}
                {mediaStatus.toUpperCase()}
              </span>
            </div>

            <div
              role="group"
              aria-label="Room Mode Switcher"
              data-testid="room-mode-switcher"
              className="flex flex-wrap gap-1.5"
            >
              {MODES.map((m) => (
                <button
                  key={m}
                  type="button"
                  data-testid={`room-mode-btn-${m}`}
                  onClick={() =>
                    switchModeMut.mutate(
                      { roomId: activeJoin.room.id, activeMode: m },
                      {
                        onSuccess: (res) => {
                          setActiveMode(res.active_mode);
                        },
                      }
                    )
                  }
                  className={`px-2.5 py-1 text-[11px] font-mono border transition-colors ${
                    activeMode === m
                      ? "border-signal bg-subtle text-signal"
                      : "border-crisp bg-canvas text-muted hover:text-ink"
                  }`}
                >
                  {m}
                </button>
              ))}
            </div>
          </div>

          {activeMode === "BUILD" ? (
            <BuildRoomView
              ydoc={ydoc}
              provider={provider}
              crdtStatus={crdtStatus}
            />
          ) : null}

          {activeMode === "KARAOKE_JAM" ? (
            <KaraokeJamView
              roomId={activeJoin.room.id}
              isStagePerformer={activeJoin.is_stage_performer}
              canPublish={activeJoin.can_publish}
              initialClock={activeJoin.clock}
            />
          ) : null}

          {activeMode === "GAMING" ? <GamingRoomView ydoc={ydoc} /> : null}

          {activeMode === "STUDY_LIBRARY" ? (
            <StudyLibraryView
              roomId={activeJoin.room.id}
              ydoc={ydoc}
              initialClock={activeJoin.clock}
            />
          ) : null}
        </div>
      ) : null}
    </div>
  );
}
