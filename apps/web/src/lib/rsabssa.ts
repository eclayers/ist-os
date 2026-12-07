import { RSABSSA } from "@cloudflare/blindrsa-ts";

function pemToSpkiBytes(pem: string): Uint8Array<ArrayBuffer> {
  const b64 = pem
    .replace(/-----BEGIN PUBLIC KEY-----/g, "")
    .replace(/-----END PUBLIC KEY-----/g, "")
    .replace(/\s+/g, "");
  const binary = atob(b64);
  const buffer = new ArrayBuffer(binary.length);
  const bytes = new Uint8Array(buffer);
  for (let i = 0; i < binary.length; i += 1) {
    bytes[i] = binary.charCodeAt(i);
  }
  return bytes;
}

export function bytesToBase64(bytes: Uint8Array): string {
  let binary = "";
  for (let i = 0; i < bytes.length; i += 1) {
    binary += String.fromCharCode(bytes[i] ?? 0);
  }
  return btoa(binary);
}

export function base64ToBytes(b64: string): Uint8Array {
  const binary = atob(b64);
  const bytes = new Uint8Array(binary.length);
  for (let i = 0; i < binary.length; i += 1) {
    bytes[i] = binary.charCodeAt(i);
  }
  return bytes;
}

export interface BlindTokenState {
  publicKey: CryptoKey;
  tokenBytes: Uint8Array;
  blindedMessageB64: string;
  inv: Uint8Array;
}

export async function prepareBlindTokenCommitment(
  publicKeyPem: string
): Promise<BlindTokenState> {
  const spki = pemToSpkiBytes(publicKeyPem);
  const publicKey = await crypto.subtle.importKey(
    "spki",
    spki,
    { name: "RSA-PSS", hash: "SHA-384" },
    true,
    ["verify"]
  );

  const tokenBytes = crypto.getRandomValues(new Uint8Array(32));
  const suite = RSABSSA.SHA384.PSS.Deterministic();
  const { blindedMsg, inv } = await suite.blind(publicKey, tokenBytes);

  return {
    publicKey,
    tokenBytes,
    blindedMessageB64: bytesToBase64(blindedMsg),
    inv,
  };
}

export async function unblindSignedToken(
  state: BlindTokenState,
  blindSignatureB64: string
): Promise<{ tokenB64: string; signatureB64: string }> {
  const suite = RSABSSA.SHA384.PSS.Deterministic();
  const blindSigBytes = base64ToBytes(blindSignatureB64);
  const signatureBytes = await suite.finalize(
    state.publicKey,
    state.tokenBytes,
    blindSigBytes,
    state.inv
  );
  return {
    tokenB64: bytesToBase64(state.tokenBytes),
    signatureB64: bytesToBase64(signatureBytes),
  };
}
