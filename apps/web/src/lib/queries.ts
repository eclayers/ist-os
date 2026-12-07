"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  attendanceSimulatorRouteApiV1AttendanceSimulatorGet,
  getMeRouteApiV1IdentityMeGet,
  listAttendanceSessionsRouteApiV1AttendanceSessionsGet,
  listBroadcastsRouteApiV1OpsBroadcastsGet,
  listCoursesRouteApiV1AcademicsCoursesGet,
  listEventsRouteApiV1ArenaEventsGet,
  listTicketsRouteApiV1OpsTicketsGet,
  listVenuesRouteApiV1ArenaVenuesGet,
  resolveTimetableRouteApiV1AcademicsTimetablesResolvePost,
  updatePreferencesRouteApiV1IdentityPreferencesPatch,
  type RoleTier,
  type UpdatePreferencesRequest,
  type UserProfileResponse,
} from "@ist-os/contracts";
import type { RoomId } from "@ist-os/ui-tokens";
import { apiClient, getInMemorySession } from "./apiClient";

export function getAuthorizedRooms(
  role: RoleTier | undefined,
  activeJitScopes: readonly string[] = []
): RoomId[] {
  const rooms: RoomId[] = ["horizon", "attendance", "arena"];
  const isOps =
    role === "CAMPUS_OPS" ||
    role === "HOD_DEAN" ||
    role === "EXEC_MANAGEMENT" ||
    activeJitScopes.includes("OPS_SLA");
  if (isOps) {
    rooms.push("ops");
  }
  rooms.push("ecosystem");
  return rooms;
}

export function useUserProfile(enabled = Boolean(getInMemorySession())) {
  return useQuery({
    queryKey: ["identity", "me"],
    enabled,
    queryFn: async (): Promise<UserProfileResponse> => {
      const res = await getMeRouteApiV1IdentityMeGet({
        client: apiClient,
        throwOnError: true,
      });
      return res.data;
    },
    retry: false,
    staleTime: 60_000,
  });
}

export function useUpdatePreferencesMutation() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (body: UpdatePreferencesRequest) => {
      const res = await updatePreferencesRouteApiV1IdentityPreferencesPatch({
        client: apiClient,
        body,
        throwOnError: true,
      });
      return res.data;
    },
    onSuccess: (data) => {
      queryClient.setQueryData<UserProfileResponse | undefined>(
        ["identity", "me"],
        (prev) =>
          prev
            ? {
                ...prev,
                active_lens: data.active_lens,
                ui_preferences: data.ui_preferences,
              }
            : prev
      );
    },
  });
}

export function useTimetableQuery(enabled: boolean) {
  const today = new Date();
  const fromDate = today.toISOString().slice(0, 10);
  const end = new Date(today.getTime() + 6 * 86_400_000);
  const toDate = end.toISOString().slice(0, 10);

  return useQuery({
    queryKey: ["academics", "timetable", fromDate, toDate],
    enabled,
    queryFn: async () => {
      const res = await resolveTimetableRouteApiV1AcademicsTimetablesResolvePost(
        {
          client: apiClient,
          body: { from_date: fromDate, to_date: toDate },
          throwOnError: true,
        }
      );
      return res.data;
    },
    staleTime: 5 * 60_000,
  });
}

export function useAcademicCatalogQuery(enabled: boolean) {
  return useQuery({
    queryKey: ["academics", "catalog"],
    enabled,
    queryFn: async () => {
      const res = await listCoursesRouteApiV1AcademicsCoursesGet({
        client: apiClient,
        throwOnError: true,
      });
      return res.data;
    },
    staleTime: 5 * 60_000,
  });
}

export function useSimulatorQuery(role: RoleTier | undefined) {
  const isStudent = role === "STUDENT" || role === "CR_LEAD";
  return useQuery({
    queryKey: ["attendance", "simulator"],
    enabled: Boolean(getInMemorySession()) && isStudent,
    queryFn: async () => {
      const res = await attendanceSimulatorRouteApiV1AttendanceSimulatorGet({
        client: apiClient,
        throwOnError: true,
      });
      return res.data;
    },
    staleTime: 60_000,
  });
}

export function useAttendanceSessionsQuery(enabled: boolean) {
  return useQuery({
    queryKey: ["attendance", "sessions"],
    enabled,
    queryFn: async () => {
      const res = await listAttendanceSessionsRouteApiV1AttendanceSessionsGet({
        client: apiClient,
        throwOnError: true,
      });
      return res.data;
    },
    staleTime: 15_000,
  });
}

export function useVenuesQuery(enabled: boolean) {
  return useQuery({
    queryKey: ["arena", "venues"],
    enabled,
    queryFn: async () => {
      const res = await listVenuesRouteApiV1ArenaVenuesGet({
        client: apiClient,
        throwOnError: true,
      });
      return res.data;
    },
    staleTime: 5 * 60_000,
  });
}

export function useEventsQuery(enabled: boolean) {
  return useQuery({
    queryKey: ["arena", "events"],
    enabled,
    queryFn: async () => {
      const res = await listEventsRouteApiV1ArenaEventsGet({
        client: apiClient,
        throwOnError: true,
      });
      return res.data;
    },
    staleTime: 30_000,
  });
}

export function useBroadcastsQuery(enabled: boolean) {
  return useQuery({
    queryKey: ["ops", "broadcasts"],
    enabled,
    queryFn: async () => {
      const res = await listBroadcastsRouteApiV1OpsBroadcastsGet({
        client: apiClient,
        throwOnError: true,
      });
      return res.data;
    },
    staleTime: 30_000,
  });
}

export function useTicketsQuery(enabled: boolean) {
  return useQuery({
    queryKey: ["ops", "tickets"],
    enabled,
    queryFn: async () => {
      const res = await listTicketsRouteApiV1OpsTicketsGet({
        client: apiClient,
        throwOnError: true,
      });
      return res.data;
    },
    staleTime: 15_000,
  });
}
