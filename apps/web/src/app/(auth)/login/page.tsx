"use client";

import {
  oidcBootstrapRouteApiV1IdentityAuthOidcBootstrapPost,
  passkeyLoginOptionsRouteApiV1IdentityAuthPasskeyLoginOptionsPost,
  passkeyRegisterOptionsRouteApiV1IdentityAuthPasskeyRegisterOptionsPost,
  passkeyRegisterVerifyRouteApiV1IdentityAuthPasskeyRegisterVerifyPost,
  passkeyVerifyRouteApiV1IdentityAuthPasskeyVerifyPost,
  type OidcBootstrapResponse,
} from "@ist-os/contracts";
import {
  startAuthentication,
  startRegistration,
  type PublicKeyCredentialCreationOptionsJSON,
  type PublicKeyCredentialRequestOptionsJSON,
} from "@simplewebauthn/browser";
import { useQueryClient } from "@tanstack/react-query";
import { ShieldCheck, KeyRound, Fingerprint, Building2 } from "lucide-react";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { apiClient, setInMemorySession } from "../../../lib/apiClient";

const INSTITUTIONAL_CAMPUSES = [
  {
    id: "019b0000-0000-7000-8000-000000000001",
    code: "PNE-DYPU",
    name: "IST Pune — DYPU Hub",
  },
  {
    id: "019b0000-0000-7000-8000-000000000002",
    code: "BLR-HQ",
    name: "IST Bengaluru — HQ",
  },
  {
    id: "019b0000-0000-7000-8000-000000000003",
    code: "HYD-01",
    name: "IST Hyderabad — Campus 01",
  },
] as const;

