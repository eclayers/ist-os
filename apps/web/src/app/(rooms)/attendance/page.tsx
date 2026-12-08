"use client";

import {
  attendanceExemptionRouteApiV1AttendanceExemptionsPost,
  attendanceOverrideRouteApiV1AttendanceSessionsSessionIdOverridePost,
  createAttendanceSessionRouteApiV1AttendanceSessionsPost,
  getAttendanceProjectorRouteApiV1AttendanceSessionsSessionIdProjectorGet,
  presignUploadRouteApiV1StoragePresignUploadPost,
  type CreateAttendanceSessionResponse,
  type PresignUploadRequest,
} from "@ist-os/contracts";
import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Check, Copy, QrCode, Radio, ShieldCheck, Sliders, Upload } from "lucide-react";
import QRCode from "qrcode";
import { useCallback, useEffect, useMemo, useState } from "react";
import { WebQrScannerCard } from "../../../components/attendance/WebQrScannerCard";
import { NeoCard } from "../../../components/primitives/NeoCard";
import { TelemetryNumber } from "../../../components/primitives/TelemetryNumber";
import { apiClient } from "../../../lib/apiClient";
import { uploadFileToPresignedUrl } from "../../../lib/presignedUpload";
import {
  useAcademicCatalogQuery,
  useAttendanceSessionsQuery,
  useBatchStudentsQuery,
  useOcrExtractMutation,
  useSimulatorQuery,
  useUserProfile,
  useVenuesQuery,
} from "../../../lib/queries";
import { useAttendanceLiveSocket } from "../../../lib/realtime";
import { base64ToBytes } from "../../../lib/rsabssa";
import { simulateCourseStanding } from "../../../lib/safeBunkMath";

async function computeWebCryptoQrHmac(
  secretB64: string,
  sessionId: string,
  slot: number
): Promise<string> {
  const rawBytes = base64ToBytes(secretB64);
  const keyBuf = new ArrayBuffer(rawBytes.length);
  new Uint8Array(keyBuf).set(rawBytes);
  const cryptoKey = await crypto.subtle.importKey(
    "raw",
    keyBuf,
    { name: "HMAC", hash: "SHA-256" },
    false,
    ["sign"]
  );
  const payload = new TextEncoder().encode(`${sessionId}:${slot}`);
  const sig = await crypto.subtle.sign("HMAC", cryptoKey, payload);
  return Array.from(new Uint8Array(sig))
    .map((b) => b.toString(16).padStart(2, "0"))
    .join("");
}

