"use client";

import { respondBroadcastRouteApiV1OpsBroadcastsBroadcastIdRespondPost } from "@ist-os/contracts";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import {
  BellOff,
  BookOpen,
  Calendar,
  CheckCircle2,
  Clock,
  Cpu,
  WifiOff,
} from "lucide-react";
import { useEffect, useState } from "react";
import { NeoCard } from "../../../components/primitives/NeoCard";
import { TelemetryNumber } from "../../../components/primitives/TelemetryNumber";
import { apiClient, getLastRefreshStatus } from "../../../lib/apiClient";
import {
  enqueueOfflineAction,
  flushOfflineQueue,
  readOfflineQueue,
} from "../../../lib/offlineQueue";
import {
  useAcademicCatalogQuery,
  useBroadcastsQuery,
  useSimulatorQuery,
  useTimetableQuery,
  useUserProfile,
} from "../../../lib/queries";
import { useSpatialStore } from "../../../stores/spatialStore";

export default function HorizonRoomPage() {
  const queryClient = useQueryClient();
  const activeLens = useSpatialStore((s) => s.activeLens);
  const setRadialAnchorXY = useSpatialStore((s) => s.setRadialAnchorXY);

  const profileQuery = useUserProfile();
  const profile = profileQuery.data;
  const isAuthed = Boolean(profile);

  const [isOnline, setIsOnline] = useState(true);
  const refreshNetworkOffline = getLastRefreshStatus() === 0;
  const profileNetworkError =
    profileQuery.isError &&
    !(
      typeof profileQuery.error === "object" &&
      profileQuery.error !== null &&
      "status" in profileQuery.error &&
      typeof (profileQuery.error as { status: unknown }).status === "number"
    );
  const canReadCached =
    isAuthed || !isOnline || refreshNetworkOffline || profileNetworkError;

  const timetableQuery = useTimetableQuery(canReadCached);
  const catalogQuery = useAcademicCatalogQuery(canReadCached);
  const simulatorQuery = useSimulatorQuery(profile?.role);
  const broadcastsQuery = useBroadcastsQuery(canReadCached);

  const [queuedIds, setQueuedIds] = useState<string[]>([]);
  const [pendingQueueCount, setPendingQueueCount] = useState(0);

  useEffect(() => {
    setIsOnline(typeof navigator !== "undefined" ? navigator.onLine : true);
    void readOfflineQueue().then((items) => {
      setPendingQueueCount(items.length);
      setQueuedIds(
        items
          .filter((i) => i.kind === "RESPOND_BROADCAST")
          .map((i) => i.broadcastId)
      );
    });

    const onOnline = () => {
      setIsOnline(true);
      void flushOfflineQueue().then(({ remaining }) => {
        setPendingQueueCount(remaining);
        if (remaining === 0) setQueuedIds([]);
        void queryClient.invalidateQueries({ queryKey: ["ops", "broadcasts"] });
      });
    };
    const onOffline = () => setIsOnline(false);

    window.addEventListener("online", onOnline);
    window.addEventListener("offline", onOffline);
    return () => {
      window.removeEventListener("online", onOnline);
      window.removeEventListener("offline", onOffline);
    };
  }, [queryClient]);

  const respondMutation = useMutation({
    networkMode: "always",
    mutationFn: async (params: { broadcastId: string; actionTaken: string }) => {
      const queueLocally = async () => {
        const updated = await enqueueOfflineAction({
          kind: "RESPOND_BROADCAST",
          broadcastId: params.broadcastId,
          actionTaken: params.actionTaken,
        });
        setPendingQueueCount(updated.length);
        setQueuedIds((prev) => [...prev, params.broadcastId]);
        return { offlineQueued: true };
      };

      if (!navigator.onLine) {
        return queueLocally();
      }
      try {
        await respondBroadcastRouteApiV1OpsBroadcastsBroadcastIdRespondPost({
          client: apiClient,
          path: { broadcast_id: params.broadcastId },
          body: { action_taken: params.actionTaken, payload: {} },
          throwOnError: true,
        });
        return { offlineQueued: false };
      } catch (err) {
        const hasHttpStatus =
          typeof err === "object" &&
          err !== null &&
          "status" in err &&
          typeof (err as { status: unknown }).status === "number";
        if (!hasHttpStatus) {
          return queueLocally();
        }
        throw err;
      }
    },
    onSuccess: (res) => {
      if (!res.offlineQueued) {
        void queryClient.invalidateQueries({ queryKey: ["ops", "broadcasts"] });
      }
    },
  });

  const handleSlotContextMenu = (
    e: React.MouseEvent,
    slotId: string,
    label: string
  ) => {
    e.preventDefault();
    setRadialAnchorXY({
      x: e.clientX,
      y: e.clientY,
      targetType: "slot",
      targetId: slotId,
      label,
    });
  };

  const entries = timetableQuery.data?.entries ?? [];
  const broadcasts = broadcastsQuery.data?.broadcasts ?? [];
  const courses = catalogQuery.data?.courses ?? [];
  const showBehavioralWidgets =
    profile && !profile.is_minor && profile.behavioral_profiling_enabled;

  return (
    <div className="w-full space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4 border-b border-crisp pb-4">
        <div>
          <p className="font-mono text-xs uppercase tracking-widest text-muted">
            01 // SPATIAL HORIZON
          </p>
          <h1 className="text-2xl font-semibold tracking-tight">
            {profile ? `${profile.full_name} — Horizon` : "My Horizon"}
          </h1>
        </div>

        <div className="flex items-center gap-3">
          {!isOnline || pendingQueueCount > 0 ? (
            <div
              data-testid="offline-queue-indicator"
              className="flex items-center gap-2 border border-warn/60 bg-warn/10 px-3 py-1.5 text-xs font-mono text-warn"
            >
              <WifiOff className="h-3.5 w-3.5" aria-hidden="true" />
              <span>
                {isOnline ? "SYNCING" : "OFFLINE"} // QUEUED:{" "}
                {pendingQueueCount}
              </span>
            </div>
          ) : null}

          {simulatorQuery.data ? (
            <NeoCard className="py-2 px-4 flex items-center gap-3">
              <span className="font-mono text-xs text-muted">AGGREGATE</span>
              <TelemetryNumber
                value={`${simulatorQuery.data.aggregate_pct}%`}
                tone={
                  Number(simulatorQuery.data.aggregate_pct) >= 75
                    ? "signal"
                    : "warn"
                }
                className="text-lg font-semibold"
              />
            </NeoCard>
          ) : null}
        </div>
      </div>

      {activeLens === "EXAM_FOCUS" ? (
        <section
          aria-label="Exam Focus Modules"
          data-testid="exam-focus-modules"
          className="grid grid-cols-1 md:grid-cols-2 gap-4"
        >
          <NeoCard accent="warn" className="space-y-3">
            <div className="flex items-center justify-between">
              <h2 className="text-sm font-semibold flex items-center gap-2">
                <BookOpen className="h-4 w-4 text-warn" aria-hidden="true" />
                Syllabus &amp; Threshold Tracker
              </h2>
              <span className="font-mono text-[11px] text-warn">EXAM_FOCUS</span>
            </div>
            <ul className="space-y-2 text-xs">
              {courses.length === 0 ? (
                <li className="text-muted font-mono">
                  No enrolled courses resolved for this campus.
                </li>
              ) : (
                courses.map((c) => (
                  <li
                    key={c.course_id}
                    className="flex items-center justify-between border border-crisp bg-subtle px-3 py-2"
                  >
                    <span>
                      <strong className="font-mono">{c.course_code}</strong> —{" "}
                      {c.title}
                    </span>
                    <TelemetryNumber
                      value={`${c.min_attendance ?? 75}%`}
                      unit="MIN"
                    />
                  </li>
                ))
              )}
            </ul>
          </NeoCard>

          <NeoCard accent="warn" className="space-y-3">
            <div className="flex items-center justify-between">
              <h2 className="text-sm font-semibold flex items-center gap-2">
                <Clock className="h-4 w-4 text-warn" aria-hidden="true" />
                Faculty Office-Hour Slots
              </h2>
              <span className="font-mono text-[11px] text-muted flex items-center gap-1">
                <BellOff className="h-3 w-3" aria-hidden="true" />
                Pulse Muted
              </span>
            </div>
            <p className="text-xs text-muted">
              Non-academic Pulse &amp; Gaming notifications are suppressed. Use
              right-click on any timetable slot below to raise an Academic
              ticket or claim OD.
            </p>
          </NeoCard>
        </section>
      ) : null}

      {activeLens === "BUILDER" ? (
        <NeoCard accent="signal" data-testid="builder-lens-panel">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-semibold flex items-center gap-2">
              <Cpu className="h-4 w-4 text-signal" aria-hidden="true" />
              Builder Mode Active
            </h2>
            <span className="font-mono text-xs text-signal">
              FORGE_READY // PHASE 4A PREVIEW
            </span>
          </div>
          <p className="mt-2 text-xs text-muted">
            Prioritizing Innovation Hub bookings, hackathon sprint deadlines,
            and technical courses.
          </p>
        </NeoCard>
      ) : null}

      {activeLens === "DEFAULT" && showBehavioralWidgets ? (
        <div
          data-testid="non-academic-pulse-toast"
          className="border border-crisp bg-subtle px-4 py-2.5 flex items-center justify-between text-xs"
        >
          <span className="font-mono text-muted">
            CAMPUS_PULSE // Non-academic guilds &amp; hackathon channels active
          </span>
          <span className="font-mono text-[11px] text-signal">DEFAULT_LENS</span>
        </div>
      ) : null}

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        <section className="lg:col-span-2 space-y-3">
          <h2 className="font-mono text-xs uppercase tracking-wider text-muted flex items-center gap-2">
            <Calendar className="h-3.5 w-3.5" aria-hidden="true" />
            Resolved 7-Day Timetable (Right-click slot for Radial Actions)
          </h2>
          <div className="space-y-2">
            {entries.length === 0 ? (
              <NeoCard>
                <p className="text-xs font-mono text-muted">
                  {timetableQuery.isLoading
                    ? "Resolving cohort & sub-batch timetable..."
                    : "No scheduled lecture/lab occurrences in the next 7 days."}
                </p>
              </NeoCard>
            ) : (
              entries.map((entry) => (
                <NeoCard
                  key={`${entry.occurrence_date}-${entry.slot_id}`}
                  onContextMenu={(e) =>
                    handleSlotContextMenu(e, entry.slot_id, entry.course_code)
                  }
                  accent={entry.has_venue_override ? "warn" : "none"}
                  className="flex flex-wrap items-center justify-between gap-4 cursor-context-menu"
                >
                  <div className="space-y-1">
                    <div className="flex items-center gap-2">
                      <span className="font-mono text-xs text-signal">
                        {entry.course_code}
                      </span>
                      <span className="text-sm font-medium">
                        {entry.course_title}
                      </span>
                      {entry.has_venue_override ? (
                        <span className="font-mono text-[10px] border border-warn/60 px-1.5 py-0.5 text-warn">
                          VENUE_OVERRIDE
                        </span>
                      ) : null}
                    </div>
                    <p className="font-mono text-xs text-muted">
                      {entry.occurrence_date} // {entry.start_time.slice(0, 5)}–
                      {entry.end_time.slice(0, 5)} // {entry.venue_code} //{" "}
                      {entry.slot_type} ({entry.batch_code})
                    </p>
                  </div>
                </NeoCard>
              ))
            )}
          </div>
        </section>

        <section className="space-y-3">
          <h2 className="font-mono text-xs uppercase tracking-wider text-muted">
            Actionable Broadcast Cards
          </h2>
          <div className="space-y-3">
            {broadcasts.length === 0 ? (
              <NeoCard>
                <p className="text-xs font-mono text-muted">
                  No active campus broadcasts.
                </p>
              </NeoCard>
            ) : (
              broadcasts.map((b) => {
                const isQueued = queuedIds.includes(b.broadcast_id);
                const responded = Boolean(b.my_action_taken);
                return (
                  <NeoCard
                    key={b.broadcast_id}
                    data-testid={`broadcast-card-${b.broadcast_id}`}
                    className="space-y-3"
                  >
                    <div className="flex items-start justify-between gap-2">
                      <h3 className="text-sm font-semibold">{b.title}</h3>
                      {responded ? (
                        <CheckCircle2
                          className="h-4 w-4 text-signal shrink-0"
                          aria-label="Acknowledged"
                        />
                      ) : null}
                    </div>
                    <p className="text-xs text-muted whitespace-pre-line">
                      {b.body_md}
                    </p>
                    <div className="flex items-center justify-between gap-2 pt-1">
                      <span className="font-mono text-[11px] text-muted">
                        RESPONSES: {b.response_count}
                      </span>
                      {isQueued ? (
                        <span
                          data-testid={`broadcast-queued-${b.broadcast_id}`}
                          className="font-mono text-[11px] text-warn border border-warn/50 px-2 py-1"
                        >
                          QUEUED_OFFLINE
                        </span>
                      ) : (
                        <button
                          type="button"
                          disabled={respondMutation.isPending}
                          data-testid={`broadcast-ack-${b.broadcast_id}`}
                          onClick={() =>
                            respondMutation.mutate({
                              broadcastId: b.broadcast_id,
                              actionTaken: "ACKNOWLEDGED",
                            })
                          }
                          className="border border-crisp bg-subtle px-3 py-1.5 text-xs font-mono hover:border-signal transition-colors"
                        >
                          {responded ? `ACK (${b.my_action_taken})` : "ACKNOWLEDGE"}
                        </button>
                      )}
                    </div>
                  </NeoCard>
                );
              })
            )}
          </div>
        </section>
      </div>
    </div>
  );
}
