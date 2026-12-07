import {
  anonClient,
  apiClient,
  refreshTokenRouteApiV1IdentityAuthRefreshPost,
  type RoleTier,
} from "@ist-os/contracts";

export interface InMemorySession {
  accessToken: string;
  userId: string;
  campusId: string;
  role: RoleTier;
  isMinor: boolean;
  expiresAtMs: number;
}

let currentSession: InMemorySession | null = null;
let refreshPromise: Promise<InMemorySession | null> | null = null;
let lastRefreshStatus = -1;
let interceptorsInitialized = false;
const retryRequestClones = new WeakMap<Request, Request>();

export function getLastRefreshStatus(): number {
  return lastRefreshStatus;
}

const ANON_PULSE_ORIGIN =
  process.env.NEXT_PUBLIC_ANON_PULSE_ORIGIN ?? "http://localhost:8001";

export function getInMemorySession(): InMemorySession | null {
  return currentSession;
}

export function setInMemorySession(params: {
  access_token: string;
  expires_in: number;
  user_id: string;
  campus_id: string;
  role: RoleTier;
  is_minor: boolean;
}): InMemorySession {
  currentSession = {
    accessToken: params.access_token,
    userId: params.user_id,
    campusId: params.campus_id,
    role: params.role,
    isMinor: params.is_minor,
    expiresAtMs: Date.now() + params.expires_in * 1000,
  };
  return currentSession;
}

export function clearInMemorySession(): void {
  currentSession = null;
}

export async function refreshAccessTokenSingleFlight(): Promise<InMemorySession | null> {
  if (refreshPromise) {
    return refreshPromise;
  }
  refreshPromise = (async () => {
    try {
      const res = await refreshTokenRouteApiV1IdentityAuthRefreshPost({
        client: apiClient,
        body: {},
      });
      if (res.data) {
        lastRefreshStatus = 200;
        return setInMemorySession(res.data);
      }
      lastRefreshStatus = res.response.status;
      clearInMemorySession();
      return null;
    } catch {
      lastRefreshStatus = 0;
      clearInMemorySession();
      return null;
    } finally {
      refreshPromise = null;
    }
  })();
  return refreshPromise;
}

export function initApiClients(): void {
  if (interceptorsInitialized) return;
  interceptorsInitialized = true;

  apiClient.setConfig({
    baseUrl: "",
    credentials: "include",
  });

  anonClient.setConfig({
    baseUrl: ANON_PULSE_ORIGIN,
    credentials: "omit",
  });

  apiClient.interceptors.request.use((request) => {
    let finalRequest = request;
    if (currentSession?.accessToken) {
      const headers = new Headers(request.headers);
      if (!headers.has("Authorization")) {
        headers.set("Authorization", `Bearer ${currentSession.accessToken}`);
        finalRequest = new Request(request, { headers });
      }
    }
    if (finalRequest.method !== "GET" && finalRequest.method !== "HEAD") {
      try {
        retryRequestClones.set(finalRequest, finalRequest.clone());
      } catch {
        // Ignore non-cloneable streams
      }
    }
    return finalRequest;
  });

  apiClient.interceptors.response.use(async (response, request, opts) => {
    const clonedForRetry = retryRequestClones.get(request);
    retryRequestClones.delete(request);

    const urlPath = new URL(request.url, "http://localhost").pathname;
    if (
      response.status !== 401 ||
      urlPath.startsWith("/api/v1/identity/auth/") ||
      request.headers.get("X-Ist-Retry") === "1"
    ) {
      return response;
    }

    const refreshed = await refreshAccessTokenSingleFlight();
    if (!refreshed) {
      return response;
    }

    const retryHeaders = new Headers(request.headers);
    retryHeaders.set("Authorization", `Bearer ${refreshed.accessToken}`);
    retryHeaders.set("X-Ist-Retry", "1");

    const transport = opts.fetch;
    if (!transport) {
      return response;
    }
    const baseReq = clonedForRetry ?? request;
    const retriedRequest = new Request(baseReq, { headers: retryHeaders });
    return transport(retriedRequest);
  });
}

initApiClients();

export { anonClient, apiClient };
