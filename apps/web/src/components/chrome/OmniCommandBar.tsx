"use client";

import type {
  CopilotExecuteResponse,
  CopilotPlanResponse,
  RoleTier,
} from "@ist-os/contracts";
import { Command } from "cmdk";
import { AlertTriangle, CheckCircle2, ShieldAlert, Sparkles, XCircle } from "lucide-react";
import { usePathname, useRouter } from "next/navigation";
import { useEffect, useLayoutEffect, useRef, useState } from "react";
import {
  getAuthorizedRooms,
  useCopilotExecuteMutation,
  useCopilotPlanMutation,
  useUpdatePreferencesMutation,
} from "../../lib/queries";
import { useSpatialStore } from "../../stores/spatialStore";

interface StarterChip {
  label: string;
  query: string;
}

function getStarterChipsForRole(role: RoleTier | undefined): readonly StarterChip[] {
  if (role === "FACULTY" || role === "CAMPUS_OPS" || role === "HOD_DEAN") {
    return [
      { label: "Find free venues", query: "Find free venues" },
      {
        label: "Book AUDI-A tomorrow 2pm",
        query: "Book AUDI-A tomorrow 2pm for Systems Seminar",
      },
      {
        label: "Raise P1 projector ticket in AUDI-A",
        query: "Raise a P1 critical projector ticket in AUDI-A",
      },
      {
        label: "Minimum attendance ordinance?",
        query: "What is the minimum attendance ordinance?",
      },
    ];
  }
  if (role === "CR_LEAD") {
    return [
      {
        label: "Minimum attendance ordinance?",
        query: "What is the minimum attendance ordinance?",
      },
      { label: "Check my safe-bunk margin", query: "Check my safe-bunk margin" },
      { label: "Find free venues", query: "Find free venues" },
      {
        label: "Raise P1 projector ticket in AUDI-A",
        query: "Raise a P1 critical projector ticket in AUDI-A",
      },
    ];
  }
  return [
    {
      label: "Minimum attendance ordinance?",
      query: "What is the minimum attendance ordinance?",
    },
    { label: "Check my safe-bunk margin", query: "Check my safe-bunk margin" },
    {
      label: "Raise P1 projector ticket in AUDI-A",
      query: "Raise a P1 critical projector ticket in AUDI-A",
    },
    { label: "What can AI do?", query: "What can AI do?" },
  ];
}

function extractProblemDetail(err: unknown): { code: string; detail: string } {
  if (typeof err === "object" && err !== null) {
    const rec = err as Record<string, unknown>;
    const body =
      typeof rec.error === "object" && rec.error !== null
        ? (rec.error as Record<string, unknown>)
        : rec;
    const code = typeof body.code === "string" ? body.code : "AI_REQUEST_FAILED";
    const detail =
      typeof body.detail === "string"
        ? body.detail
        : err instanceof Error
          ? err.message
          : "Copilot request blocked or failed.";
    return { code, detail };
  }
  return { code: "AI_REQUEST_FAILED", detail: "Copilot request failed." };
}

