"use client";

import {
  createTicketRouteApiV1OpsTicketsPost,
  resolveTicketRouteApiV1OpsTicketsTicketIdResolvePost,
  type CreateTicketRequest,
} from "@ist-os/contracts";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Activity, CheckCircle2, PlusCircle, Radio } from "lucide-react";
import { useEffect, useState } from "react";
import { NeoCard } from "../../../components/primitives/NeoCard";
import { TelemetryNumber } from "../../../components/primitives/TelemetryNumber";
import { apiClient } from "../../../lib/apiClient";
import {
  useRadarBriefsQuery,
  useTicketsQuery,
  useUserProfile,
} from "../../../lib/queries";
import { useOpsSlaRadarStream } from "../../../lib/realtime";
import { useSpatialStore } from "../../../stores/spatialStore";

const CATEGORIES: readonly CreateTicketRequest["category"][] = [
  "LAB_HARDWARE",
  "HOSTEL",
  "MESS",
  "NETWORK",
  "ACADEMIC",
];

const SEVERITIES: readonly CreateTicketRequest["severity"][] = [
  "P1_CRITICAL",
  "P2_HIGH",
  "P3_STANDARD",
];

function formatCountdown(dueIso: string, nowMs: number): {
  text: string;
  breached: boolean;
} {
  const diffSec = Math.floor((new Date(dueIso).getTime() - nowMs) / 1000);
  if (diffSec <= 0) {
    return { text: "BREACHED", breached: true };
  }
  const hrs = Math.floor(diffSec / 3600);
  const mins = Math.floor((diffSec % 3600) / 60);
  const secs = diffSec % 60;
  return {
    text: `${String(hrs).padStart(2, "0")}:${String(mins).padStart(2, "0")}:${String(secs).padStart(2, "0")}`,
    breached: false,
  };
}

