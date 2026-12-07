import { describe, expect, it, vi } from "vitest";
import { p256 } from "@noble/curves/nist.js";

vi.mock("expo-secure-store", () => ({
  getItemAsync: vi.fn(async () => null),
  setItemAsync: vi.fn(async () => undefined),
  deleteItemAsync: vi.fn(async () => undefined),
}));
import {
  buildCanonicalCheckinPayload,
  generateDeviceEcdsaKeypair,
  signCheckinPayloadDerB64,
} from "../lib/deviceKeys";
import {
  enqueueOfflineCheckin,
  initOfflineCheckinWalDb,
  listPendingCheckins,
  type SqliteExecutor,
} from "../lib/offlineCheckinQueue";
import {
  BLE_PROXIMITY_MIN_RSSI_DBM,
  isBeaconWithinClassroomProximity,
} from "../lib/bleScanner";

class InMemorySqliteMock implements SqliteExecutor {
  pragmas: string[] = [];
  rows = new Map<
    string,
    {
      idempotency_key: string;
      payload_json: string;
      client_captured_at: string;
      attempts: number;
      last_error: string | null;
    }
  >();

  async execAsync(source: string): Promise<void> {
    this.pragmas.push(source);
  }

  async runAsync(
    source: string,
    params: readonly (string | number | null)[] = []
  ): Promise<unknown> {
    if (source.includes("INSERT OR IGNORE INTO pending_checkins")) {
      const key = String(params[0]);
      if (!this.rows.has(key)) {
        this.rows.set(key, {
          idempotency_key: key,
          payload_json: String(params[1]),
          client_captured_at: String(params[2]),
          attempts: 0,
          last_error: null,
        });
      }
    } else if (source.includes("DELETE FROM pending_checkins")) {
      this.rows.delete(String(params[0]));
    }
    return {};
  }

  async getAllAsync<T>(): Promise<T[]> {
    return Array.from(this.rows.values()) as unknown as T[];
  }
}

describe("Expo SDK 58 Companion Security & WAL Queue", () => {
  it("enables SQLite WAL mode and enqueues idempotent offline check-ins", async () => {
    const db = new InMemorySqliteMock();
    await initOfflineCheckinWalDb(db);
    expect(db.pragmas.join("\n")).toContain("PRAGMA journal_mode = WAL");

    const samplePayload = {
      session_id: "019b0000-0000-7000-8000-000000000099",
      qr_slot: 12345,
      qr_nonce: "nonce-1234",
      qr_hmac: "a".repeat(64),
      idempotency_key: "idem-key-0001",
      device_pubkey_pem: "-----BEGIN PUBLIC KEY-----\nTEST\n-----END PUBLIC KEY-----",
      device_signature_b64: "sig-test-placeholder-1234",
      client_captured_at: new Date().toISOString(),
      is_offline_sync: false,
      ble_beacon_id: "AA:BB:CC:DD:EE:FF",
      ble_rssi: -68,
    };

    await enqueueOfflineCheckin(db, samplePayload);
    await enqueueOfflineCheckin(db, samplePayload); // idempotent duplicate ignored
    const pending = await listPendingCheckins(db);
    expect(pending).toHaveLength(1);
    const first = pending[0];
    expect(first).toBeDefined();
    expect(JSON.parse(first?.payload_json ?? "{}").is_offline_sync).toBe(true);
  });

  it("generates SPKI PEM ECDSA P-256 keys and signs DER payloads", () => {
    const kp = generateDeviceEcdsaKeypair();
    expect(kp.publicKeyPem).toContain("-----BEGIN PUBLIC KEY-----");
    const canonical = buildCanonicalCheckinPayload({
      sessionId: "019b0000-0000-7000-8000-000000000099",
      qrSlot: 42,
      qrNonce: "nonce-xyz",
      idempotencyKey: "idem-xyz",
    });
    const derB64 = signCheckinPayloadDerB64(kp.privateKeyHex, canonical);
    const derBin = atob(derB64);
    const derBytes = new Uint8Array(derBin.length);
    for (let i = 0; i < derBin.length; i += 1) {
      derBytes[i] = derBin.charCodeAt(i);
    }
    const pubBytes = new Uint8Array(kp.privateKeyHex.length / 2);
    for (let i = 0; i < pubBytes.length; i += 1) {
      pubBytes[i] = parseInt(kp.privateKeyHex.slice(i * 2, i * 2 + 2), 16);
    }
    const fullPubBytes = p256.getPublicKey(pubBytes, false);
    expect(
      p256.verify(derBytes, new TextEncoder().encode(canonical), fullPubBytes, {
        prehash: true,
        format: "der",
      })
    ).toBe(true);
  });

  it("enforces -82 dBm classroom BLE RSSI proximity threshold", () => {
    expect(BLE_PROXIMITY_MIN_RSSI_DBM).toBe(-82);
    expect(isBeaconWithinClassroomProximity(-70)).toBe(true);
    expect(isBeaconWithinClassroomProximity(-82)).toBe(true);
    expect(isBeaconWithinClassroomProximity(-83)).toBe(false);
    expect(isBeaconWithinClassroomProximity(null)).toBe(false);
  });
});
