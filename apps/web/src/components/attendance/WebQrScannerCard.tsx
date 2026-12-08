"use client";

import type { AttendanceCheckInResponse } from "@ist-os/contracts";
import jsQR from "jsqr";
import { Camera, CheckCircle2, ClipboardPaste, QrCode, X } from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import { useWebQrCheckinMutation } from "../../lib/queries";
import { NeoCard } from "../primitives/NeoCard";

interface ParsedQrPayload {
  session_id: string;
  qr_slot: number;
  qr_hmac: string;
}

interface BarcodeDetectionResult {
  rawValue?: string;
}

interface BrowserBarcodeDetector {
  detect: (source: HTMLVideoElement | HTMLCanvasElement) => Promise<BarcodeDetectionResult[]>;
}

type BarcodeDetectorCtor = new (opts: {
  formats: string[];
}) => BrowserBarcodeDetector;

const UUID_RE =
  /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;
const HMAC_HEX_RE = /^[0-9a-f]{64}$/i;

function parseFacultyQrPayload(raw: string): ParsedQrPayload {
  let parsed: unknown;
  try {
    parsed = JSON.parse(raw.trim());
  } catch {
    throw new Error("QR payload must be valid JSON from the Faculty 5s QR projector.");
  }
  if (typeof parsed !== "object" || parsed === null) {
    throw new Error("Invalid QR payload structure.");
  }
  const rec = parsed as Record<string, unknown>;
  const sidRaw = rec.sid ?? rec.session_id;
  const slotRaw = rec.slot ?? rec.qr_slot;
  const hmacRaw = rec.hmac ?? rec.qr_hmac;

  if (typeof sidRaw !== "string" || !UUID_RE.test(sidRaw)) {
    throw new Error("QR payload missing a valid session UUID (sid).");
  }
  const slotNum = typeof slotRaw === "number" ? slotRaw : Number(slotRaw);
  if (!Number.isInteger(slotNum) || slotNum < 0) {
    throw new Error("QR payload missing a valid rotation slot.");
  }
  if (typeof hmacRaw !== "string" || !HMAC_HEX_RE.test(hmacRaw)) {
    throw new Error("QR payload missing a valid 64-char HMAC token.");
  }
  return {
    session_id: sidRaw,
    qr_slot: slotNum,
    qr_hmac: hmacRaw.toLowerCase(),
  };
}

function extractCheckinErrorMessage(err: unknown): string {
  if (typeof err === "object" && err !== null) {
    const rec = err as Record<string, unknown>;
    const body =
      typeof rec.error === "object" && rec.error !== null
        ? (rec.error as Record<string, unknown>)
        : rec;
    const code = typeof body.code === "string" ? body.code : null;
    const detail = typeof body.detail === "string" ? body.detail : null;
    if (code && detail) return `${code}: ${detail}`;
    if (detail) return detail;
  }
  return err instanceof Error ? err.message : "QR check-in failed.";
}