export default function LoginPage() {
  const router = useRouter();
  const queryClient = useQueryClient();

  const [campusId, setCampusId] = useState<string>(INSTITUTIONAL_CAMPUSES[0].id);
  const [email, setEmail] = useState("student.pne-dypu@ist.edu.in");
  const [bootUser, setBootUser] = useState<OidcBootstrapResponse | null>(null);
  const [statusMessage, setStatusMessage] = useState<string | null>(null);
  const [errorMessage, setErrorMessage] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [passkeySupported, setPasskeySupported] = useState(true);

  useEffect(() => {
    let active = true;
    const checkCapabilities = async () => {
      if (
        typeof window === "undefined" ||
        typeof PublicKeyCredential === "undefined"
      ) {
        if (active) setPasskeySupported(false);
        return;
      }
      if ("getClientCapabilities" in PublicKeyCredential) {
        try {
          const caps = await PublicKeyCredential.getClientCapabilities();
          if (active && caps.passkeyPlatformAuthenticator === false && caps.conditionalGet === false) {
            setPasskeySupported(true); // allow hardware/virtual authenticators in dev
          }
        } catch {
          // ignore capability probe errors
        }
      }
    };
    void checkCapabilities();
    return () => {
      active = false;
    };
  }, []);

  const handleBootstrap = async (e: React.FormEvent) => {
    e.preventDefault();
    setErrorMessage(null);
    setStatusMessage(null);
    setBusy(true);
    try {
      const res = await oidcBootstrapRouteApiV1IdentityAuthOidcBootstrapPost({
        client: apiClient,
        body: {
          campus_id: campusId,
          dev_email: email.trim(),
        },
        throwOnError: true,
      });
      setBootUser(res.data);
      setStatusMessage(
        res.data.has_passkey
          ? `Verified ${res.data.full_name} (${res.data.role}). Authenticate with your passkey.`
          : `Verified ${res.data.full_name} (${res.data.role}). Enroll a WebAuthn Passkey to continue.`
      );
    } catch (err: unknown) {
      const detail =
        typeof err === "object" && err !== null && "detail" in err
          ? String((err as { detail: unknown }).detail)
          : "Institutional OIDC bootstrap failed.";
      setErrorMessage(detail);
    } finally {
      setBusy(false);
    }
  };

  const handleRegisterPasskey = async () => {
    if (!bootUser) return;
    setErrorMessage(null);
    setStatusMessage(null);
    setBusy(true);
    let rpIdFromServer: string | undefined;
    let encodedCredentialId: string | undefined;
    try {
      const optsRes =
        await passkeyRegisterOptionsRouteApiV1IdentityAuthPasskeyRegisterOptionsPost(
          {
            client: apiClient,
            body: {
              campus_id: bootUser.campus_id,
              user_id: bootUser.user_id,
            },
            throwOnError: true,
          }
        );

      const optionsJSON = optsRes.data
        .options as unknown as PublicKeyCredentialCreationOptionsJSON;
      rpIdFromServer = optionsJSON.rp?.id;

      const attResp = await startRegistration({ optionsJSON });
      encodedCredentialId = attResp.id;

      await passkeyRegisterVerifyRouteApiV1IdentityAuthPasskeyRegisterVerifyPost(
        {
          client: apiClient,
          body: {
            challenge_id: optsRes.data.challenge_id,
            credential: attResp as unknown as Record<string, unknown>,
            device_label: "IST Spatial Web Passkey",
          },
          throwOnError: true,
        }
      );

      setBootUser({ ...bootUser, has_passkey: true });
      setStatusMessage(
        "Passkey enrolled cleanly. Click Sign In with Passkey to mint your Ed25519 session."
      );
    } catch (err: unknown) {
      if (
        encodedCredentialId &&
        rpIdFromServer &&
        typeof PublicKeyCredential !== "undefined" &&
        "signalUnknownCredential" in PublicKeyCredential
      ) {
        const signalFn = (
          PublicKeyCredential as unknown as {
            signalUnknownCredential?: (arg: {
              rpId: string;
              credentialId: string;
            }) => Promise<void>;
          }
        ).signalUnknownCredential;
        if (signalFn) {
          void signalFn({
            rpId: rpIdFromServer,
            credentialId: encodedCredentialId,
          }).catch(() => undefined);
        }
      }
      const detail =
        typeof err === "object" && err !== null && "detail" in err
          ? String((err as { detail: unknown }).detail)
          : err instanceof Error
            ? err.message
            : "Passkey registration failed.";
      setErrorMessage(detail);
    } finally {
      setBusy(false);
    }
  };

  const handleLoginPasskey = async () => {
    setErrorMessage(null);
    setStatusMessage(null);
    setBusy(true);
    let rpIdFromServer: string | undefined;
    let encodedCredentialId: string | undefined;
    try {
      const optsRes =
        await passkeyLoginOptionsRouteApiV1IdentityAuthPasskeyLoginOptionsPost({
          client: apiClient,
          body: {
            campus_id: bootUser?.campus_id ?? campusId,
            email: bootUser?.email ?? email.trim(),
            user_id: bootUser?.user_id ?? null,
          },
          throwOnError: true,
        });

      const optionsJSON = optsRes.data
        .options as unknown as PublicKeyCredentialRequestOptionsJSON;
      rpIdFromServer = optionsJSON.rpId;

      const assertionResp = await startAuthentication({ optionsJSON });
      encodedCredentialId = assertionResp.id;

      const verifyRes = await passkeyVerifyRouteApiV1IdentityAuthPasskeyVerifyPost(
        {
          client: apiClient,
          body: {
            challenge_id: optsRes.data.challenge_id,
            credential: assertionResp as unknown as Record<string, unknown>,
            device_id: "web-primary",
          },
          throwOnError: true,
        }
      );

      setInMemorySession(verifyRes.data);
      await queryClient.invalidateQueries({ queryKey: ["identity", "me"] });
      router.push("/horizon");
    } catch (err: unknown) {
      const status =
        typeof err === "object" && err !== null && "status" in err
          ? Number((err as { status: unknown }).status)
          : 0;
      if (
        status === 404 &&
        encodedCredentialId &&
        rpIdFromServer &&
        typeof PublicKeyCredential !== "undefined" &&
        "signalUnknownCredential" in PublicKeyCredential
      ) {
        const signalFn = (
          PublicKeyCredential as unknown as {
            signalUnknownCredential?: (arg: {
              rpId: string;
              credentialId: string;
            }) => Promise<void>;
          }
        ).signalUnknownCredential;
        if (signalFn) {
          void signalFn({
            rpId: rpIdFromServer,
            credentialId: encodedCredentialId,
          }).catch(() => undefined);
        }
      }
      const detail =
        typeof err === "object" && err !== null && "detail" in err
          ? String((err as { detail: unknown }).detail)
          : err instanceof Error
            ? err.message
            : "Passkey authentication failed.";
      setErrorMessage(detail);
    } finally {
      setBusy(false);
    }
  };

  return (
    <main className="min-h-dvh w-full bg-canvas text-ink flex items-center justify-center p-6">
      <section className="w-full max-w-md border border-crisp bg-elevated p-8 space-y-6">
        <header className="space-y-2 border-b border-crisp pb-5">
          <div className="flex items-center justify-between">
            <span className="font-mono text-[11px] uppercase tracking-widest text-signal">
              IST OS // ZERO-TRUST ACCESS
            </span>
            <ShieldCheck className="h-4 w-4 text-signal" aria-hidden="true" />
          </div>
          <h1 id="signin-heading" className="text-2xl font-semibold tracking-tight">
            Institutional Passkey Sign-In
          </h1>
          <p className="text-sm text-muted">
            FIDO2 WebAuthn + Ed25519 in-memory bearer session. Zero localStorage
            token persistence.
          </p>
        </header>

        <form onSubmit={handleBootstrap} className="space-y-4">
          <div className="space-y-1.5">
            <label
              htmlFor="campus-select"
              className="flex items-center gap-2 text-xs font-mono uppercase tracking-wider text-muted"
            >
              <Building2 className="h-3.5 w-3.5" aria-hidden="true" />
              Campus Tenant
            </label>
            <select
              id="campus-select"
              value={campusId}
              onChange={(e) => {
                setCampusId(e.target.value);
                setBootUser(null);
              }}
              className="w-full border border-crisp bg-canvas px-3 py-2.5 text-sm text-ink"
            >
              {INSTITUTIONAL_CAMPUSES.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.code} — {c.name}
                </option>
              ))}
            </select>
          </div>

          <div className="space-y-1.5">
            <label
              htmlFor="institutional-email"
              className="block text-xs font-mono uppercase tracking-wider text-muted"
            >
              Institutional Email (@ist.edu.in)
            </label>
            <input
              id="institutional-email"
              name="username"
              type="email"
              required
              autoComplete="username webauthn"
              aria-describedby="signin-heading"
              value={email}
              onChange={(e) => {
                setEmail(e.target.value);
                setBootUser(null);
              }}
              className="w-full border border-crisp bg-canvas px-3 py-2.5 text-sm text-ink"
              placeholder="student.pne-dypu@ist.edu.in"
            />
          </div>

          <button
            type="submit"
            disabled={busy}
            data-testid="oidc-bootstrap-btn"
            className="w-full border border-crisp bg-subtle px-4 py-2.5 text-sm font-medium hover:border-signal transition-colors disabled:opacity-50"
          >
            {busy ? "Verifying Enrollment..." : "1. Verify Institutional Identity"}
          </button>
        </form>

        {bootUser ? (
          <div className="border border-crisp bg-subtle p-4 space-y-3">
            <div className="flex items-center justify-between text-xs font-mono">
              <span className="text-muted">ENROLLED_ROLE</span>
              <span className="text-signal">{bootUser.role}</span>
            </div>
            <div className="flex items-center justify-between text-xs font-mono">
              <span className="text-muted">PASSKEY_STATUS</span>
              <span>{bootUser.has_passkey ? "ENROLLED" : "UNENROLLED"}</span>
            </div>

            <div className="flex flex-col gap-2 pt-1">
              {!bootUser.has_passkey ? (
                <button
                  type="button"
                  disabled={busy || !passkeySupported}
                  onClick={handleRegisterPasskey}
                  data-testid="register-passkey-btn"
                  className="w-full flex items-center justify-center gap-2 border border-signal bg-signal/15 px-4 py-2.5 text-sm font-medium text-ink hover:bg-signal/25 transition-colors disabled:opacity-50"
                >
                  <KeyRound className="h-4 w-4" aria-hidden="true" />
                  2. Register WebAuthn Passkey
                </button>
              ) : null}

              <button
                type="button"
                disabled={busy || !passkeySupported || !bootUser.has_passkey}
                onClick={handleLoginPasskey}
                data-testid="login-passkey-btn"
                className="w-full flex items-center justify-center gap-2 border border-crisp bg-canvas px-4 py-2.5 text-sm font-medium hover:border-signal transition-colors disabled:opacity-50"
              >
                <Fingerprint className="h-4 w-4 text-signal" aria-hidden="true" />
                {bootUser.has_passkey
                  ? "2. Sign In with Passkey"
                  : "Sign In with Passkey (Register First)"}
              </button>
            </div>
          </div>
        ) : null}

        {statusMessage ? (
          <p
            role="status"
            aria-live="polite"
            className="border border-signal/50 bg-signal/10 px-3 py-2 text-xs text-ink"
          >
            {statusMessage}
          </p>
        ) : null}

        {errorMessage ? (
          <p
            role="alert"
            className="border border-critical/50 bg-critical/10 px-3 py-2 text-xs text-critical"
          >
            {errorMessage}
          </p>
        ) : null}
      </section>
    </main>
  );
}
