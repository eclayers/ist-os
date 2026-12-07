import {
  apiClient,
  refreshTokenRouteApiV1IdentityAuthRefreshPost,
  type RoleTier,
} from "@ist-os/contracts";
import * as SecureStore from "expo-secure-store";

const REFRESH_KEY = "ist_os_mobile_refresh_token";
const API_BASE_URL =
  process.env.EXPO_PUBLIC_API_ORIGIN ?? "http://localhost:8000";

export interface MobileSession {
  accessToken: string;
  userId: string;
  campusId: string;
  role: RoleTier;
  isMinor: boolean;
}

let currentSession: MobileSession | null = null;
let refreshPromise: Promise<MobileSession | null> | null = null;
let initialized = false;

export function getMobileSession(): MobileSession | null {
  return currentSession;
}

export async function persistMobileTokens(params: {
  access_token: string;
  refresh_token: string;
  user_id: string;
  campus_id: string;
  role: RoleTier;
  is_minor: boolean;
}): Promise<MobileSession> {
  await SecureStore.setItemAsync(REFRESH_KEY, params.refresh_token);
  currentSession = {
    accessToken: params.access_token,
    userId: params.user_id,
    campusId: params.campus_id,
    role: params.role,
    isMinor: params.is_minor,
  };
  return currentSession;
}

export async function clearMobileSession(): Promise<void> {
  currentSession = null;
  await SecureStore.deleteItemAsync(REFRESH_KEY);
}

export async function refreshMobileSessionSingleFlight(): Promise<MobileSession | null> {
  if (refreshPromise) return refreshPromise;
  refreshPromise = (async () => {
    try {
      const refreshToken = await SecureStore.getItemAsync(REFRESH_KEY);
      if (!refreshToken) return null;
      const res = await refreshTokenRouteApiV1IdentityAuthRefreshPost({
        client: apiClient,
        body: { refresh_token: refreshToken },
      });
      if (res.data) {
        return await persistMobileTokens(res.data);
      }
      await clearMobileSession();
      return null;
    } catch {
      await clearMobileSession();
      return null;
    } finally {
      refreshPromise = null;
    }
  })();
  return refreshPromise;
}

export function initMobileApiClient(): void {
  if (initialized) return;
  initialized = true;

  apiClient.setConfig({
    baseUrl: API_BASE_URL,
  });

  apiClient.interceptors.request.use((request) => {
    if (currentSession?.accessToken) {
      const headers = new Headers(request.headers);
      if (!headers.has("Authorization")) {
        headers.set("Authorization", `Bearer ${currentSession.accessToken}`);
      }
      return new Request(request, { headers });
    }
    return request;
  });

  apiClient.interceptors.response.use(async (response, request, opts) => {
    const urlPath = new URL(request.url, API_BASE_URL).pathname;
    if (
      response.status !== 401 ||
      urlPath.startsWith("/api/v1/identity/auth/") ||
      request.headers.get("X-Ist-Retry") === "1"
    ) {
      return response;
    }
    const refreshed = await refreshMobileSessionSingleFlight();
    if (!refreshed || !opts.fetch) return response;

    const retryHeaders = new Headers(request.headers);
    retryHeaders.set("Authorization", `Bearer ${refreshed.accessToken}`);
    retryHeaders.set("X-Ist-Retry", "1");
    return opts.fetch(new Request(request, { headers: retryHeaders }));
  });
}

initMobileApiClient();

export { apiClient };