export function WebQrScannerCard() {
  const checkinMutation = useWebQrCheckinMutation();

  const videoRef = useRef<HTMLVideoElement | null>(null);
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const streamRef = useRef<MediaStream | null>(null);
  const timerRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const submittingRef = useRef(false);

  const [cameraActive, setCameraActive] = useState(false);
  const [cameraError, setCameraError] = useState<string | null>(null);
  const [manualPayload, setManualPayload] = useState("");
  const [checkinError, setCheckinError] = useState<string | null>(null);
  const [receipt, setReceipt] = useState<AttendanceCheckInResponse | null>(null);

  const stopCamera = useCallback(() => {
    if (timerRef.current !== null) {
      clearInterval(timerRef.current);
      timerRef.current = null;
    }
    if (streamRef.current) {
      for (const track of streamRef.current.getTracks()) {
        track.stop();
      }
      streamRef.current = null;
    }
    if (videoRef.current) {
      videoRef.current.srcObject = null;
    }
    setCameraActive(false);
  }, []);

  useEffect(() => {
    return () => {
      stopCamera();
    };
  }, [stopCamera]);

  const submitDecodedPayload = useCallback(
    async (rawText: string) => {
      if (submittingRef.current) return;
      submittingRef.current = true;
      setCheckinError(null);
      try {
        const parsed = parseFacultyQrPayload(rawText);
        const res = await checkinMutation.mutateAsync(parsed);
        setReceipt(res);
        stopCamera();
      } catch (err) {
        setCheckinError(extractCheckinErrorMessage(err));
      } finally {
        submittingRef.current = false;
      }
    },
    [checkinMutation, stopCamera]
  );

  const startCamera = useCallback(async () => {
    setCameraError(null);
    setCheckinError(null);

    if (typeof window === "undefined") return;
    const host = window.location.hostname;
    const isLocalOrigin = host === "localhost" || host === "127.0.0.1";
    if (!window.isSecureContext && !isLocalOrigin) {
      setCameraError(
        "Camera access requires HTTPS (or localhost). Use HTTPS tunnel or paste the QR payload below."
      );
      return;
    }
    if (!navigator.mediaDevices || typeof navigator.mediaDevices.getUserMedia !== "function") {
      setCameraError(
        "Camera API is unavailable in this browser. Paste the QR payload below."
      );
      return;
    }

    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        video: { facingMode: { ideal: "environment" } },
        audio: false,
      });
      streamRef.current = stream;
      setCameraActive(true);

      const videoEl = videoRef.current;
      if (videoEl) {
        videoEl.srcObject = stream;
        await videoEl.play();
      }

      const detectorCtor = (
        window as unknown as { BarcodeDetector?: BarcodeDetectorCtor }
      ).BarcodeDetector;
      const detector = detectorCtor ? new detectorCtor({ formats: ["qr_code"] }) : null;

      timerRef.current = setInterval(() => {
        const video = videoRef.current;
        if (!video || video.readyState < 2 || submittingRef.current) return;

        if (detector) {
          void detector
            .detect(video)
            .then((codes) => {
              const hit = codes.find(
                (c) => typeof c.rawValue === "string" && c.rawValue.trim().length > 0
              );
              if (hit?.rawValue) {
                void submitDecodedPayload(hit.rawValue);
              }
            })
            .catch(() => {
              // Ignore transient BarcodeDetector frame decode errors
            });
          return;
        }

        const canvas = canvasRef.current;
        if (!canvas || video.videoWidth <= 0 || video.videoHeight <= 0) return;
        canvas.width = video.videoWidth;
        canvas.height = video.videoHeight;
        const ctx = canvas.getContext("2d", { willReadFrequently: true });
        if (!ctx) return;
        ctx.drawImage(video, 0, 0, canvas.width, canvas.height);
        const imgData = ctx.getImageData(0, 0, canvas.width, canvas.height);
        const decoded = jsQR(imgData.data, imgData.width, imgData.height, {
          inversionAttempts: "dontInvert",
        });
        if (decoded?.data) {
          void submitDecodedPayload(decoded.data);
        }
      }, 220);
    } catch (err) {
      stopCamera();
      const name = err instanceof Error ? err.name : "";
      if (name === "NotAllowedError" || name === "PermissionDeniedError") {
        setCameraError(
          "Camera permission denied. Allow camera access or paste the live QR payload below."
        );
      } else if (name === "NotFoundError") {
        setCameraError(
          "No camera device detected. Paste the live QR payload below for check-in."
        );
      } else {
        setCameraError(
          err instanceof Error ? err.message : "Unable to start camera scanner."
        );
      }
    }
  }, [stopCamera, submitDecodedPayload]);

  return (
    <NeoCard data-testid="web-qr-scanner-card" className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="space-y-0.5">
          <h2 className="text-sm font-semibold flex items-center gap-2">
            <QrCode className="h-4 w-4 text-signal" aria-hidden="true" />
            Live QR Check-In (Browser / PWA Fallback)
          </h2>
          <p className="font-mono text-[11px] text-muted">
            Verifies the 5s rotating HMAC slot + per-student replay nonce (WEB_QR).
          </p>
        </div>

        {cameraActive ? (
          <button
            type="button"
            data-testid="web-qr-stop-camera-btn"
            onClick={stopCamera}
            className="border border-critical/70 bg-critical/10 px-3 py-1.5 text-xs font-mono text-critical flex items-center gap-1.5"
          >
            <X className="h-3.5 w-3.5" aria-hidden="true" />
            Cancel Scan
          </button>
        ) : (
          <button
            type="button"
            data-testid="web-qr-start-camera-btn"
            onClick={() => void startCamera()}
            className="border border-signal/70 bg-signal/15 px-3 py-1.5 text-xs font-mono text-signal hover:bg-signal/25 flex items-center gap-1.5"
          >
            <Camera className="h-3.5 w-3.5" aria-hidden="true" />
            Scan Live QR
          </button>
        )}
      </div>

      <div className={cameraActive ? "space-y-2" : "hidden"}>
        <video
          ref={videoRef}
          muted
          playsInline
          className="w-full max-h-64 border border-crisp bg-canvas object-cover"
        />
        <canvas ref={canvasRef} className="hidden" />
      </div>

      {cameraError ? (
        <p role="alert" className="text-xs font-mono text-warn">
          {cameraError}
        </p>
      ) : null}

      <div className="flex flex-wrap items-center gap-2 border border-crisp bg-subtle p-2.5">
        <ClipboardPaste className="h-3.5 w-3.5 text-muted shrink-0" aria-hidden="true" />
        <input
          type="text"
          data-testid="web-qr-payload-input"
          aria-label="Paste QR payload JSON"
          value={manualPayload}
          onChange={(e) => {
            setManualPayload(e.target.value);
            if (checkinError) setCheckinError(null);
          }}
          placeholder='Paste QR Payload JSON {"sid":"...","slot":...,"hmac":"..."}'
          className="flex-1 min-w-[220px] border border-crisp bg-canvas px-2.5 py-1.5 text-xs font-mono"
        />
        <button
          type="button"
          data-testid="web-qr-submit-btn"
          disabled={!manualPayload.trim() || checkinMutation.isPending}
          onClick={() => void submitDecodedPayload(manualPayload)}
          className="border border-signal/70 bg-signal/15 px-3 py-1.5 text-xs font-mono text-signal hover:bg-signal/25 disabled:opacity-50"
        >
          {checkinMutation.isPending ? "VERIFYING..." : "Submit QR Check-In"}
        </button>
      </div>

      {checkinError ? (
        <p role="alert" data-testid="web-qr-error" className="text-xs font-mono text-critical">
          {checkinError}
        </p>
      ) : null}

      {receipt ? (
        <div
          data-testid="web-qr-receipt"
          className="border border-signal/60 bg-signal/10 px-3 py-2 text-xs font-mono flex flex-wrap items-center justify-between gap-2"
        >
          <span className="flex items-center gap-1.5 text-signal font-semibold">
            <CheckCircle2 className="h-4 w-4 shrink-0" aria-hidden="true" />
            {receipt.course_code ?? "SESSION"} — {receipt.status} (
            {receipt.idempotent_replay ? "REPLAYED" : "VERIFIED"})
          </span>
          <span className="text-ink">
            {new Date(receipt.marked_at).toLocaleTimeString()} // TAG: {receipt.channel}
          </span>
        </div>
      ) : null}
    </NeoCard>
  );
}
