import { p256 } from "@noble/curves/nist.js";

// ASN.1 SubjectPublicKeyInfo header for EC P-256 uncompressed public key (65 bytes)
const P256_SPKI_PREFIX = new Uint8Array([
  0x30, 0x59, 0x30, 0x13, 0x06, 0x07, 0x2a, 0x86, 0x48, 0xce, 0x3d, 0x02,
  0x01, 0x06, 0x08, 0x2a, 0x86, 0x48, 0xce, 0x3d, 0x03, 0x01, 0x07, 0x03,
  0x42, 0x00,
]);

export interface HardwareDeviceKeypair {
  privateKeyHex: string;
  publicKeyPem: string;
}

function bytesToHex(bytes: Uint8Array): string {
  return Array.from(bytes)
    .map((b) => b.toString(16).padStart(2, "0"))
    .join("");
}

function hexToBytes(hex: string): Uint8Array {
  const out = new Uint8Array(hex.length / 2);
  for (let i = 0; i < out.length; i += 1) {
    out[i] = parseInt(hex.slice(i * 2, i * 2 + 2), 16);
  }
  return out;
}

function bytesToBase64(bytes: Uint8Array): string {
  const chars =
    "ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/";
  let out = "";
  for (let i = 0; i < bytes.length; i += 3) {
    const a = bytes[i] ?? 0;
    const b = bytes[i + 1] ?? 0;
    const c = bytes[i + 2] ?? 0;
    const triplet = (a << 16) | (b << 8) | c;
    out += chars[(triplet >> 18) & 63];
    out += chars[(triplet >> 12) & 63];
    out += i + 1 < bytes.length ? chars[(triplet >> 6) & 63] : "=";
    out += i + 2 < bytes.length ? chars[triplet & 63] : "=";
  }
  return out;
}

export function spkiPublicKeyToPem(uncompressedPubKey: Uint8Array): string {
  const spki = new Uint8Array(
    P256_SPKI_PREFIX.length + uncompressedPubKey.length
  );
  spki.set(P256_SPKI_PREFIX, 0);
  spki.set(uncompressedPubKey, P256_SPKI_PREFIX.length);
  const b64 = bytesToBase64(spki);
  const lines = b64.match(/.{1,64}/g)?.join("\n") ?? b64;
  return `-----BEGIN PUBLIC KEY-----\n${lines}\n-----END PUBLIC KEY-----`;
}

export function generateDeviceEcdsaKeypair(): HardwareDeviceKeypair {
  const { secretKey } = p256.keygen();
  const uncompressedPub = p256.getPublicKey(secretKey, false);
  return {
    privateKeyHex: bytesToHex(secretKey),
    publicKeyPem: spkiPublicKeyToPem(uncompressedPub),
  };
}

export function buildCanonicalCheckinPayload(params: {
  sessionId: string;
  qrSlot: number;
  qrNonce: string;
  idempotencyKey: string;
}): string {
  return `${params.sessionId}:${params.qrSlot}:${params.qrNonce}:${params.idempotencyKey}`;
}

export function signCheckinPayloadDerB64(
  privateKeyHex: string,
  canonicalPayload: string
): string {
  const msgBytes = new TextEncoder().encode(canonicalPayload);
  const secretBytes = hexToBytes(privateKeyHex);
  const derSig = p256.sign(msgBytes, secretBytes, {
    prehash: true,
    lowS: true,
    format: "der",
  });
  return bytesToBase64(derSig);
}

export async function getOrCreateHardwareDeviceKeypair(): Promise<HardwareDeviceKeypair> {
  const SecureStore = await import("expo-secure-store");
  const privKeyStorage = "ist_os_device_ecdsa_priv_hex";
  const pubKeyStorage = "ist_os_device_ecdsa_pub_pem";

  const existingPriv = await SecureStore.getItemAsync(privKeyStorage);
  const existingPub = await SecureStore.getItemAsync(pubKeyStorage);
  if (existingPriv && existingPub) {
    return { privateKeyHex: existingPriv, publicKeyPem: existingPub };
  }

  const fresh = generateDeviceEcdsaKeypair();
  await SecureStore.setItemAsync(privKeyStorage, fresh.privateKeyHex);
  await SecureStore.setItemAsync(pubKeyStorage, fresh.publicKeyPem);
  return fresh;
}
