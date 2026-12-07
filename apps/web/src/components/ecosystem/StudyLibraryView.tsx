"use client";

import type { RoomClockStateResponse } from "@ist-os/contracts";
import { BookOpen, Clock, MicOff, Volume2 } from "lucide-react";
import { useEffect, useState } from "react";
import type * as Y from "yjs";
import { useUpdateRoomClockMutation } from "../../lib/queries";
import { NeoCard } from "../primitives/NeoCard";
import { TelemetryNumber } from "../primitives/TelemetryNumber";

export function StudyLibraryView({
  roomId,
  ydoc,
  initialClock,
}: {
  roomId: string;
  ydoc: Y.Doc;
  initialClock: RoomClockStateResponse;
}) {
  const updateClockMut = useUpdateRoomClockMutation(roomId);
  const yNotes = ydoc.getText("study-notes");

  const [notes, setNotes] = useState("");
  const [phase, setPhase] = useState<"FOCUS_25" | "FOCUS_50">("FOCUS_25");
  const [ambientLofi, setAmbientLofi] = useState(false);
  const [remainingSec, setRemainingSec] = useState(25 * 60);

  useEffect(() => {
    const sync = () => setNotes(yNotes.toString());
    sync();
    yNotes.observe(sync);
    return () => yNotes.unobserve(sync);
  }, [yNotes]);

  useEffect(() => {
    const totalSec = Math.floor(
      (initialClock.pomodoro_duration_ms ?? 25 * 60 * 1000) / 1000
    );
    const startedMs = initialClock.started_at_ms ?? 0;
    if (initialClock.state !== "PLAYING" || startedMs <= 0) {
      setRemainingSec(totalSec);
      return;
    }
    const timer = window.setInterval(() => {
      const elapsedSec = Math.floor((Date.now() - startedMs) / 1000);
      setRemainingSec(Math.max(0, totalSec - elapsedSec));
    }, 500);
    return () => window.clearInterval(timer);
  }, [initialClock]);

  const mm = String(Math.floor(remainingSec / 60)).padStart(2, "0");
  const ss = String(remainingSec % 60).padStart(2, "0");

  return (
    <div className="grid grid-cols-1 lg:grid-cols-2 gap-4" data-testid="room-view-STUDY_LIBRARY">
      <NeoCard accent="warn" className="space-y-4">
        <div className="flex items-center justify-between gap-2">
          <h3 className="text-sm font-semibold flex items-center gap-2">
            <Clock className="h-4 w-4 text-warn" aria-hidden="true" />
            Study Library — Synced Pomodoro
          </h3>
          <span
            data-testid="study-mic-muted-badge"
            className="font-mono text-[11px] border border-crisp bg-subtle px-2 py-0.5 text-muted flex items-center gap-1"
          >
            <MicOff className="h-3 w-3" aria-hidden="true" />
            MIC HARD-MUTED
          </span>
        </div>

        <div className="border border-crisp bg-canvas p-5 text-center space-y-2">
          <p className="font-mono text-xs text-muted">{phase}</p>
          <TelemetryNumber
            data-testid="study-pomodoro-timer"
            value={`${mm}:${ss}`}
            tone="warn"
            className="text-4xl font-semibold"
          />
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => {
              setPhase("FOCUS_25");
              updateClockMut.mutate({
                state: "PLAYING",
                pomodoro_phase: "FOCUS_25",
                pomodoro_duration_ms: 25 * 60 * 1000,
              });
            }}
            className="border border-warn bg-warn/15 px-3 py-1.5 text-xs font-mono text-warn"
          >
            START 25/5 POMODORO
          </button>
          <button
            type="button"
            onClick={() => {
              setPhase("FOCUS_50");
              updateClockMut.mutate({
                state: "PLAYING",
                pomodoro_phase: "FOCUS_50",
                pomodoro_duration_ms: 50 * 60 * 1000,
              });
            }}
            className="border border-crisp bg-subtle px-3 py-1.5 text-xs font-mono hover:border-warn"
          >
            START 50/10 DEEP WORK
          </button>
          <button
            type="button"
            onClick={() => setAmbientLofi((v) => !v)}
            className="flex items-center gap-1 border border-crisp bg-canvas px-3 py-1.5 text-xs font-mono"
          >
            <Volume2 className="h-3.5 w-3.5" aria-hidden="true" />
            {ambientLofi ? "LO-FI ON" : "AMBIENT LO-FI"}
          </button>
        </div>
      </NeoCard>

      <NeoCard className="space-y-3">
        <h3 className="text-sm font-semibold flex items-center gap-2">
          <BookOpen className="h-4 w-4 text-signal" aria-hidden="true" />
          Shared Yjs Formula &amp; Cheatsheet Notes
        </h3>
        <textarea
          rows={10}
          value={notes}
          onChange={(e) => {
            const next = e.target.value;
            ydoc.transact(() => {
              yNotes.delete(0, yNotes.length);
              yNotes.insert(0, next);
            });
          }}
          data-testid="study-notes-textarea"
          aria-label="Shared Study Formula Notes"
          placeholder="Write LaTeX / Markdown notes synced via Hocuspocus 4.9.0..."
          className="w-full border border-crisp bg-canvas p-3 text-xs font-mono text-ink"
        />
      </NeoCard>
    </div>
  );
}
