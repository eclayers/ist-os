import type { HealthResponse } from "@ist-os/contracts";
import { NEO_SWISS_PALETTE, TYPOGRAPHY_SCALES } from "@ist-os/ui-tokens";

const PHASE_ZERO_CONTRACT_PROOF: Pick<HealthResponse, "service" | "status"> = {
  service: "ist-api",
  status: "ok",
};

export default function SpatialShellPage() {
  return (
    <main
      style={{
        minHeight: "100vh",
        width: "100vw",
        display: "grid",
        placeItems: "center",
        backgroundColor: NEO_SWISS_PALETTE.canvas,
        color: NEO_SWISS_PALETTE.inkPrimary,
        fontFamily: TYPOGRAPHY_SCALES.fontMono,
      }}
    >
      <section>
        <h1>IST OS // PHASE 0 SPATIAL SHELL</h1>
        <p>Contract target: {PHASE_ZERO_CONTRACT_PROOF.service}</p>
      </section>
    </main>
  );
}
