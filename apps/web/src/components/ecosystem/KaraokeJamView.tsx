"use client";

import type { RoomClockStateResponse } from "@ist-os/contracts";
import { Mic, MicOff, Music, Play, Radio } from "lucide-react";
import { useCallback, useEffect, useState } from "react";
import {
  useActivateKaraokeStageMutation,
  useAddKaraokeQueueMutation,
  useKaraokeQueueQuery,
  useUpdateRoomClockMutation,
} from "../../lib/queries";
import { measureClockSkew3Ping } from "../../lib/realtime";
import { NeoCard } from "../primitives/NeoCard";
import { TelemetryNumber } from "../primitives/TelemetryNumber";

const LYRICS = [
  { atMs: 0, line: "00:00 // Pune, Bengaluru & Hyderabad — live on Valkey Master Clock" },
  { atMs: 4000, line: "00:04 // WebRTC echoCancellation=false, autoGainControl=false" },
  { atMs: 8000, line: "00:08 // Local backing track aligned within < 40ms across campuses" },
  { atMs: 12000, line: "00:12 // Stage singer publishes hi-fi audio; audience syncs playhead" },
];

export function KaraokeJamView({
  roomId,
  isStagePerformer,
  canPublish,
  initialClock,
}: {
  roomId: string;
  isStagePerformer: boolean;
  canPublish: boolean;
  initialClock: RoomClockStateResponse;
}) {
  const queueQuery = useKaraokeQueueQuery(roomId, true);
  const addQueueMut = useAddKaraokeQueueMutation(roomId);
  const activateStageMut = useActivateKaraokeStageMutation(roomId);
  const updateClockMut = useUpdateRoomClockMutation(roomId);

  const [trackTitle, setTrackTitle] = useState("Midnight Campus Jam");
  const [clockState, setClockState] = useState<RoomClockStateResponse>(initialClock);
  const [clockOffsetMs, setClockOffsetMs] = useState(0);
  const [minRttMs, setMinRttMs] = useState(0);
  const [playheadMs, setPlayheadMs] = useState(0);
  const [hiFiAudioActive, setHiFiAudioActive] = useState(false);
  const [syncCount, setSyncCount] = useState(0);

  const syncClockNow = useCallback(async () => {
    const est = await measureClockSkew3Ping(roomId);
    setClockOffsetMs(est.clockOffsetMs);
    setMinRttMs(est.minRttMs);
    setClockState(est.latestClock);
    setSyncCount((c) => c + 1);
  }, [roomId]);

  useEffect(() => {
    setClockState(initialClock);
  }, [initialClock]);

  useEffect(() => {
    void syncClockNow();
  }, [syncClockNow]);

  useEffect(() => {
    const startedMs = clockState.started_at_ms ?? 0;
    const offsetMs = clockState.offset_ms ?? 0;
    if (clockState.state !== "PLAYING" || startedMs <= 0) {
      setPlayheadMs(offsetMs);
      return;
    }
    const timer = window.setInterval(() => {
      const serverNowEst = Date.now() + clockOffsetMs;
      const target = Math.max(0, serverNowEst - startedMs + offsetMs);
      setPlayheadMs(target);
    }, 50);
    return () => window.clearInterval(timer);
  }, [clockState, clockOffsetMs]);

  const queueItems = queueQuery.data?.items ?? [];

  return (
    <div className="grid grid-cols-1 lg:grid-cols-3 gap-4" data-testid="room-view-KARAOKE_JAM">
      <NeoCard accent="signal" className="lg:col-span-2 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <Music className="h-4 w-4 text-signal" aria-hidden="true" />
            <h3 className="text-sm font-semibold">
              Karaoke / Jam — Valkey Master-Clock NTP Sync
            </h3>
          </div>
          <span
            data-testid="karaoke-stage-badge"
            className={`font-mono text-xs border px-2 py-0.5 ${
              canPublish
                ? "border-signal/60 bg-signal/10 text-signal"
                : "border-crisp bg-subtle text-muted"
            }`}
          >
            {isStagePerformer && canPublish
              ? "STAGE_PERFORMER (canPublish=true)"
              : "AUDIENCE (canPublish=false)"}
          </span>
        </div>

        <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
          <NeoCard className="p-3">
            <p className="font-mono text-[10px] text-muted">TARGET PLAYHEAD</p>
            <TelemetryNumber
              data-testid="karaoke-playhead-ms"
              value={`${Math.round(playheadMs)}`}
              unit="ms"
              tone="signal"
              className="text-lg font-semibold"
            />
          </NeoCard>
          <NeoCard className="p-3">
            <p className="font-mono text-[10px] text-muted">3-PING RTT / OFFSET</p>
            <TelemetryNumber
              data-testid="karaoke-clock-skew-ms"
              data-sync-count={syncCount}
              value={`${minRttMs}ms / ${clockOffsetMs}ms`}
              className="text-sm font-semibold"
            />
          </NeoCard>
          <NeoCard className="p-3">
            <p className="font-mono text-[10px] text-muted">TRACK STATE</p>
            <p className="font-mono text-sm font-semibold text-ink">
              {clockState.state} // {clockState.track_title || "IDLE"}
            </p>
          </NeoCard>
        </div>

        <div className="border border-crisp bg-canvas p-4 space-y-2">
          <p className="font-mono text-[11px] uppercase tracking-wider text-muted">
            Synchronized Lyrics &amp; Local Backing Track Timeline
          </p>
          {LYRICS.map((l) => {
            const active = playheadMs >= l.atMs && playheadMs < l.atMs + 4000;
            return (
              <p
                key={l.atMs}
                className={`font-mono text-xs transition-colors ${
                  active ? "text-signal font-semibold" : "text-muted"
                }`}
              >
                {l.line}
              </p>
            );
          })}
        </div>

        <div className="flex flex-wrap items-center gap-3">
          <button
            type="button"
            data-testid="karaoke-start-clock-btn"
            onClick={() =>
              updateClockMut.mutate(
                {
                  state: "PLAYING",
                  track_id: "track-ist-anthem-01",
                  track_title: trackTitle,
                  offset_ms: 0,
                },
                {
                  onSuccess: (next) => {
                    setClockState(next);
                    void syncClockNow();
                  },
                }
              )
            }
            className="flex items-center gap-1.5 border border-signal bg-signal/15 px-3 py-1.5 text-xs font-mono text-signal hover:bg-signal/25"
          >
            <Play className="h-3.5 w-3.5" aria-hidden="true" />
            START MASTER CLOCK
          </button>

          <button
            type="button"
            data-testid="karaoke-resync-btn"
            onClick={() => void syncClockNow()}
            className="flex items-center gap-1.5 border border-crisp bg-subtle px-3 py-1.5 text-xs font-mono hover:border-signal"
          >
            <Radio className="h-3.5 w-3.5" aria-hidden="true" />
            3-PING NTP SYNC
          </button>

          <button
            type="button"
            disabled={!canPublish}
            onClick={() => setHiFiAudioActive((v) => !v)}
            className="flex items-center gap-1.5 border border-crisp bg-canvas px-3 py-1.5 text-xs font-mono disabled:opacity-50"
          >
            {hiFiAudioActive ? (
              <Mic className="h-3.5 w-3.5 text-signal" aria-hidden="true" />
            ) : (
              <MicOff className="h-3.5 w-3.5 text-muted" aria-hidden="true" />
            )}
            {hiFiAudioActive
              ? "HI-FI VOCAL ACTIVE (EC/AGC OFF)"
              : "ENABLE HI-FI VOCAL MIC"}
          </button>
        </div>
      </NeoCard>

      <NeoCard className="space-y-3" data-testid="karaoke-queue">
        <h3 className="font-mono text-xs uppercase tracking-wider text-muted">
          Stage Singer Queue ({queueItems.length})
        </h3>
        <div className="flex gap-2">
          <input
            type="text"
            value={trackTitle}
            onChange={(e) => setTrackTitle(e.target.value)}
            aria-label="Karaoke Track Title"
            className="flex-1 border border-crisp bg-canvas px-2.5 py-1.5 text-xs"
          />
          <button
            type="button"
            onClick={() =>
              addQueueMut.mutate({
                track_id: `track-${Date.now()}`,
                track_title: trackTitle.trim() || "Campus Jam",
              })
            }
            className="border border-crisp bg-subtle px-3 py-1.5 text-xs font-mono hover:border-signal"
          >
            + QUEUE
          </button>
        </div>
        <div className="space-y-2">
          {queueItems.map((item) => (
            <div
              key={item.id}
              className="border border-crisp bg-canvas p-2.5 flex items-center justify-between gap-2"
            >
              <div>
                <p className="text-xs font-semibold">{item.track_title}</p>
                <p className="font-mono text-[10px] text-muted">
                  {item.display_name} // {item.status}
                </p>
              </div>
              <button
                type="button"
                onClick={() =>
                  activateStageMut.mutate(item.id, {
                    onSuccess: (next) => {
                      setClockState(next);
                      void syncClockNow();
                    },
                  })
                }
                className="border border-signal/50 px-2 py-1 text-[10px] font-mono text-signal"
              >
                ON STAGE
              </button>
            </div>
          ))}
        </div>
      </NeoCard>
    </div>
  );
}