export default function OpsRadarPage() {
  const queryClient = useQueryClient();
  const profile = useUserProfile().data;
  const setRadialAnchorXY = useSpatialStore((s) => s.setRadialAnchorXY);

  const isOpsRole =
    profile?.role === "CAMPUS_OPS" ||
    profile?.role === "HOD_DEAN" ||
    profile?.role === "EXEC_MANAGEMENT";
  const isExecBriefRole =
    profile?.role === "HOD_DEAN" || profile?.role === "EXEC_MANAGEMENT";

  const ticketsQuery = useTicketsQuery(Boolean(profile));
  const radarBriefsQuery = useRadarBriefsQuery(Boolean(isExecBriefRole));
  const { streamStatus, lastTickIso } = useOpsSlaRadarStream(Boolean(isOpsRole));

  const [nowMs, setNowMs] = useState(() => Date.now());
  const [category, setCategory] =
    useState<CreateTicketRequest["category"]>("LAB_HARDWARE");
  const [severity, setSeverity] =
    useState<CreateTicketRequest["severity"]>("P1_CRITICAL");
  const [title, setTitle] = useState("");
  const [description, setDescription] = useState("");

  useEffect(() => {
    const t = setInterval(() => setNowMs(Date.now()), 1000);
    return () => clearInterval(t);
  }, []);

  const createTicketMutation = useMutation({
    mutationFn: async () => {
      const res = await createTicketRouteApiV1OpsTicketsPost({
        client: apiClient,
        body: {
          category,
          severity,
          title: title.trim(),
          description: description.trim(),
        },
        throwOnError: true,
      });
      return res.data;
    },
    onSuccess: () => {
      setTitle("");
      setDescription("");
      void queryClient.invalidateQueries({ queryKey: ["ops", "tickets"] });
    },
  });

  const resolveTicketMutation = useMutation({
    mutationFn: async (ticketId: string) => {
      const res = await resolveTicketRouteApiV1OpsTicketsTicketIdResolvePost({
        client: apiClient,
        path: { ticket_id: ticketId },
        throwOnError: true,
      });
      return res.data;
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["ops", "tickets"] });
    },
  });

  const tickets = ticketsQuery.data?.tickets ?? [];

  return (
    <div className="w-full space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4 border-b border-crisp pb-4">
        <div>
          <p className="font-mono text-xs uppercase tracking-widest text-muted">
            04 // OPS RADAR &amp; SLA WATCHDOG
          </p>
          <h1 className="text-2xl font-semibold tracking-tight">
            Live SLA Countdown Radar (SSE)
          </h1>
        </div>
        {isOpsRole ? (
          <div className="flex items-center gap-3">
            <span
              data-testid="sse-radar-status"
              className={`font-mono text-xs border px-3 py-1.5 flex items-center gap-2 ${
                streamStatus === "connected"
                  ? "border-signal/60 text-signal bg-signal/10"
                  : "border-warn/60 text-warn bg-warn/10"
              }`}
            >
              <Radio className="h-3.5 w-3.5" aria-hidden="true" />
              SSE: {streamStatus.toUpperCase()}
            </span>
            {lastTickIso ? (
              <span className="font-mono text-[11px] text-muted">
                TICK: {new Date(lastTickIso).toLocaleTimeString()}
              </span>
            ) : null}
          </div>
        ) : null}
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        <NeoCard className="space-y-4">
          <h2 className="text-sm font-semibold flex items-center gap-2">
            <PlusCircle className="h-4 w-4 text-signal" aria-hidden="true" />
            Raise SLA Ticket
          </h2>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              createTicketMutation.mutate();
            }}
            className="space-y-3"
          >
            <div className="grid grid-cols-2 gap-2">
              <div className="space-y-1">
                <label
                  htmlFor="ops-cat"
                  className="font-mono text-[11px] text-muted block"
                >
                  Category
                </label>
                <select
                  id="ops-cat"
                  value={category}
                  onChange={(e) =>
                    setCategory(e.target.value as CreateTicketRequest["category"])
                  }
                  className="w-full border border-crisp bg-canvas px-2 py-2 text-xs"
                >
                  {CATEGORIES.map((c) => (
                    <option key={c} value={c}>
                      {c}
                    </option>
                  ))}
                </select>
              </div>
              <div className="space-y-1">
                <label
                  htmlFor="ops-sev"
                  className="font-mono text-[11px] text-muted block"
                >
                  Severity
                </label>
                <select
                  id="ops-sev"
                  value={severity}
                  onChange={(e) =>
                    setSeverity(e.target.value as CreateTicketRequest["severity"])
                  }
                  className="w-full border border-crisp bg-canvas px-2 py-2 text-xs"
                >
                  {SEVERITIES.map((s) => (
                    <option key={s} value={s}>
                      {s}
                    </option>
                  ))}
                </select>
              </div>
            </div>

            <div className="space-y-1">
              <label
                htmlFor="ops-title"
                className="font-mono text-[11px] text-muted block"
              >
                Title
              </label>
              <input
                id="ops-title"
                type="text"
                required
                minLength={3}
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                placeholder="Projector HDMI fault in AUDI-A"
                className="w-full border border-crisp bg-canvas px-3 py-2 text-xs"
              />
            </div>

            <div className="space-y-1">
              <label
                htmlFor="ops-desc"
                className="font-mono text-[11px] text-muted block"
              >
                Description
              </label>
              <textarea
                id="ops-desc"
                required
                minLength={5}
                rows={3}
                value={description}
                onChange={(e) => setDescription(e.target.value)}
                className="w-full border border-crisp bg-canvas px-3 py-2 text-xs"
              />
            </div>

            <button
              type="submit"
              disabled={createTicketMutation.isPending}
              className="w-full border border-signal/70 bg-signal/15 px-4 py-2 text-xs font-mono uppercase hover:bg-signal/25"
            >
              {createTicketMutation.isPending
                ? "Dispatching SLA Workflow..."
                : "Submit SLA Ticket"}
            </button>
          </form>
        </NeoCard>

        <section className="lg:col-span-2 space-y-3">
          <h2 className="font-mono text-xs uppercase tracking-wider text-muted flex items-center gap-2">
            <Activity className="h-3.5 w-3.5" aria-hidden="true" />
            {isOpsRole ? "Campus SLA Radar Queue" : "My Reported SLA Tickets"}
          </h2>

          <div className="space-y-2.5">
            {tickets.length === 0 ? (
              <NeoCard>
                <p className="text-xs font-mono text-muted">
                  Zero active SLA tickets in scope.
                </p>
              </NeoCard>
            ) : (
              tickets.map((t) => {
                const cd = formatCountdown(t.sla_due_at, nowMs);
                const resolved = t.status === "RESOLVED" || t.status === "CLOSED";
                return (
                  <NeoCard
                    key={t.ticket_id}
                    onContextMenu={(e) => {
                      e.preventDefault();
                      setRadialAnchorXY({
                        x: e.clientX,
                        y: e.clientY,
                        targetType: "ticket",
                        targetId: t.ticket_id,
                        label: t.title,
                      });
                    }}
                    accent={
                      resolved
                        ? "signal"
                        : cd.breached || t.escalation_level > 0
                          ? "critical"
                          : "warn"
                    }
                    className="flex flex-wrap items-center justify-between gap-4"
                  >
                    <div className="space-y-1">
                      <div className="flex items-center gap-2">
                        <span className="font-mono text-xs text-warn">
                          {t.severity}
                        </span>
                        <span className="text-sm font-medium">{t.title}</span>
                      </div>
                      <p className="font-mono text-[11px] text-muted">
                        {t.category} // STATUS: {t.status} // ESC_LVL:{" "}
                        {t.escalation_level}
                      </p>
                    </div>

                    <div className="flex items-center gap-3">
                      <TelemetryNumber
                        value={resolved ? "RESOLVED" : cd.text}
                        tone={
                          resolved
                            ? "signal"
                            : cd.breached
                              ? "critical"
                              : "warn"
                        }
                        className="text-base font-bold"
                      />
                      {isOpsRole && !resolved ? (
                        <button
                          type="button"
                          onClick={() =>
                            resolveTicketMutation.mutate(t.ticket_id)
                          }
                          className="border border-signal/60 bg-signal/10 px-2.5 py-1 text-xs font-mono text-signal flex items-center gap-1"
                        >
                          <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />
                          Resolve
                        </button>
                      ) : null}
                    </div>
                  </NeoCard>
                );
              })
            )}
          </div>
        </section>
      </div>

      {isExecBriefRole && (radarBriefsQuery.data?.briefs?.length ?? 0) > 0 ? (
        <NeoCard data-testid="radar-brief-card" accent="signal" className="space-y-3">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <h2 className="text-sm font-semibold">
              Nightly Predictive Radar — 3-Point Executive Action Brief
            </h2>
            <span className="font-mono text-[11px] text-muted">
              DPDP_MINORS_EXCLUDED:{" "}
              {radarBriefsQuery.data?.briefs?.[0]?.dpdp_minors_excluded ?? 0}
              {radarBriefsQuery.data?.briefs?.[0]?.exam_focus_suppressed
                ? " // EXAM_FOCUS_SUPPRESSED"
                : ""}
            </span>
          </div>
          <ul className="space-y-1.5 text-xs text-ink">
            {(radarBriefsQuery.data?.briefs?.[0]?.summary_points ?? []).map((pt) => (
              <li key={pt} className="border border-crisp bg-canvas px-3 py-2">
                {pt}
              </li>
            ))}
          </ul>
        </NeoCard>
      ) : null}
    </div>
  );
}
