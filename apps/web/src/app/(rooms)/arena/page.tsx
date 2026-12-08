"use client";

import {
  createEventRouteApiV1ArenaEventsPost,
  decideApprovalRouteApiV1ArenaApprovalsNodeIdDecidePost,
  issueEventPassRouteApiV1ArenaEventsEventIdPassesPost,
  type CreateEventRequest,
} from "@ist-os/contracts";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { CalendarClock, Check, GitBranch, Ticket, X } from "lucide-react";
import { useEffect, useState } from "react";
import { NeoCard } from "../../../components/primitives/NeoCard";
import { apiClient } from "../../../lib/apiClient";
import {
  useEventsQuery,
  useUserProfile,
  useVenuesQuery,
} from "../../../lib/queries";
import { useSpatialStore } from "../../../stores/spatialStore";

interface SuggestedSlot {
  start: string;
  end: string;
}

const SCOPES: readonly CreateEventRequest["scope"][] = [
  "CLUB_MEETUP",
  "HACKATHON",
  "ACADEMIC_SEMINAR",
  "FLAGSHIP_FEST",
  "CROSS_CAMPUS",
];

function toDatetimeLocalValue(d: Date): string {
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

export default function ArenaStudioPage() {
  const queryClient = useQueryClient();
  const profile = useUserProfile().data;
  const setRadialAnchorXY = useSpatialStore((s) => s.setRadialAnchorXY);

  const venuesQuery = useVenuesQuery(Boolean(profile));
  const eventsQuery = useEventsQuery(Boolean(profile));

  const [title, setTitle] = useState("Systems Builders Meetup");
  const [scope, setScope] = useState<CreateEventRequest["scope"]>("CLUB_MEETUP");
  const [venueId, setVenueId] = useState("");
  const [eventStart, setEventStart] = useState(() => {
    const d = new Date();
    d.setDate(d.getDate() + 1);
    d.setHours(10, 0, 0, 0);
    return toDatetimeLocalValue(d);
  });
  const [eventEnd, setEventEnd] = useState(() => {
    const d = new Date();
    d.setDate(d.getDate() + 1);
    d.setHours(12, 0, 0, 0);
    return toDatetimeLocalValue(d);
  });
  const [budgetInr, setBudgetInr] = useState("2500");
  const [conflictSuggestions, setConflictSuggestions] = useState<
    SuggestedSlot[]
  >([]);
  const [bookingError, setBookingError] = useState<string | null>(null);
  const [bookingSuccess, setBookingSuccess] = useState<string | null>(null);
  const [mintedPass, setMintedPass] = useState<string | null>(null);

  useEffect(() => {
    const first = venuesQuery.data?.venues?.[0];
    if (!venueId && first) setVenueId(first.venue_id);
  }, [venuesQuery.data, venueId]);

  const canCreateEvent =
    profile?.role === "CR_LEAD" ||
    profile?.role === "FACULTY" ||
    profile?.role === "CAMPUS_OPS" ||
    profile?.role === "HOD_DEAN";

  const createEventMutation = useMutation({
    mutationFn: async () => {
      setBookingError(null);
      setBookingSuccess(null);
      setConflictSuggestions([]);

      const res = await createEventRouteApiV1ArenaEventsPost({
        client: apiClient,
        body: {
          title: title.trim(),
          scope,
          venue_id: venueId,
          event_start: new Date(eventStart).toISOString(),
          event_end: new Date(eventEnd).toISOString(),
          is_od_eligible: true,
          budget_inr: Number(budgetInr) || 0,
        },
        throwOnError: false,
      });

      if (!res.response.ok) {
        const errPayload = res.error as {
          code?: string;
          detail?: string;
          meta?: { suggested_slots?: SuggestedSlot[] };
        };
        if (
          res.response.status === 409 &&
          errPayload?.code === "VENUE_SLOT_CONFLICT"
        ) {
          setConflictSuggestions(errPayload.meta?.suggested_slots ?? []);
        }
        throw new Error(
          errPayload?.detail ?? `Booking failed (${res.response.status})`
        );
      }
      return res.data;
    },
    onSuccess: (data) => {
      if (data) {
        setBookingSuccess(
          `Booked ${data.event_id} (${data.booking_status}) // Workflow ${data.workflow_id}`
        );
      }
      void queryClient.invalidateQueries({ queryKey: ["arena", "events"] });
    },
    onError: (err) => {
      setBookingError(err instanceof Error ? err.message : "Booking failed.");
    },
  });

  const decideMutation = useMutation({
    mutationFn: async (params: {
      nodeId: string;
      decision: "APPROVED" | "REJECTED";
    }) => {
      const res = await decideApprovalRouteApiV1ArenaApprovalsNodeIdDecidePost({
        client: apiClient,
        path: { node_id: params.nodeId },
        body: { decision: params.decision },
        throwOnError: true,
      });
      return res.data;
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["arena", "events"] });
    },
  });

  const passMutation = useMutation({
    mutationFn: async (eventId: string) => {
      const res = await issueEventPassRouteApiV1ArenaEventsEventIdPassesPost({
        client: apiClient,
        path: { event_id: eventId },
        body: {},
        throwOnError: true,
      });
      return res.data;
    },
    onSuccess: (data) => {
      setMintedPass(`Pass ${data.pass_id} // Code: ${data.pass_code}`);
    },
  });

  return (
    <div className="w-full space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4 border-b border-crisp pb-4">
        <div>
          <p className="font-mono text-xs uppercase tracking-widest text-muted">
            03 // ARENA STUDIO
          </p>
          <h1 className="text-2xl font-semibold tracking-tight">
            Atomic GiST Venue Booking &amp; Parallel Approval DAGs
          </h1>
        </div>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
        <NeoCard className="space-y-4">
          <h2 className="text-sm font-semibold flex items-center gap-2">
            <CalendarClock className="h-4 w-4 text-signal" aria-hidden="true" />
            Book Venue &amp; Launch Approval DAG
          </h2>

          {!canCreateEvent ? (
            <p className="text-xs font-mono text-muted">
              Event creation requires CR_LEAD, FACULTY, CAMPUS_OPS, or HOD_DEAN
              role. You can inspect live events and mint passes for approved
              events.
            </p>
          ) : (
            <form
              onSubmit={(e) => {
                e.preventDefault();
                createEventMutation.mutate();
              }}
              className="space-y-3"
            >
              <div className="space-y-1">
                <label
                  htmlFor="arena-title"
                  className="font-mono text-[11px] text-muted block"
                >
                  Event Title
                </label>
                <input
                  id="arena-title"
                  data-testid="arena-title-input"
                  type="text"
                  required
                  minLength={3}
                  value={title}
                  onChange={(e) => setTitle(e.target.value)}
                  className="w-full border border-crisp bg-canvas px-3 py-2 text-xs"
                />
              </div>

              <div className="grid grid-cols-2 gap-2">
                <div className="space-y-1">
                  <label
                    htmlFor="arena-scope"
                    className="font-mono text-[11px] text-muted block"
                  >
                    Scope
                  </label>
                  <select
                    id="arena-scope"
                    value={scope}
                    onChange={(e) =>
                      setScope(e.target.value as CreateEventRequest["scope"])
                    }
                    className="w-full border border-crisp bg-canvas px-2.5 py-2 text-xs"
                  >
                    {SCOPES.map((sc) => (
                      <option key={sc} value={sc}>
                        {sc}
                      </option>
                    ))}
                  </select>
                </div>

                <div className="space-y-1">
                  <label
                    htmlFor="arena-venue"
                    className="font-mono text-[11px] text-muted block"
                  >
                    Venue
                  </label>
                  <select
                    id="arena-venue"
                    data-testid="arena-venue-select"
                    value={venueId}
                    onChange={(e) => setVenueId(e.target.value)}
                    className="w-full border border-crisp bg-canvas px-2.5 py-2 text-xs"
                  >
                    {(venuesQuery.data?.venues ?? []).map((v) => (
                      <option key={v.venue_id} value={v.venue_id}>
                        {v.code} (cap {v.capacity})
                      </option>
                    ))}
                  </select>
                </div>
              </div>

              <div className="grid grid-cols-1 gap-2">
                <div className="space-y-1">
                  <label
                    htmlFor="arena-start"
                    className="font-mono text-[11px] text-muted block"
                  >
                    Start Time
                  </label>
                  <input
                    id="arena-start"
                    data-testid="arena-start-input"
                    type="datetime-local"
                    required
                    value={eventStart}
                    onChange={(e) => setEventStart(e.target.value)}
                    className="w-full border border-crisp bg-canvas px-2.5 py-2 text-xs font-mono"
                  />
                </div>
                <div className="space-y-1">
                  <label
                    htmlFor="arena-end"
                    className="font-mono text-[11px] text-muted block"
                  >
                    End Time
                  </label>
                  <input
                    id="arena-end"
                    data-testid="arena-end-input"
                    type="datetime-local"
                    required
                    value={eventEnd}
                    onChange={(e) => setEventEnd(e.target.value)}
                    className="w-full border border-crisp bg-canvas px-2.5 py-2 text-xs font-mono"
                  />
                </div>
              </div>

              <div className="space-y-1">
                <label
                  htmlFor="arena-budget"
                  className="font-mono text-[11px] text-muted block"
                >
                  Budget (INR)
                </label>
                <input
                  id="arena-budget"
                  type="number"
                  min={0}
                  value={budgetInr}
                  onChange={(e) => setBudgetInr(e.target.value)}
                  className="w-full border border-crisp bg-canvas px-2.5 py-2 text-xs font-mono"
                />
              </div>

              <button
                type="submit"
                disabled={createEventMutation.isPending || !venueId}
                data-testid="arena-submit-btn"
                className="w-full border border-signal/70 bg-signal/15 px-4 py-2 text-xs font-mono uppercase tracking-wider hover:bg-signal/25 transition-colors disabled:opacity-50"
              >
                {createEventMutation.isPending
                  ? "Acquiring GiST Lock..."
                  : "Acquire Venue Lock & Submit"}
              </button>
            </form>
          )}

          {bookingSuccess ? (
            <p
              data-testid="arena-booking-success"
              className="border border-signal/60 bg-signal/10 px-3 py-2 text-xs font-mono text-signal"
            >
              {bookingSuccess}
            </p>
          ) : null}

          {bookingError ? (
            <div
              role="alert"
              data-testid="arena-booking-error"
              className="border border-critical/60 bg-critical/10 p-3 space-y-2 text-xs"
            >
              <p className="font-mono text-critical">{bookingError}</p>
              {conflictSuggestions.length > 0 ? (
                <div
                  data-testid="arena-conflict-suggestions"
                  className="space-y-1.5 pt-1"
                >
                  <p className="font-mono text-[11px] text-warn">
                    VENUE_SLOT_CONFLICT — Nearest Open Slots:
                  </p>
                  {conflictSuggestions.map((slot, idx) => (
                    <button
                      key={`${slot.start}-${idx}`}
                      type="button"
                      data-testid={`arena-suggested-slot-${idx}`}
                      onClick={() => {
                        setEventStart(toDatetimeLocalValue(new Date(slot.start)));
                        setEventEnd(toDatetimeLocalValue(new Date(slot.end)));
                        setConflictSuggestions([]);
                        setBookingError(null);
                      }}
                      className="w-full text-left border border-warn/60 bg-canvas px-2.5 py-1.5 font-mono text-[11px] hover:border-signal"
                    >
                      Apply: {new Date(slot.start).toLocaleString()} →{" "}
                      {new Date(slot.end).toLocaleTimeString()}
                    </button>
                  ))}
                </div>
              ) : null}
            </div>
          ) : null}
        </NeoCard>

        <section className="lg:col-span-2 space-y-3">
          <div className="flex items-center justify-between">
            <h2 className="font-mono text-xs uppercase tracking-wider text-muted flex items-center gap-2">
              <GitBranch className="h-3.5 w-3.5" aria-hidden="true" />
              Active Events &amp; Parallel Approval DAGs
            </h2>
            {mintedPass ? (
              <span className="font-mono text-xs text-signal">
                {mintedPass}
              </span>
            ) : null}
          </div>

          <div className="space-y-3">
            {(eventsQuery.data?.events ?? []).length === 0 ? (
              <NeoCard>
                <p className="text-xs font-mono text-muted">
                  No Arena events scheduled yet in this campus tenant.
                </p>
              </NeoCard>
            ) : (
              (eventsQuery.data?.events ?? []).map((ev) => (
                <NeoCard
                  key={ev.event_id}
                  onContextMenu={(e) => {
                    e.preventDefault();
                    setRadialAnchorXY({
                      x: e.clientX,
                      y: e.clientY,
                      targetType: "event",
                      targetId: ev.event_id,
                      label: ev.title,
                    });
                  }}
                  accent={
                    ev.status === "APPROVED" || ev.status === "LIVE"
                      ? "signal"
                      : ev.status === "CANCELLED"
                        ? "critical"
                        : "warn"
                  }
                  className="space-y-3"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <div>
                      <h3 className="text-sm font-semibold">{ev.title}</h3>
                      <p className="font-mono text-xs text-muted">
                        {ev.venue_code ?? "UNASSIGNED"} //{" "}
                        {new Date(ev.event_start).toLocaleString()} –{" "}
                        {new Date(ev.event_end).toLocaleTimeString()}
                      </p>
                    </div>
                    <div className="flex items-center gap-2 font-mono text-[11px]">
                      <span className="border border-crisp bg-subtle px-2 py-0.5">
                        {ev.status}
                      </span>
                      {ev.booking_status ? (
                        <span className="border border-crisp bg-subtle px-2 py-0.5 text-muted">
                          BOOKING:{ev.booking_status}
                        </span>
                      ) : null}
                      {ev.status === "APPROVED" || ev.status === "LIVE" ? (
                        <button
                          type="button"
                          onClick={() => passMutation.mutate(ev.event_id)}
                          className="border border-signal/60 bg-signal/10 px-2 py-0.5 text-signal flex items-center gap-1"
                        >
                          <Ticket className="h-3 w-3" aria-hidden="true" />
                          Mint Pass
                        </button>
                      ) : null}
                    </div>
                  </div>

                  <div className="grid grid-cols-1 sm:grid-cols-2 md:grid-cols-3 gap-2 pt-2 border-t border-crisp">
                    {(ev.approval_nodes ?? []).map((node) => {
                      const canDecideNode =
                        profile?.role === node.approver_role ||
                        profile?.role === "HOD_DEAN" ||
                        profile?.role === "EXEC_MANAGEMENT";
                      return (
                        <div
                          key={node.node_id}
                          className="border border-crisp bg-canvas p-2.5 space-y-2 text-xs"
                        >
                          <div className="flex items-center justify-between">
                            <span className="font-medium">{node.stage_name}</span>
                            <span
                              className={`font-mono text-[10px] ${
                                node.decision === "APPROVED"
                                  ? "text-signal"
                                  : node.decision === "REJECTED"
                                    ? "text-critical"
                                    : "text-warn"
                              }`}
                            >
                              {node.decision}
                            </span>
                          </div>
                          <p className="font-mono text-[10px] text-muted">
                            ROLE: {node.approver_role}
                          </p>
                          {node.decision === "PENDING" ? (
                            canDecideNode ? (
                              <div className="flex gap-1.5">
                                <button
                                  type="button"
                                  onClick={() =>
                                    decideMutation.mutate({
                                      nodeId: node.node_id,
                                      decision: "APPROVED",
                                    })
                                  }
                                  className="flex-1 border border-signal/60 bg-signal/10 py-1 text-[10px] font-mono text-signal flex items-center justify-center gap-1"
                                >
                                  <Check className="h-3 w-3" aria-hidden="true" />
                                  Approve
                                </button>
                                <button
                                  type="button"
                                  onClick={() =>
                                    decideMutation.mutate({
                                      nodeId: node.node_id,
                                      decision: "REJECTED",
                                    })
                                  }
                                  className="flex-1 border border-critical/60 bg-critical/10 py-1 text-[10px] font-mono text-critical flex items-center justify-center gap-1"
                                >
                                  <X className="h-3 w-3" aria-hidden="true" />
                                  Reject
                                </button>
                              </div>
                            ) : (
                              <span
                                data-testid={`arena-node-readonly-${node.node_id}`}
                                className="inline-block border border-crisp bg-subtle px-2 py-0.5 text-[10px] font-mono text-muted"
                              >
                                Awaiting {node.approver_role}
                              </span>
                            )
                          ) : null}
                        </div>
                      );
                    })}
                  </div>
                </NeoCard>
              ))
            )}
          </div>
        </section>
      </div>
    </div>
  );
}
