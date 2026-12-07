"use client";

import {
  dpdpLiveRoomsEntitlementRouteApiV1IdentityDpdpEntitlementsLiveRoomsGet,
  dpdpPulseEntitlementRouteApiV1IdentityDpdpEntitlementsPulseSocialGet,
} from "@ist-os/contracts";
import { useQuery } from "@tanstack/react-query";
import { GitBranch, Lock, Radio, Sparkles } from "lucide-react";
import { useSearchParams } from "next/navigation";
import { Suspense, useEffect, useState } from "react";
import { ForgePanel } from "../../../components/ecosystem/ForgePanel";
import { LiveRoomsShell } from "../../../components/ecosystem/LiveRoomsShell";
import { PulseFeedPanel } from "../../../components/ecosystem/PulseFeedPanel";
import { NeoCard } from "../../../components/primitives/NeoCard";
import { apiClient } from "../../../lib/apiClient";
import { useUserProfile } from "../../../lib/queries";

type EcosystemTab = "FORGE" | "PULSE" | "ROOMS";

function EcosystemContent() {
  const searchParams = useSearchParams();
  const profile = useUserProfile().data;

  const initialTabParam = searchParams.get("tab")?.toUpperCase();
  const initialRoomId = searchParams.get("roomId");
  const initialReplica = Number(searchParams.get("replica") ?? "0") || 0;

  const [activeTab, setActiveTab] = useState<EcosystemTab>(
    initialTabParam === "FORGE" ||
      initialTabParam === "PULSE" ||
      initialTabParam === "ROOMS"
      ? initialTabParam
      : initialRoomId
        ? "ROOMS"
        : "PULSE"
  );

  useEffect(() => {
    if (
      initialTabParam === "FORGE" ||
      initialTabParam === "PULSE" ||
      initialTabParam === "ROOMS"
    ) {
      setActiveTab(initialTabParam);
    }
  }, [initialTabParam]);

  const pulseEntitlement = useQuery({
    queryKey: ["identity", "dpdp", "pulse-social"],
    enabled: Boolean(profile),
    retry: false,
    queryFn: async () => {
      const res =
        await dpdpPulseEntitlementRouteApiV1IdentityDpdpEntitlementsPulseSocialGet(
          {
            client: apiClient,
            throwOnError: false,
          }
        );
      return {
        allowed: res.response.ok,
        status: res.response.status,
      };
    },
  });

  const roomsEntitlement = useQuery({
    queryKey: ["identity", "dpdp", "live-rooms"],
    enabled: Boolean(profile),
    retry: false,
    queryFn: async () => {
      const res =
        await dpdpLiveRoomsEntitlementRouteApiV1IdentityDpdpEntitlementsLiveRoomsGet(
          {
            client: apiClient,
            throwOnError: false,
          }
        );
      return {
        allowed: res.response.ok,
        status: res.response.status,
      };
    },
  });

  const isConsentBlocked =
    pulseEntitlement.data?.status === 403 ||
    roomsEntitlement.data?.status === 403;

  const entitlementsVerified =
    Boolean(profile) &&
    pulseEntitlement.isSuccess &&
    roomsEntitlement.isSuccess &&
    !isConsentBlocked;

  return (
    <div className="w-full space-y-6" data-testid="ecosystem-phase4a-canvas">
      <div className="flex flex-wrap items-end justify-between gap-4 border-b border-crisp pb-4">
        <div>
          <p className="font-mono text-xs uppercase tracking-widest text-muted">
            05 // BUILDER ECOSYSTEM
          </p>
          <h1 className="text-2xl font-semibold tracking-tight">
            IST Forge, Campus Pulse &amp; Live Rooms
          </h1>
        </div>

        {!isConsentBlocked ? (
          <div
            role="tablist"
            aria-label="Builder Ecosystem Surfaces"
            className="inline-flex border border-crisp bg-elevated p-0.5"
          >
            <button
              type="button"
              role="tab"
              aria-selected={activeTab === "FORGE"}
              data-testid="ecosystem-tab-FORGE"
              onClick={() => setActiveTab("FORGE")}
              className={`flex items-center gap-1.5 px-3 py-1.5 text-xs font-mono transition-colors ${
                activeTab === "FORGE"
                  ? "bg-subtle text-signal border border-signal/50"
                  : "text-muted hover:text-ink border border-transparent"
              }`}
            >
              <GitBranch className="h-3.5 w-3.5" aria-hidden="true" />
              IST FORGE
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={activeTab === "PULSE"}
              data-testid="ecosystem-tab-PULSE"
              onClick={() => setActiveTab("PULSE")}
              className={`flex items-center gap-1.5 px-3 py-1.5 text-xs font-mono transition-colors ${
                activeTab === "PULSE"
                  ? "bg-subtle text-signal border border-signal/50"
                  : "text-muted hover:text-ink border border-transparent"
              }`}
            >
              <Sparkles className="h-3.5 w-3.5" aria-hidden="true" />
              IST PULSE
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={activeTab === "ROOMS"}
              data-testid="ecosystem-tab-ROOMS"
              onClick={() => setActiveTab("ROOMS")}
              className={`flex items-center gap-1.5 px-3 py-1.5 text-xs font-mono transition-colors ${
                activeTab === "ROOMS"
                  ? "bg-subtle text-signal border border-signal/50"
                  : "text-muted hover:text-ink border border-transparent"
              }`}
            >
              <Radio className="h-3.5 w-3.5" aria-hidden="true" />
              LIVE ROOMS
            </button>
          </div>
        ) : null}
      </div>

      {isConsentBlocked ? (
        <NeoCard
          accent="critical"
          data-testid="dpdp-consent-gate"
          className="space-y-3"
        >
          <div className="flex items-center gap-2 text-critical">
            <Lock className="h-5 w-5" aria-hidden="true" />
            <h2 className="text-base font-semibold">
              DPDP Parental Consent Required (India DPDP Rules 10–11)
            </h2>
          </div>
          <p className="text-sm text-muted leading-relaxed">
            Access to IST Pulse Social and Live Rooms is locked for under-18
            accounts until verifiable parental or lawful-guardian consent is
            granted via DigiLocker or Verified Adult Account attestation.
          </p>
          <p className="font-mono text-xs text-critical">
            CODE: DPDP_PARENTAL_CONSENT_REQUIRED // BEHAVIORAL PROFILING:
            DISABLED
          </p>
        </NeoCard>
      ) : (
        <>
          {activeTab === "FORGE" ? (
            <ForgePanel enabled={Boolean(profile)} role={profile?.role} />
          ) : null}

          {activeTab === "PULSE" ? (
            <PulseFeedPanel
              enabled={entitlementsVerified}
              profile={profile}
            />
          ) : null}

          {activeTab === "ROOMS" ? (
            <LiveRoomsShell
              enabled={entitlementsVerified}
              initialRoomId={initialRoomId}
              replicaIndex={initialReplica}
            />
          ) : null}
        </>
      )}
    </div>
  );
}

export default function EcosystemPage() {
  return (
    <Suspense
      fallback={
        <div className="w-full py-8 font-mono text-xs text-muted">
          Loading IST Builder Ecosystem...
        </div>
      }
    >
      <EcosystemContent />
    </Suspense>
  );
}
