"use client";

import {
  dpdpLiveRoomsEntitlementRouteApiV1IdentityDpdpEntitlementsLiveRoomsGet,
  dpdpPulseEntitlementRouteApiV1IdentityDpdpEntitlementsPulseSocialGet,
} from "@ist-os/contracts";
import { useQuery } from "@tanstack/react-query";
import { Lock, ShieldAlert, Sparkles } from "lucide-react";
import { NeoCard } from "../../../components/primitives/NeoCard";
import { apiClient } from "../../../lib/apiClient";
import { useUserProfile } from "../../../lib/queries";

export default function EcosystemStubPage() {
  const profile = useUserProfile().data;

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

  const showBehavioralRecommendations =
    profile && !profile.is_minor && profile.behavioral_profiling_enabled && !isConsentBlocked;

  return (
    <div className="w-full space-y-6">
      <div className="border-b border-crisp pb-4">
        <p className="font-mono text-xs uppercase tracking-widest text-muted">
          05 // ECOSYSTEM (PHASE 3 STUB)
        </p>
        <h1 className="text-2xl font-semibold tracking-tight">
          IST Forge, Campus Pulse &amp; Live Rooms
        </h1>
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
        <NeoCard accent="signal" data-testid="ecosystem-phase3-stub" className="space-y-3">
          <div className="flex items-center gap-2 text-signal">
            <Sparkles className="h-5 w-5" aria-hidden="true" />
            <h2 className="text-base font-semibold">
              DPDP Entitlements Verified — Phase 4A Ready
            </h2>
          </div>
          <p className="text-sm text-muted">
            Your account satisfies DPDP Rules 10–11 entitlements for Pulse
            Social and Live Rooms. Headless Forgejo + Firecracker CI, cross-campus
            Guilds, and LiveKit + Hocuspocus 4.9.0 rooms unlock in Phase 4A.
          </p>
          {showBehavioralRecommendations ? (
            <div
              data-testid="behavioral-recommendation-widget"
              className="border border-crisp bg-subtle p-3 text-xs font-mono text-muted"
            >
              BUILDER_RECOMMENDATIONS // Adult behavioral ranking enabled for
              Phase 4A Guild discovery.
            </div>
          ) : (
            <div className="border border-crisp bg-subtle p-3 text-xs font-mono text-muted flex items-center gap-2">
              <ShieldAlert className="h-3.5 w-3.5 text-warn" aria-hidden="true" />
              Behavioral recommendation widgets disabled for minor account.
            </div>
          )}
        </NeoCard>
      )}
    </div>
  );
}
