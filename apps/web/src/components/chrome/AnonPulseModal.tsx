"use client";

import {
  anonTokenIssueRouteApiV1IdentityAnonTokenIssuePost,
  anonTokenPublicKeyRouteApiV1IdentityAnonTokenPublicKeyGet,
  submitAnonymousPulseApiV1AnonSubmissionsPost,
  type AnonSubmissionRequest,
} from "@ist-os/contracts";
import { ShieldAlert, X } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { anonClient, apiClient } from "../../lib/apiClient";
import {
  prepareBlindTokenCommitment,
  unblindSignedToken,
} from "../../lib/rsabssa";
import { useSpatialStore } from "../../stores/spatialStore";

const CATEGORIES: readonly AnonSubmissionRequest["category"][] = [
  "ACADEMICS",
  "INFRA",
  "HOSTEL_MESS",
  "CULTURE",
  "SAFETY",
];

export function AnonPulseModal({ campusCode }: { campusCode: string }) {
  const open = useSpatialStore((s) => s.anonModalOpen);
  const setOpen = useSpatialStore((s) => s.setAnonModalOpen);
  const dialogRef = useRef<HTMLDialogElement | null>(null);

  const [category, setCategory] =
    useState<AnonSubmissionRequest["category"]>("HOSTEL_MESS");
  const [bodyText, setBodyText] = useState("");
  const [busy, setBusy] = useState(false);
  const [receipt, setReceipt] = useState<{
    submissionId: string;
    publishedBucket: string;
    cycleSlug: string;
    tokenB64: string;
    signatureB64: string;
  } | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;
    if (open && !dialog.open) {
      dialog.showModal();
    } else if (!open && dialog.open) {
      dialog.close();
    }
  }, [open]);

  // Light-dismiss fallback for browsers without HTMLDialogElement.closedBy
  useEffect(() => {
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
        dialog.close();
      }
    };
    dialog.addEventListener("pointerdown", onDown);
    dialog.addEventListener("pointerup", onUp);
    return () => {
      dialog.removeEventListener("pointerdown", onDown);
      dialog.removeEventListener("pointerup", onUp);
    };
  }, []);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setErrorMsg(null);
    setBusy(true);
    try {
      // Step 1: Fetch active cycle RSA public key from core API
      const pkRes =
        await anonTokenPublicKeyRouteApiV1IdentityAnonTokenPublicKeyGet({
          client: apiClient,
          throwOnError: true,
        });

      // Step 2: Generate random token and blind client-side via RFC 9474 RSABSSA-SHA384-PSS
      const blindState = await prepareBlindTokenCommitment(
        pkRes.data.public_key_pem
      );

      // Step 3: Request blind signature from core API (1 per student per cycle)
      const issueRes = await anonTokenIssueRouteApiV1IdentityAnonTokenIssuePost(
        {
          client: apiClient,
          body: {
            cycle_slug: pkRes.data.cycle_slug,
            blinded_message_b64: blindState.blindedMessageB64,
          },
          throwOnError: true,
        }
      );

      // Step 4: Unblind locally and verify RSASSA-PSS-SHA384 before sending
      const unblinded = await unblindSignedToken(
        blindState,
        issueRes.data.blind_signature_b64
      );

      // Step 5: Submit directly to air-gapped services/anon-pulse (credentials: omit, zero cookies)
      const subRes = await submitAnonymousPulseApiV1AnonSubmissionsPost({
        client: anonClient,
        body: {
          cycle_slug: pkRes.data.cycle_slug,
          token_b64: unblinded.tokenB64,
          signature_b64: unblinded.signatureB64,
          campus_code: campusCode,
          category,
          body_text: bodyText.trim(),
        },
        throwOnError: true,
      });

      setReceipt({
        submissionId: subRes.data.submission_id,
        publishedBucket: subRes.data.published_bucket,
        cycleSlug: pkRes.data.cycle_slug,
        tokenB64: unblinded.tokenB64,
        signatureB64: unblinded.signatureB64,
      });
      setBodyText("");
    } catch (err: unknown) {
      const code =
        typeof err === "object" && err !== null && "code" in err
          ? String((err as { code: unknown }).code)
          : "";
      const detail =
        typeof err === "object" && err !== null && "detail" in err
          ? String((err as { detail: unknown }).detail)
          : err instanceof Error
            ? err.message
            : "Anonymous submission failed.";
      setErrorMsg(code ? `${code}: ${detail}` : detail);
    } finally {
      setBusy(false);
    }
  };

  const handleTestReplay = async () => {
    if (!receipt) return;
    setErrorMsg(null);
    setBusy(true);
    try {
      await submitAnonymousPulseApiV1AnonSubmissionsPost({
        client: anonClient,
        body: {
          cycle_slug: receipt.cycleSlug,
          token_b64: receipt.tokenB64,
          signature_b64: receipt.signatureB64,
          campus_code: campusCode,
          category,
          body_text: "Replay verification check payload",
        },
        throwOnError: true,
      });
    } catch (err: unknown) {
      const code =
        typeof err === "object" && err !== null && "code" in err
          ? String((err as { code: unknown }).code)
          : "REPLAY_REJECTED";
      const detail =
        typeof err === "object" && err !== null && "detail" in err
          ? String((err as { detail: unknown }).detail)
          : "Spent token rejected.";
      setErrorMsg(`${code}: ${detail}`);
    } finally {
      setBusy(false);
    }
  };

  return (
    <dialog
      ref={dialogRef}
      {...({ closedby: "any" } as Record<string, string>)}
      aria-labelledby="anon-pulse-title"
      data-testid="anon-pulse-modal"
      onClose={() => {
        if (dialogRef.current) {
          dialogRef.current.returnValue = "";
        }
        setOpen(false);
      }}
      className="m-auto w-full max-w-lg border border-warn/60 bg-elevated text-ink p-0"
    >
      <div className="p-6 space-y-5">
        <header className="flex items-start justify-between border-b border-crisp pb-4">
          <div className="space-y-1">
            <p className="font-mono text-[11px] uppercase tracking-widest text-warn flex items-center gap-1.5">
              <ShieldAlert className="h-3.5 w-3.5" aria-hidden="true" />
              AIR-GAPPED // RFC 9474 RSABSSA-SHA384-PSS
            </p>
            <h1 id="anon-pulse-title" className="text-lg font-semibold">
              Anonymous Campus Pulse
            </h1>
          </div>
          <button
            type="button"
            onClick={() => setOpen(false)}
            aria-label="Close Anonymous Pulse dialog"
            className="p-1.5 border border-crisp text-muted hover:text-ink"
          >
            <X className="h-4 w-4" aria-hidden="true" />
          </button>
        </header>

        <p className="text-xs text-muted leading-relaxed">
          Your browser blinds a random token before requesting a signature from
          Core API, then unblinds and submits directly to the air-gapped{" "}
          <span className="font-mono text-ink">anon-pulse</span> service with
          zero cookies or user identity headers.
        </p>

        <form onSubmit={handleSubmit} className="space-y-4">
          <div className="space-y-1.5">
            <label
              htmlFor="anon-category"
              className="block font-mono text-xs uppercase tracking-wider text-muted"
            >
              Category
            </label>
            <select
              id="anon-category"
              value={category}
              onChange={(e) =>
                setCategory(e.target.value as AnonSubmissionRequest["category"])
              }
              className="w-full border border-crisp bg-canvas px-3 py-2 text-sm text-ink"
            >
              {CATEGORIES.map((cat) => (
                <option key={cat} value={cat}>
                  {cat}
                </option>
              ))}
            </select>
          </div>

          <div className="space-y-1.5">
            <label
              htmlFor="anon-body"
              className="block font-mono text-xs uppercase tracking-wider text-muted"
            >
              Unlinked Report
            </label>
            <textarea
              id="anon-body"
              required
              minLength={5}
              maxLength={4000}
              rows={4}
              value={bodyText}
              onChange={(e) => setBodyText(e.target.value)}
              data-testid="anon-body-input"
              placeholder="Describe campus issue or feedback (min 5 characters)..."
              className="w-full border border-crisp bg-canvas px-3 py-2 text-sm text-ink"
            />
          </div>

          <button
            type="submit"
            disabled={busy}
            data-testid="anon-submit-btn"
            className="w-full border border-warn/70 bg-warn/15 px-4 py-2.5 text-sm font-medium text-ink hover:bg-warn/25 transition-colors disabled:opacity-50"
          >
            {busy
              ? "Blinding & Submitting..."
              : "Blind-Sign & Submit Anonymously"}
          </button>
        </form>

        {receipt ? (
          <div
            data-testid="anon-receipt"
            className="border border-signal/60 bg-signal/10 p-3 space-y-2 text-xs font-mono"
          >
            <p className="text-signal">
              ACCEPTED // ID: {receipt.submissionId}
            </p>
            <p className="text-muted">
              BUCKET: {receipt.publishedBucket}
            </p>
            <button
              type="button"
              onClick={handleTestReplay}
              disabled={busy}
              data-testid="anon-replay-btn"
              className="border border-crisp bg-canvas px-2.5 py-1 text-[11px] hover:border-critical"
            >
              Verify 409 Replay Guard
            </button>
          </div>
        ) : null}

        {errorMsg ? (
          <p
            role="alert"
            data-testid="anon-error-msg"
            className="border border-critical/60 bg-critical/10 px-3 py-2 text-xs font-mono text-critical"
          >
            {errorMsg}
          </p>
        ) : null}
      </div>
    </dialog>
  );
}