export default function AttendanceRoomPage() {
  const queryClient = useQueryClient();
  const profileQuery = useUserProfile();
  const profile = profileQuery.data;
  const isAuthed = Boolean(profile);

  const isFacultyOrHod =
    profile?.role === "FACULTY" || profile?.role === "HOD_DEAN";

  const catalogQuery = useAcademicCatalogQuery(isAuthed);
  const venuesQuery = useVenuesQuery(isAuthed);
  const sessionsQuery = useAttendanceSessionsQuery(isAuthed);
  const simulatorQuery = useSimulatorQuery(profile?.role);

  // Faculty live projector state
  const [selectedCourseId, setSelectedCourseId] = useState("");
  const [selectedBatchId, setSelectedBatchId] = useState("");
  const [selectedVenueId, setSelectedVenueId] = useState("");
  const [activeProjector, setActiveProjector] =
    useState<CreateAttendanceSessionResponse | null>(null);
  const [clockOffsetMs, setClockOffsetMs] = useState(0);
  const [qrState, setQrState] = useState<{
    slot: number;
    hmac: string;
    remainingSec: number;
    dataUrl: string;
    rawPayload: string;
  } | null>(null);
  const [copiedQr, setCopiedQr] = useState(false);
  const [liveCount, setLiveCount] = useState(0);
  const [recentScans, setRecentScans] = useState<string[]>([]);

  // Manual override state
  const [overrideStudentId, setOverrideStudentId] = useState("");
  const [manualOverrideUuidMode, setManualOverrideUuidMode] = useState(false);
  const [overrideReason, setOverrideReason] = useState(
    "Device battery depleted in lecture hall"
  );
  const [overrideMsg, setOverrideMsg] = useState<string | null>(null);
  const overrideBatchId = activeProjector?.batch_id ?? selectedBatchId;
  const batchStudentsQuery = useBatchStudentsQuery(
    overrideBatchId,
    isFacultyOrHod
  );

  // Student simulator sliders
  const [deltaAttend, setDeltaAttend] = useState(0);
  const [deltaSkip, setDeltaSkip] = useState(0);
  const [exemptionMsg, setExemptionMsg] = useState<string | null>(null);
  const [ocrExemptionId, setOcrExemptionId] = useState("");
  const [medicalFile, setMedicalFile] = useState<File | null>(null);
  const [medicalFromDate, setMedicalFromDate] = useState(() =>
    new Date().toISOString().slice(0, 10)
  );
  const [medicalToDate, setMedicalToDate] = useState(() =>
    new Date(Date.now() + 86_400_000).toISOString().slice(0, 10)
  );
  const [medicalUploadError, setMedicalUploadError] = useState<string | null>(
    null
  );
  const [medicalUploadStatus, setMedicalUploadStatus] = useState<string | null>(
    null
  );
  const ocrExtractMutation = useOcrExtractMutation();

  const resolveMedicalContentType = (
    file: File
  ): PresignUploadRequest["content_type"] | null => {
    const allowed: readonly PresignUploadRequest["content_type"][] = [
      "application/pdf",
      "image/jpeg",
      "image/png",
      "image/webp",
    ];
    if (
      allowed.includes(file.type as PresignUploadRequest["content_type"])
    ) {
      return file.type as PresignUploadRequest["content_type"];
    }
    const lower = file.name.toLowerCase();
    if (lower.endsWith(".pdf")) return "application/pdf";
    if (lower.endsWith(".jpg") || lower.endsWith(".jpeg")) return "image/jpeg";
    if (lower.endsWith(".png")) return "image/png";
    if (lower.endsWith(".webp")) return "image/webp";
    return null;
  };

  const medicalUploadMutation = useMutation({
    mutationFn: async () => {
      setMedicalUploadError(null);
      setMedicalUploadStatus(null);
      if (!medicalFile) {
        throw new Error("Select a medical certificate PDF or image first.");
      }
      const contentType = resolveMedicalContentType(medicalFile);
      if (!contentType) {
        throw new Error("Only PDF, JPEG, PNG, or WebP files are supported.");
      }

      const presignRes = await presignUploadRouteApiV1StoragePresignUploadPost({
        client: apiClient,
        body: {
          filename: medicalFile.name,
          content_type: contentType,
          purpose: "MEDICAL_CERT",
        },
        throwOnError: true,
      });

      await uploadFileToPresignedUrl(
        presignRes.data.upload_url,
        medicalFile,
        contentType
      );

      const startIso = new Date(`${medicalFromDate}T00:00:00.000Z`).toISOString();
      const endIso = new Date(`${medicalToDate}T23:59:59.000Z`).toISOString();
      const exemptionRes =
        await attendanceExemptionRouteApiV1AttendanceExemptionsPost({
          client: apiClient,
          body: {
            exemption_type: "MEDICAL_LEAVE",
            window_start: startIso,
            window_end: endIso,
            s3_object_key: presignRes.data.object_key,
          },
          throwOnError: true,
        });

      const createdId = exemptionRes.data.exemption_id;
      setOcrExemptionId(createdId);
      setMedicalUploadStatus(
        `Uploaded & created MEDICAL_LEAVE ${createdId}; running OCR...`
      );

      await ocrExtractMutation.mutateAsync({
        exemption_id: createdId,
        s3_object_key: presignRes.data.object_key,
      });
      setMedicalUploadStatus(
        `Exemption ${createdId} extracted (PENDING Dean adjudication).`
      );
    },
    onError: (err) => {
      setMedicalUploadError(
        err instanceof Error ? err.message : "Medical OCR upload failed."
      );
    },
  });

  useEffect(() => {
    const firstCourse = catalogQuery.data?.courses?.[0];
    const firstBatch = catalogQuery.data?.batches?.[0];
    const firstVenue = venuesQuery.data?.venues?.[0];
    if (!selectedCourseId && firstCourse) setSelectedCourseId(firstCourse.course_id);
    if (!selectedBatchId && firstBatch) setSelectedBatchId(firstBatch.batch_id);
    if (!selectedVenueId && firstVenue) setSelectedVenueId(firstVenue.venue_id);
  }, [
    catalogQuery.data,
    venuesQuery.data,
    selectedCourseId,
    selectedBatchId,
    selectedVenueId,
  ]);

  useEffect(() => {
    const students = batchStudentsQuery.data?.students ?? [];
    const firstStudent = students[0];
    if (
      !manualOverrideUuidMode &&
      firstStudent &&
      !students.some((s) => s.user_id === overrideStudentId)
    ) {
      setOverrideStudentId(firstStudent.user_id);
    }
  }, [batchStudentsQuery.data, manualOverrideUuidMode, overrideStudentId]);

  const handleWsEvent = useCallback(
    (ev: { channel?: string; source?: string }) => {
      setLiveCount((c) => c + 1);
      const tag = ev.channel ?? ev.source ?? "LIVE";
      setRecentScans((prev) => [
        `CHECKIN_ACCEPTED [${tag}] @ ${new Date().toLocaleTimeString()}`,
        ...prev.slice(0, 9),
      ]);
      void queryClient.invalidateQueries({ queryKey: ["attendance", "sessions"] });
    },
    [queryClient]
  );

  const { connected: wsConnected } = useAttendanceLiveSocket(
    activeProjector?.session_id ?? null,
    activeProjector?.ws_ticket ?? null,
    handleWsEvent
  );

  // 5-second rotating QR loop synchronized to server_now_epoch_ms
  useEffect(() => {
    if (!activeProjector) return;
    let cancelled = false;

    const refreshQr = async () => {
      const correctedNowMs = Date.now() + clockOffsetMs;
      const rotSec = activeProjector.qr_rotation_sec;
      const currentSlot = Math.floor(correctedNowMs / 1000 / rotSec);
      const elapsedInSlot = (correctedNowMs / 1000) % rotSec;
      const remainingSec = Math.max(0.1, rotSec - elapsedInSlot);

      const hmacHex = await computeWebCryptoQrHmac(
        activeProjector.hmac_secret_b64,
        activeProjector.session_id,
        currentSlot
      );
      const payloadStr = JSON.stringify({
        sid: activeProjector.session_id,
        slot: currentSlot,
        hmac: hmacHex,
      });
      const dataUrl = await QRCode.toDataURL(payloadStr, {
        width: 240,
        margin: 1,
        color: { dark: "#F5F5F7", light: "#121418" },
      });

      if (!cancelled) {
        setQrState({
          slot: currentSlot,
          hmac: hmacHex,
          remainingSec,
          dataUrl,
          rawPayload: payloadStr,
        });
      }
    };

    void refreshQr();
    const timer = setInterval(() => {
      void refreshQr();
    }, 500);

    return () => {
      cancelled = true;
      clearInterval(timer);
    };
  }, [activeProjector, clockOffsetMs]);

  const openSessionMutation = useMutation({
    mutationFn: async () => {
      const res = await createAttendanceSessionRouteApiV1AttendanceSessionsPost({
        client: apiClient,
        body: {
          course_id: selectedCourseId,
          batch_id: selectedBatchId,
          venue_id: selectedVenueId,
          qr_rotation_sec: 5,
          grace_window_min: 10,
        },
        throwOnError: true,
      });
      return res.data;
    },
    onSuccess: (data) => {
      setClockOffsetMs(data.server_now_epoch_ms - Date.now());
      setActiveProjector(data);
      setLiveCount(0);
      setRecentScans([]);
      void queryClient.invalidateQueries({ queryKey: ["attendance", "sessions"] });
    },
  });

  const resumeProjectorMutation = useMutation({
    mutationFn: async (sessionId: string) => {
      const res =
        await getAttendanceProjectorRouteApiV1AttendanceSessionsSessionIdProjectorGet(
          {
            client: apiClient,
            path: { session_id: sessionId },
            throwOnError: true,
          }
        );
      return res.data;
    },
    onSuccess: (data) => {
      setClockOffsetMs(data.server_now_epoch_ms - Date.now());
      setActiveProjector(data);
    },
  });

  const overrideMutation = useMutation({
    mutationFn: async () => {
      if (!activeProjector) throw new Error("Open a session first.");
      const res =
        await attendanceOverrideRouteApiV1AttendanceSessionsSessionIdOverridePost(
          {
            client: apiClient,
            path: { session_id: activeProjector.session_id },
            body: {
              student_id: overrideStudentId.trim(),
              status: "PRESENT",
              override_reason: overrideReason.trim(),
            },
            throwOnError: true,
          }
        );
      return res.data;
    },
    onSuccess: (data) => {
      setOverrideMsg(`Manual override recorded (${data.record_id}).`);
      setLiveCount((c) => c + 1);
    },
  });

  const nispExemptionMutation = useMutation({
    mutationFn: async () => {
      const start = new Date();
      const end = new Date(start.getTime() + 2 * 3_600_000);
      const res = await attendanceExemptionRouteApiV1AttendanceExemptionsPost({
        client: apiClient,
        body: {
          exemption_type: "NISP_FOUNDER",
          window_start: start.toISOString(),
          window_end: end.toISOString(),
        },
        throwOnError: true,
      });
      return res.data;
    },
    onSuccess: (data) => {
      setExemptionMsg(`NISP Founder relief filed (${data.status}).`);
    },
  });

  const simulatedCourses = useMemo(() => {
    if (!simulatorQuery.data) return [];
    const condMin = Number(simulatorQuery.data.condonation_band_min);
    return simulatorQuery.data.courses.map((c) => ({
      ...c,
      sim: simulateCourseStanding({
        weightedAttended: Number(c.weighted_attended),
        weightedTotal: Number(c.weighted_total),
        thresholdPct: Number(c.threshold_pct),
        condonationBandMin: condMin,
        deltaAttend,
        deltaSkip,
      }),
    }));
  }, [simulatorQuery.data, deltaAttend, deltaSkip]);

  return (
    <div className="w-full space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4 border-b border-crisp pb-4">
        <div>
          <p className="font-mono text-xs uppercase tracking-widest text-muted">
            02 // ATTENDANCE STUDIO
          </p>
          <h1 className="text-2xl font-semibold tracking-tight">
            {isFacultyOrHod
              ? "5s Rotating QR Projector & Live Scan Grid"
              : "Safe-Bunk Simulator & Exemptions"}
          </h1>
        </div>
        {isFacultyOrHod && activeProjector ? (
          <div className="flex items-center gap-3">
            <span
              data-testid="ws-status-pill"
              className={`font-mono text-xs border px-3 py-1.5 flex items-center gap-2 ${
                wsConnected
                  ? "border-signal/60 text-signal bg-signal/10"
                  : "border-warn/60 text-warn bg-warn/10"
              }`}
            >
              <Radio className="h-3.5 w-3.5" aria-hidden="true" />
              {wsConnected ? "WS LIVE" : "WS CONNECTING"}
            </span>
            <NeoCard className="py-1.5 px-4 flex items-center gap-2">
              <span className="font-mono text-xs text-muted">SCANS</span>
              <TelemetryNumber
                value={liveCount}
                tone="signal"
                className="text-lg font-bold"
                data-testid="live-checkin-count"
              />
            </NeoCard>
          </div>
        ) : null}
      </div>

      {isFacultyOrHod ? (
        <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
          <NeoCard className="space-y-4">
            <h2 className="text-sm font-semibold flex items-center gap-2">
              <QrCode className="h-4 w-4 text-signal" aria-hidden="true" />
              Open Attendance Session
            </h2>
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-3">
              <div className="space-y-1">
                <label
                  htmlFor="att-course"
                  className="font-mono text-[11px] text-muted block"
                >
                  Course
                </label>
                <select
                  id="att-course"
                  value={selectedCourseId}
                  onChange={(e) => setSelectedCourseId(e.target.value)}
                  className="w-full border border-crisp bg-canvas px-2.5 py-2 text-xs"
                >
                  {(catalogQuery.data?.courses ?? []).map((c) => (
                    <option key={c.course_id} value={c.course_id}>
                      {c.course_code}
                    </option>
                  ))}
                </select>
              </div>
              <div className="space-y-1">
                <label
                  htmlFor="att-batch"
                  className="font-mono text-[11px] text-muted block"
                >
                  Batch
                </label>
                <select
                  id="att-batch"
                  value={selectedBatchId}
                  onChange={(e) => setSelectedBatchId(e.target.value)}
                  className="w-full border border-crisp bg-canvas px-2.5 py-2 text-xs"
                >
                  {(catalogQuery.data?.batches ?? []).map((b) => (
                    <option key={b.batch_id} value={b.batch_id}>
                      {b.program_name} ({b.batch_code})
                    </option>
                  ))}
                </select>
              </div>
              <div className="space-y-1">
                <label
                  htmlFor="att-venue"
                  className="font-mono text-[11px] text-muted block"
                >
                  Venue
                </label>
                <select
                  id="att-venue"
                  value={selectedVenueId}
                  onChange={(e) => setSelectedVenueId(e.target.value)}
                  className="w-full border border-crisp bg-canvas px-2.5 py-2 text-xs"
                >
                  {(venuesQuery.data?.venues ?? []).map((v) => (
                    <option key={v.venue_id} value={v.venue_id}>
                      {v.code}
                    </option>
                  ))}
                </select>
              </div>
            </div>

            <button
              type="button"
              disabled={openSessionMutation.isPending || !selectedCourseId}
              data-testid="open-attendance-session-btn"
              onClick={() => openSessionMutation.mutate()}
              className="w-full border border-signal/70 bg-signal/15 px-4 py-2.5 text-sm font-medium hover:bg-signal/25 transition-colors disabled:opacity-50"
            >
              {openSessionMutation.isPending
                ? "Opening Session..."
                : "Start 5s Rotating QR Session"}
            </button>

            {qrState && activeProjector ? (
              <div
                data-testid="qr-projector-panel"
                className="border border-crisp bg-subtle p-4 flex flex-col sm:flex-row items-center gap-5"
              >
                <img
                  src={qrState.dataUrl}
                  alt={`Attendance QR for slot ${qrState.slot}`}
                  width={200}
                  height={200}
                  className="border border-crisp shrink-0"
                />
                <div className="space-y-2 w-full">
                  <div className="flex items-center justify-between">
                    <span className="font-mono text-xs text-muted">
                      ROTATION_TTL
                    </span>
                    <TelemetryNumber
                      value={`${qrState.remainingSec.toFixed(1)}s`}
                      tone="signal"
                      className="text-lg font-bold"
                    />
                  </div>
                  <div className="text-xs font-mono space-y-1">
                    <p className="text-muted">SESSION: {activeProjector.session_id}</p>
                    <p data-testid="qr-slot-readout" className="text-ink">
                      SLOT: {qrState.slot}
                    </p>
                    <p
                      data-testid="qr-hmac-readout"
                      className="text-signal break-all"
                    >
                      HMAC: {qrState.hmac}
                    </p>
                    {process.env.NEXT_PUBLIC_APP_ENV !== "production" ? (
                      <button
                        type="button"
                        data-testid="copy-live-qr-payload-btn"
                        onClick={() => {
                          void navigator.clipboard
                            ?.writeText(qrState.rawPayload)
                            .then(() => {
                              setCopiedQr(true);
                              setTimeout(() => setCopiedQr(false), 1800);
                            });
                        }}
                        className="mt-2 border border-crisp bg-canvas px-2.5 py-1 text-[11px] font-mono text-muted hover:text-ink hover:border-signal flex items-center gap-1.5"
                      >
                        {copiedQr ? (
                          <Check className="h-3 w-3 text-signal" aria-hidden="true" />
                        ) : (
                          <Copy className="h-3 w-3" aria-hidden="true" />
                        )}
                        {copiedQr ? "Copied Live QR Payload" : "Copy Live QR Payload"}
                      </button>
                    ) : null}
                  </div>
                </div>
              </div>
            ) : null}
          </NeoCard>

          <div className="space-y-4">
            <NeoCard className="space-y-3">
              <h2 className="text-sm font-semibold">Live Scan Stream &amp; Sessions</h2>
              <div className="text-xs font-mono space-y-1 max-h-40 overflow-y-auto">
                {recentScans.length === 0 ? (
                  <p className="text-muted">
                    Waiting for student Triple-Signal check-ins via WebSocket...
                  </p>
                ) : (
                  recentScans.map((line, i) => (
                    <p key={i} className="text-signal">
                      {line}
                    </p>
                  ))
                )}
              </div>
              <div className="pt-2 border-t border-crisp space-y-1.5">
                <p className="font-mono text-[11px] text-muted">
                  RECENT SESSIONS
                </p>
                {(sessionsQuery.data?.sessions ?? []).slice(0, 4).map((s) => (
                  <div
                    key={s.session_id}
                    className="flex items-center justify-between text-xs border border-crisp bg-canvas px-2.5 py-1.5"
                  >
                    <span className="font-mono">
                      {s.course_code} ({s.batch_code}) — {s.accepted_count}{" "}
                      {s.accepted_count === 1 ? "scan" : "scans"}
                    </span>
                    <button
                      type="button"
                      onClick={() =>
                        resumeProjectorMutation.mutate(s.session_id)
                      }
                      className="font-mono text-[11px] text-signal hover:underline"
                    >
                      Project
                    </button>
                  </div>
                ))}
              </div>
            </NeoCard>

            <NeoCard className="space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h2 className="text-sm font-semibold">
                  2-Tap Dead-Battery Manual Override
                </h2>
                <button
                  type="button"
                  data-testid="override-mode-toggle-btn"
                  onClick={() => setManualOverrideUuidMode((v) => !v)}
                  className="font-mono text-[10px] border border-crisp bg-canvas px-2 py-0.5 text-muted hover:text-ink"
                >
                  {manualOverrideUuidMode ? "Use Batch Roster" : "Paste UUID"}
                </button>
              </div>
              <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                {manualOverrideUuidMode ? (
                  <input
                    type="text"
                    aria-label="Student UUID for manual override"
                    data-testid="override-student-uuid-input"
                    value={overrideStudentId}
                    onChange={(e) => setOverrideStudentId(e.target.value)}
                    placeholder="Student UUID"
                    className="border border-crisp bg-canvas px-2.5 py-2 text-xs font-mono"
                  />
                ) : (
                  <select
                    aria-label="Select student for manual override"
                    data-testid="override-student-select"
                    value={overrideStudentId}
                    onChange={(e) => setOverrideStudentId(e.target.value)}
                    className="border border-crisp bg-canvas px-2.5 py-2 text-xs"
                  >
                    {(batchStudentsQuery.data?.students ?? []).length === 0 ? (
                      <option value="">No enrolled students in batch</option>
                    ) : (
                      (batchStudentsQuery.data?.students ?? []).map((st) => (
                        <option key={st.user_id} value={st.user_id}>
                          {st.full_name} ({st.email} · {st.institutional_id})
                        </option>
                      ))
                    )}
                  </select>
                )}
                <input
                  type="text"
                  aria-label="Override audit reason"
                  value={overrideReason}
                  onChange={(e) => setOverrideReason(e.target.value)}
                  placeholder="Audit reason"
                  className="border border-crisp bg-canvas px-2.5 py-2 text-xs"
                />
              </div>
              <button
                type="button"
                disabled={
                  !activeProjector ||
                  !overrideStudentId.trim() ||
                  overrideMutation.isPending
                }
                onClick={() => overrideMutation.mutate()}
                className="border border-crisp bg-subtle px-3 py-2 text-xs font-mono hover:border-signal disabled:opacity-50"
              >
                Mark PRESENT (Audited)
              </button>
              {overrideMsg ? (
                <p className="text-xs font-mono text-signal">{overrideMsg}</p>
              ) : null}
            </NeoCard>
          </div>
        </div>
      ) : (
        <div className="space-y-6">
          <WebQrScannerCard />

          <NeoCard className="space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-4">
              <h2 className="text-sm font-semibold flex items-center gap-2">
                <Sliders className="h-4 w-4 text-signal" aria-hidden="true" />
                Interactive Safe-Bunk Simulator
              </h2>
              <span className="font-mono text-xs text-muted">
                EVAL_MODE: {simulatorQuery.data?.eval_mode ?? "PER_SUBJECT"}
              </span>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-2 gap-4 border border-crisp bg-subtle p-4">
              <div className="space-y-1.5">
                <label
                  htmlFor="sim-attend-slider"
                  className="flex justify-between font-mono text-xs"
                >
                  <span>Attend Next Classes (+{deltaAttend})</span>
                  <TelemetryNumber value={deltaAttend} tone="signal" />
                </label>
                <input
                  id="sim-attend-slider"
                  data-testid="sim-attend-slider"
                  type="range"
                  min={0}
                  max={15}
                  value={deltaAttend}
                  onChange={(e) => setDeltaAttend(Number(e.target.value))}
                  className="w-full"
                />
              </div>

              <div className="space-y-1.5">
                <label
                  htmlFor="sim-skip-slider"
                  className="flex justify-between font-mono text-xs"
                >
                  <span>Skip Upcoming Classes (+{deltaSkip})</span>
                  <TelemetryNumber value={deltaSkip} tone="warn" />
                </label>
                <input
                  id="sim-skip-slider"
                  data-testid="sim-skip-slider"
                  type="range"
                  min={0}
                  max={15}
                  value={deltaSkip}
                  onChange={(e) => setDeltaSkip(Number(e.target.value))}
                  className="w-full"
                />
              </div>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
              {simulatedCourses.length === 0 ? (
                <p className="text-xs font-mono text-muted">
                  No course attendance records recorded yet. Default baseline
                  shown below via simulation.
                </p>
              ) : (
                simulatedCourses.map((c) => (
                  <NeoCard
                    key={c.course_id}
                    data-testid={`sim-course-${c.course_code}`}
                    accent={
                      c.sim.bandStatus === "ELIGIBLE"
                        ? "signal"
                        : c.sim.bandStatus === "CONDONATION_BAND"
                          ? "warn"
                          : "critical"
                    }
                    className="space-y-2"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-mono text-xs font-semibold">
                        {c.course_code} — {c.course_title}
                      </span>
                      <span className="font-mono text-[11px]">
                        {c.sim.bandStatus}
                      </span>
                    </div>
                    <div className="flex items-baseline justify-between">
                      <TelemetryNumber
                        value={`${c.sim.attendancePct.toFixed(2)}%`}
                        tone={
                          c.sim.bandStatus === "ELIGIBLE"
                            ? "signal"
                            : c.sim.bandStatus === "CONDONATION_BAND"
                              ? "warn"
                              : "critical"
                        }
                        className="text-2xl font-bold"
                        data-testid={`sim-pct-${c.course_code}`}
                      />
                      <span className="font-mono text-xs text-muted">
                        ({c.sim.projectedAttended}/{c.sim.projectedTotal})
                      </span>
                    </div>
                    <div className="flex justify-between text-xs font-mono pt-1 border-t border-crisp">
                      <span data-testid={`sim-bsafe-${c.course_code}`}>
                        B_SAFE: {c.sim.bSafe}
                      </span>
                      <span data-testid={`sim-rneeded-${c.course_code}`}>
                        R_NEEDED: {c.sim.rNeeded}
                      </span>
                    </div>
                  </NeoCard>
                ))
              )}
            </div>
          </NeoCard>

          <NeoCard className="flex flex-wrap items-center justify-between gap-4">
            <div className="space-y-1">
              <h2 className="text-sm font-semibold flex items-center gap-2">
                <ShieldCheck className="h-4 w-4 text-signal" aria-hidden="true" />
                NISP Founder &amp; Event OD Relief
              </h2>
              <p className="text-xs text-muted">
                Submit campus-ordinance attendance exemption or use the mobile
                companion for BLE + QR check-in.
              </p>
            </div>
            <button
              type="button"
              disabled={nispExemptionMutation.isPending}
              onClick={() => nispExemptionMutation.mutate()}
              className="border border-crisp bg-subtle px-4 py-2 text-xs font-mono hover:border-signal"
            >
              Request NISP Founder Relief
            </button>
            {exemptionMsg ? (
              <p className="w-full text-xs font-mono text-signal">
                {exemptionMsg}
              </p>
            ) : null}
          </NeoCard>

          <NeoCard data-testid="medical-ocr-panel" className="space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <h2 className="text-sm font-semibold">
                Multimodal Medical OCR Pre-Fill (Human Dean Adjudication Only)
              </h2>
              <span className="font-mono text-[11px] text-muted">
                STATUS LOCKED: PENDING
              </span>
            </div>

            <div className="grid grid-cols-1 md:grid-cols-4 gap-2 border border-crisp bg-subtle p-3 items-end">
              <div className="md:col-span-2 space-y-1">
                <label
                  htmlFor="medical-cert-file"
                  className="font-mono text-[11px] text-muted block"
                >
                  Upload Medical Certificate (PDF / PNG / JPEG / WebP)
                </label>
                <input
                  id="medical-cert-file"
                  data-testid="medical-cert-file-input"
                  type="file"
                  accept="application/pdf,image/jpeg,image/png,image/webp"
                  onChange={(e) => {
                    setMedicalFile(e.target.files?.[0] ?? null);
                    setMedicalUploadError(null);
                  }}
                  className="w-full border border-crisp bg-canvas px-2.5 py-1.5 text-xs font-mono"
                />
              </div>
              <div className="space-y-1">
                <label
                  htmlFor="medical-from-date"
                  className="font-mono text-[11px] text-muted block"
                >
                  Rest From
                </label>
                <input
                  id="medical-from-date"
                  type="date"
                  value={medicalFromDate}
                  onChange={(e) => setMedicalFromDate(e.target.value)}
                  className="w-full border border-crisp bg-canvas px-2 py-1.5 text-xs font-mono"
                />
              </div>
              <div className="space-y-1">
                <label
                  htmlFor="medical-to-date"
                  className="font-mono text-[11px] text-muted block"
                >
                  Rest To
                </label>
                <input
                  id="medical-to-date"
                  type="date"
                  value={medicalToDate}
                  onChange={(e) => setMedicalToDate(e.target.value)}
                  className="w-full border border-crisp bg-canvas px-2 py-1.5 text-xs font-mono"
                />
              </div>
              <div className="md:col-span-4 flex flex-wrap items-center justify-between gap-2 pt-1">
                <span className="font-mono text-[11px] text-muted">
                  Presigns to S3/RustFS → files MEDICAL_LEAVE → runs Gemini 3.1
                  Pro OCR
                </span>
                <button
                  type="button"
                  data-testid="medical-upload-ocr-btn"
                  disabled={!medicalFile || medicalUploadMutation.isPending}
                  onClick={() => medicalUploadMutation.mutate()}
                  className="border border-signal/70 bg-signal/15 px-3 py-2 text-xs font-mono text-signal flex items-center gap-1.5 disabled:opacity-50"
                >
                  <Upload className="h-3.5 w-3.5" aria-hidden="true" />
                  {medicalUploadMutation.isPending
                    ? "UPLOADING & EXTRACTING..."
                    : "Upload & Extract Medical OCR"}
                </button>
              </div>
            </div>

            {medicalUploadError ? (
              <p role="alert" className="text-xs font-mono text-critical">
                {medicalUploadError}
              </p>
            ) : null}
            {medicalUploadStatus ? (
              <p className="text-xs font-mono text-signal">
                {medicalUploadStatus}
              </p>
            ) : null}

            <div className="flex flex-wrap items-center gap-2">
              <input
                type="text"
                aria-label="Medical exemption UUID for OCR extraction"
                value={ocrExemptionId}
                onChange={(e) => setOcrExemptionId(e.target.value)}
                placeholder="Or paste Exemption UUID (power/test usage)"
                className="flex-1 min-w-[240px] border border-crisp bg-canvas px-3 py-2 text-xs font-mono"
              />
              <button
                type="button"
                disabled={!ocrExemptionId.trim() || ocrExtractMutation.isPending}
                onClick={() =>
                  ocrExtractMutation.mutate({
                    exemption_id: ocrExemptionId.trim(),
                  })
                }
                className="border border-signal/70 bg-signal/15 px-3 py-2 text-xs font-mono text-signal disabled:opacity-50"
              >
                {ocrExtractMutation.isPending ? "EXTRACTING..." : "Run Medical OCR"}
              </button>
            </div>
            {ocrExtractMutation.data ? (
              <div className="border border-crisp bg-canvas p-3 text-xs font-mono space-y-1">
                <p className="text-signal">
                  STATUS: {ocrExtractMutation.data.status} // TAMPER_RISK:{" "}
                  {ocrExtractMutation.data.extracted.tamper_risk_score}
                </p>
                <p className="text-ink">
                  {ocrExtractMutation.data.extracted.clinic_name} —{" "}
                  {ocrExtractMutation.data.extracted.doctor_name} (
                  {ocrExtractMutation.data.extracted.rest_from} to{" "}
                  {ocrExtractMutation.data.extracted.rest_to})
                </p>
              </div>
            ) : null}
          </NeoCard>
        </div>
      )}
    </div>
  );
}
