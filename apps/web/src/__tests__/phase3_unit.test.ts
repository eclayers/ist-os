import { webcrypto } from "node:crypto";
import { describe, expect, it } from "vitest";
import { RSABSSA } from "@cloudflare/blindrsa-ts";
import { simulateCourseStanding } from "../lib/safeBunkMath";

describe("Safe-Bunk Simulator Math Parity", () => {
  it("computes b_safe when above 75% threshold", () => {
    const res = simulateCourseStanding({
      weightedAttended: 18,
      weightedTotal: 20,
      thresholdPct: 75,
      condonationBandMin: 65,
      deltaAttend: 0,
      deltaSkip: 0,
    });
    expect(res.attendancePct).toBe(90);
    expect(res.bSafe).toBe(4);
    expect(res.rNeeded).toBe(0);
    expect(res.bandStatus).toBe("ELIGIBLE");
  });

  it("computes r_needed and CONDONATION_BAND between 65% and 74.99%", () => {
    const res = simulateCourseStanding({
      weightedAttended: 14,
      weightedTotal: 20,
      thresholdPct: 75,
      condonationBandMin: 65,
      deltaAttend: 0,
      deltaSkip: 0,
    });
    expect(res.attendancePct).toBe(70);
    expect(res.bSafe).toBe(0);
    expect(res.rNeeded).toBe(4);
    expect(res.bandStatus).toBe("CONDONATION_BAND");
  });

  it("updates margins dynamically when applying skip/attend deltas", () => {
    const res = simulateCourseStanding({
      weightedAttended: 18,
      weightedTotal: 20,
      thresholdPct: 75,
      condonationBandMin: 65,
      deltaAttend: 0,
      deltaSkip: 5,
    });
    expect(res.attendancePct).toBe(72);
    expect(res.bSafe).toBe(0);
    expect(res.rNeeded).toBe(3);
    expect(res.bandStatus).toBe("CONDONATION_BAND");
  });
});

describe("RFC 9474 RSABSSA-SHA384-PSS Client Crypto", () => {
  it("blinds, blind-signs, unblinds, and verifies deterministically", async () => {
    const suite = RSABSSA.SHA384.PSS.Deterministic();
    const { publicKey, privateKey } = await RSABSSA.SHA384.generateKey({
      modulusLength: 2048,
      publicExponent: new Uint8Array([1, 0, 1]),
    });

    const msg = webcrypto.getRandomValues(new Uint8Array(32));
    const { blindedMsg, inv } = await suite.blind(publicKey, msg);
    const blindSig = await suite.blindSign(privateKey, blindedMsg);
    const sig = await suite.finalize(publicKey, msg, blindSig, inv);

    const verified = await suite.verify(publicKey, sig, msg);
    expect(verified).toBe(true);
  });
});