export function OmniCommandBar({
  role,
  activeJitScopes = [],
}: {
  role: RoleTier | undefined;
  activeJitScopes?: readonly string[];
}) {
  const router = useRouter();
  const pathname = usePathname();
  const dialogRef = useRef<HTMLDialogElement | null>(null);

  const cmdkOpen = useSpatialStore((s) => s.cmdkOpen);
  const setCmdkOpen = useSpatialStore((s) => s.setCmdkOpen);
  const activeLens = useSpatialStore((s) => s.activeLens);
  const setActiveLens = useSpatialStore((s) => s.setActiveLens);
  const setAnonModalOpen = useSpatialStore((s) => s.setAnonModalOpen);
  const setTheme = useSpatialStore((s) => s.setTheme);
  const theme = useSpatialStore((s) => s.theme);

  const [query, setQuery] = useState("");
  const [planResult, setPlanResult] = useState<CopilotPlanResponse | null>(null);
  const [executeReceipt, setExecuteReceipt] = useState<CopilotExecuteResponse | null>(null);
  const [aiError, setAiError] = useState<{ code: string; detail: string } | null>(null);

  const prefMutation = useUpdatePreferencesMutation();
  const copilotPlan = useCopilotPlanMutation();
  const copilotExecute = useCopilotExecuteMutation();
  const allowedRooms = getAuthorizedRooms(role, activeJitScopes);

  useEffect(() => {
    const onKeyDown = (event: KeyboardEvent) => {
      if ((event.metaKey || event.ctrlKey) && event.key.toLowerCase() === "k") {
        event.preventDefault();
        const t0 = performance.now();
        const nextOpen = !useSpatialStore.getState().cmdkOpen;
        setCmdkOpen(nextOpen);
        if (nextOpen) {
          requestAnimationFrame(() => {
            (
              window as unknown as { __istCmdkOpenMs?: number }
            ).__istCmdkOpenMs = performance.now() - t0;
          });
        }
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [setCmdkOpen]);

  useLayoutEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;
    if (cmdkOpen && !dialog.open) {
      dialog.showModal();
    }
  }, [cmdkOpen]);

  // Light-dismiss fallback for browsers without HTMLDialogElement.closedBy
  useEffect(() => {
    if (!cmdkOpen) return;
    const dialog = dialogRef.current;
    if (!dialog || "closedBy" in HTMLDialogElement.prototype) return;

    const outside = (e: PointerEvent) => {
      const rect = dialog.getBoundingClientRect();
      return (
        e.clientX < rect.left ||
        e.clientX > rect.right ||
        e.clientY < rect.top ||
        e.clientY > rect.bottom
      );
    };
    let pressedOutside = false;
    const onDown = (e: PointerEvent) => {
      pressedOutside = outside(e);
    };
    const onUp = (e: PointerEvent) => {
      if (pressedOutside && outside(e)) {
        setCmdkOpen(false);
      }
    };
    dialog.addEventListener("pointerdown", onDown);
    dialog.addEventListener("pointerup", onUp);
    return () => {
      dialog.removeEventListener("pointerdown", onDown);
      dialog.removeEventListener("pointerup", onUp);
    };
  }, [cmdkOpen, setCmdkOpen]);

  if (!cmdkOpen) {
    return null;
  }

  const closeBar = () => {
    setCmdkOpen(false);
    setQuery("");
    setPlanResult(null);
    setExecuteReceipt(null);
    setAiError(null);
  };

  const navigateAndClose = (href: string) => {
    closeBar();
    router.push(href);
  };

  const applyLens = (lens: "DEFAULT" | "EXAM_FOCUS" | "BUILDER") => {
    setActiveLens(lens);
    prefMutation.mutate({ active_lens: lens });
    closeBar();
  };

  const triggerCopilotPlan = async (promptText: string) => {
    const trimmed = promptText.trim();
    if (!trimmed) return;
    setAiError(null);
    setExecuteReceipt(null);
    setPlanResult(null);
    try {
      const res = await copilotPlan.mutateAsync({
        query: trimmed,
        context_room: pathname,
        active_lens: activeLens,
      });
      setPlanResult(res);
    } catch (err) {
      setAiError(extractProblemDetail(err));
    }
  };

  const handleConfirmDecision = async (confirm: boolean) => {
    const proposalId = planResult?.proposed_action?.proposal_id;
    if (!proposalId) return;
    setAiError(null);
    try {
      const res = await copilotExecute.mutateAsync({
        proposal_id: proposalId,
        confirm,
      });
      setExecuteReceipt(res);
      setPlanResult(null);
    } catch (err) {
      setAiError(extractProblemDetail(err));
    }
  };

  const trimmedQuery = query.trim();
  const hasAiPanelOpen = Boolean(aiError || planResult || executeReceipt);
  const starterChips = getStarterChipsForRole(role);
  const showStarterChips =
    trimmedQuery.length === 0 && !hasAiPanelOpen;

  return (
    <dialog
      ref={dialogRef}
      aria-label="Omni Command Bar"
      data-testid="omni-command-bar"
      {...({ closedby: "any" } as Record<string, string>)}
      onCancel={(e) => {
        e.preventDefault();
        closeBar();
      }}
      onClose={() => closeBar()}
      className="m-auto mt-[10vh] w-full max-w-2xl border border-crisp bg-elevated text-ink p-0 overflow-hidden"
    >
      <Command
        label="IST OS Omni-Command Bar"
        shouldFilter={true}
        className="w-full"
      >
        <div className="flex items-center border-b border-crisp px-4 gap-2">
          <span className="font-mono text-xs text-signal">⌘K</span>
          <Command.Input
            autoFocus
            value={query}
            onValueChange={(val) => {
              setQuery(val);
              if (aiError) setAiError(null);
            }}
            onKeyDown={(e) => {
              if (
                e.key === "Enter" &&
                (e.metaKey || e.ctrlKey || (trimmedQuery.includes(" ") && trimmedQuery.length >= 6))
              ) {
                e.preventDefault();
                void triggerCopilotPlan(trimmedQuery);
              }
            }}
            data-testid="cmdk-input"
            placeholder="Jump to room, run /od /lens /anon, or ask ⌘K AI Copilot..."
            className="w-full bg-transparent py-3.5 text-sm text-ink placeholder:text-muted focus:outline-none"
          />
          {trimmedQuery.length >= 2 ? (
            <button
              type="button"
              data-testid="cmdk-ask-ai-btn"
              disabled={copilotPlan.isPending}
              onClick={() => void triggerCopilotPlan(trimmedQuery)}
              className="shrink-0 font-mono text-[11px] border border-signal/60 bg-signal/15 text-signal px-2.5 py-1 hover:bg-signal/25 disabled:opacity-50 flex items-center gap-1"
            >
              <Sparkles className="h-3 w-3" aria-hidden="true" />
              {copilotPlan.isPending ? "PLANNING..." : "ASK AI"}
            </button>
          ) : null}
          <button
            type="button"
            onClick={closeBar}
            className="font-mono text-[11px] text-muted border border-crisp px-2 py-0.5 hover:text-ink"
          >
            ESC
          </button>
        </div>

        {/* Live AI Safety Block / HITL ProposedActionCard / Read Telemetry */}
        <div aria-live="polite" className="px-3 pt-2 empty:hidden space-y-2">
          {showStarterChips ? (
            <div
              data-testid="cmdk-starter-chips"
              className="border border-crisp bg-canvas px-3 py-2 space-y-1.5"
            >
              <div className="flex flex-wrap items-center gap-1.5">
                {starterChips.map((chip) => (
                  <button
                    key={chip.label}
                    type="button"
                    data-testid="cmdk-starter-chip"
                    disabled={copilotPlan.isPending}
                    onClick={() => {
                      setQuery(chip.query);
                      void triggerCopilotPlan(chip.query);
                    }}
                    className="border border-crisp bg-subtle px-2.5 py-1 text-[11px] font-mono text-ink hover:border-signal hover:text-signal transition-colors disabled:opacity-50"
                  >
                    {chip.label}
                  </button>
                ))}
              </div>
              <p
                data-testid="cmdk-helper-hint"
                className="font-mono text-[10px] text-muted"
              >
                Tip: Try a starter chip or type &quot;help&quot; to see Copilot actions for your role.
              </p>
            </div>
          ) : null}

          {aiError ? (
            <div
              role="alert"
              data-testid="cmdk-safety-blocked"
              className="border border-critical/70 bg-critical/10 px-3 py-2.5 text-xs space-y-1"
            >
              <div className="flex items-center gap-2 font-mono text-critical font-semibold">
                <ShieldAlert className="h-4 w-4 shrink-0" aria-hidden="true" />
                <span>{aiError.code}</span>
              </div>
              <p className="text-ink">{aiError.detail}</p>
            </div>
          ) : null}

          {planResult?.proposed_action ? (
            <div
              data-testid="cmdk-proposed-action-card"
              className="border border-warn/70 bg-canvas p-3 space-y-3"
            >
              <div className="flex items-start justify-between gap-2">
                <div>
                  <p className="font-mono text-[10px] uppercase tracking-wider text-warn">
                    HITL_CONFIRMATION_REQUIRED // {planResult.proposed_action.action_type}
                  </p>
                  <h2 className="text-sm font-semibold text-ink">
                    {planResult.proposed_action.title}
                  </h2>
                </div>
                <span className="font-mono text-[10px] border border-crisp px-2 py-0.5 text-muted">
                  {planResult.proposed_action.target_endpoint}
                </span>
              </div>
              <p className="text-xs text-muted">
                {planResult.proposed_action.summary}
              </p>
              <pre
                tabIndex={0}
                className="border border-crisp bg-elevated p-2 font-mono text-[11px] overflow-x-auto whitespace-pre-wrap break-words text-ink"
              >
                {JSON.stringify(planResult.proposed_action.tool_args, null, 2)}
              </pre>
              {planResult.proposed_action.warnings?.length ? (
                <ul className="space-y-1">
                  {planResult.proposed_action.warnings.map((w) => (
                    <li
                      key={w}
                      className="flex items-center gap-1.5 font-mono text-[11px] text-warn"
                    >
                      <AlertTriangle className="h-3 w-3 shrink-0" aria-hidden="true" />
                      <span>{w}</span>
                    </li>
                  ))}
                </ul>
              ) : null}
              <div className="flex items-center justify-end gap-2 pt-1">
                <button
                  type="button"
                  data-testid="cmdk-cancel-btn"
                  disabled={copilotExecute.isPending}
                  onClick={() => void handleConfirmDecision(false)}
                  className="border border-crisp bg-subtle px-3 py-1.5 text-xs font-mono text-muted hover:text-ink flex items-center gap-1"
                >
                  <XCircle className="h-3.5 w-3.5" aria-hidden="true" />
                  Cancel
                </button>
                <button
                  type="button"
                  data-testid="cmdk-confirm-btn"
                  disabled={copilotExecute.isPending}
                  onClick={() => void handleConfirmDecision(true)}
                  className="border border-signal/80 bg-signal/20 px-3 py-1.5 text-xs font-mono text-signal hover:bg-signal/30 flex items-center gap-1"
                >
                  <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />
                  {copilotExecute.isPending ? "EXECUTING..." : "Confirm & Execute"}
                </button>
              </div>
            </div>
          ) : null}

          {planResult?.read_result ? (
            <div
              data-testid="cmdk-read-result"
              className="border border-signal/60 bg-canvas p-3 space-y-2"
            >
              <div className="flex items-center justify-between gap-2">
                <h2 className="text-xs font-mono uppercase tracking-wider text-signal">
                  {planResult.read_result.title}
                </h2>
                <span className="font-mono text-[10px] text-muted">
                  {planResult.model_used} // {planResult.latency_ms}ms
                </span>
              </div>
              <p className="text-xs text-ink whitespace-pre-line">
                {planResult.read_result.answer_md}
              </p>
              {!planResult.read_result.grounded ? (
                <p
                  data-testid="cmdk-refusal-hint"
                  className="font-mono text-[10px] text-muted border-t border-crisp pt-1.5"
                >
                  Tip: Try a starter chip or type &quot;help&quot; to see allowed Copilot actions.
                </p>
              ) : null}
              {planResult.read_result.citations?.length ? (
                <div className="flex flex-wrap gap-1.5 pt-1">
                  {planResult.read_result.citations.map((c) => (
                    <span
                      key={c.embedding_id}
                      data-testid="cmdk-rag-citation"
                      className="font-mono text-[10px] border border-signal/50 bg-signal/10 px-2 py-0.5 text-signal"
                    >
                      [{c.ordinance_ref}]
                    </span>
                  ))}
                </div>
              ) : null}
            </div>
          ) : null}

          {executeReceipt ? (
            <div
              data-testid="cmdk-execute-receipt"
              className="border border-signal/70 bg-signal/10 px-3 py-2.5 text-xs space-y-1"
            >
              <div className="flex items-center gap-2 font-mono text-signal font-semibold">
                <CheckCircle2 className="h-4 w-4 shrink-0" aria-hidden="true" />
                <span>
                  {executeReceipt.status} // {executeReceipt.action_type}
                </span>
              </div>
              <p className="text-ink">{executeReceipt.result_summary}</p>
            </div>
          ) : null}
        </div>

        <Command.List
          className={
            hasAiPanelOpen
              ? "hidden"
              : "max-h-72 overflow-y-auto p-2 space-y-1"
          }
        >
          {!hasAiPanelOpen ? (
            <Command.Empty className="px-3 py-4 text-center text-xs font-mono text-muted">
              No matching local room — press Enter, click ASK AI, try a starter chip, or type &quot;help&quot;.
            </Command.Empty>
          ) : null}

          <Command.Group
            heading="Spatial Rooms"
            className="text-[11px] font-mono uppercase tracking-wider text-muted px-2 py-1"
          >
            {allowedRooms.includes("horizon") ? (
              <Command.Item
                value="my horizon schedule timetable"
                onSelect={() => navigateAndClose("/horizon")}
                className="px-3 py-2 text-sm cursor-pointer aria-selected:bg-subtle aria-selected:text-signal flex justify-between"
              >
                <span>01. My Horizon</span>
                <span className="font-mono text-xs text-muted">/horizon</span>
              </Command.Item>
            ) : null}
            {allowedRooms.includes("attendance") ? (
              <Command.Item
                value="attendance qr safe bunk simulator"
                onSelect={() => navigateAndClose("/attendance")}
                className="px-3 py-2 text-sm cursor-pointer aria-selected:bg-subtle aria-selected:text-signal flex justify-between"
              >
                <span>02. Attendance Studio</span>
                <span className="font-mono text-xs text-muted">/attendance</span>
              </Command.Item>
            ) : null}
            {allowedRooms.includes("arena") ? (
              <Command.Item
                value="arena studio events venue /book"
                onSelect={() => navigateAndClose("/arena")}
                className="px-3 py-2 text-sm cursor-pointer aria-selected:bg-subtle aria-selected:text-signal flex justify-between"
              >
                <span>03. Arena Studio (/book)</span>
                <span className="font-mono text-xs text-muted">/arena</span>
              </Command.Item>
            ) : null}
            {allowedRooms.includes("ops") ? (
              <Command.Item
                value="ops radar sla tickets /ticket"
                onSelect={() => navigateAndClose("/ops")}
                className="px-3 py-2 text-sm cursor-pointer aria-selected:bg-subtle aria-selected:text-signal flex justify-between"
              >
                <span>04. Ops Radar (/ticket)</span>
                <span className="font-mono text-xs text-muted">/ops</span>
              </Command.Item>
            ) : null}
            {allowedRooms.includes("ecosystem") ? (
              <Command.Item
                value="forge pulse live rooms ecosystem build karaoke gaming study"
                onSelect={() => navigateAndClose("/ecosystem")}
                className="px-3 py-2 text-sm cursor-pointer aria-selected:bg-subtle aria-selected:text-signal flex justify-between"
              >
                <span>05. Forge, Pulse &amp; Live Rooms</span>
                <span className="font-mono text-xs text-muted">/ecosystem</span>
              </Command.Item>
            ) : null}
          </Command.Group>

          <Command.Group
            heading="Deterministic Slash Commands"
            className="text-[11px] font-mono uppercase tracking-wider text-muted px-2 py-1"
          >
            <Command.Item
              value="/od exemption medical"
              onSelect={() => navigateAndClose("/attendance?tab=exemption")}
              className="px-3 py-2 text-sm cursor-pointer aria-selected:bg-subtle aria-selected:text-signal flex justify-between"
            >
              <span>/od — File Event OD or Medical Exemption</span>
              <span className="font-mono text-xs text-muted">ATTENDANCE</span>
            </Command.Item>
            <Command.Item
              value="/lens default"
              onSelect={() => applyLens("DEFAULT")}
              className="px-3 py-2 text-sm cursor-pointer aria-selected:bg-subtle aria-selected:text-signal flex justify-between"
            >
              <span>/lens default — Balanced Spatial Surface</span>
              <span className="font-mono text-xs text-muted">LENS</span>
            </Command.Item>
            <Command.Item
              value="/lens exam"
              onSelect={() => applyLens("EXAM_FOCUS")}
              className="px-3 py-2 text-sm cursor-pointer aria-selected:bg-subtle aria-selected:text-signal flex justify-between"
            >
              <span>/lens exam — Suppress Social &amp; Focus Exams</span>
              <span className="font-mono text-xs text-muted">LENS</span>
            </Command.Item>
            <Command.Item
              value="/lens builder"
              onSelect={() => applyLens("BUILDER")}
              className="px-3 py-2 text-sm cursor-pointer aria-selected:bg-subtle aria-selected:text-signal flex justify-between"
            >
              <span>/lens builder — Builder &amp; Innovation Mode</span>
              <span className="font-mono text-xs text-muted">LENS</span>
            </Command.Item>
            <Command.Item
              value="/anon pulse whistleblower blind"
              onSelect={() => {
                closeBar();
                setAnonModalOpen(true);
              }}
              className="px-3 py-2 text-sm cursor-pointer aria-selected:bg-subtle aria-selected:text-warn flex justify-between"
            >
              <span>/anon — Air-Gapped Anonymous Pulse (RSABSSA)</span>
              <span className="font-mono text-xs text-warn">AIR-GAPPED</span>
            </Command.Item>
            <Command.Item
              value="toggle theme obsidian alabaster light dark"
              onSelect={() => {
                const next = theme === "dark" ? "light" : "dark";
                setTheme(next);
                prefMutation.mutate({ ui_preferences: { theme: next } });
                closeBar();
              }}
              className="px-3 py-2 text-sm cursor-pointer aria-selected:bg-subtle aria-selected:text-signal flex justify-between"
            >
              <span>Switch Theme ({theme === "dark" ? "Alabaster Light" : "Obsidian Dark"})</span>
              <span className="font-mono text-xs text-muted">THEME</span>
            </Command.Item>
          </Command.Group>
        </Command.List>
      </Command>
    </dialog>
  );
}
