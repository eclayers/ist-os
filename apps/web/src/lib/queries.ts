"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  activateKaraokeStageRouteApiV1RoomsRoomIdKaraokeStageItemIdActivatePost,
  addKaraokeQueueRouteApiV1RoomsRoomIdKaraokeQueuePost,
  attendanceCheckinRouteApiV1AttendanceCheckinPost,
  attendanceSimulatorRouteApiV1AttendanceSimulatorGet,
  copilotExecuteRouteApiV1AiCopilotExecutePost,
  copilotPlanRouteApiV1AiCopilotPlanPost,
  createGuildRouteApiV1PulseGuildsPost,
  createPulsePostRouteApiV1PulsePostsPost,
  createRoomRouteApiV1RoomsPost,
  getMeRouteApiV1IdentityMeGet,
  getPulseFeedRouteApiV1PulseFeedGet,
  joinGuildRouteApiV1PulseGuildsGuildIdJoinPost,
  joinRoomRouteApiV1RoomsRoomIdJoinPost,
  listAttendanceSessionsRouteApiV1AttendanceSessionsGet,
  listBatchStudentsRouteApiV1AcademicsBatchesBatchIdStudentsGet,
  listBroadcastsRouteApiV1OpsBroadcastsGet,
  listCoursesRouteApiV1AcademicsCoursesGet,
  listEventsRouteApiV1ArenaEventsGet,
  listForgeWorkspaceRouteApiV1ForgeReposGet,
  listGuildsRouteApiV1PulseGuildsGet,
  listKaraokeQueueRouteApiV1RoomsRoomIdKaraokeQueueGet,
  listRadarBriefsRouteApiV1AiRadarBriefsGet,
  listRoomsRouteApiV1RoomsGet,
  listTicketsRouteApiV1OpsTicketsGet,
  listVenuesRouteApiV1ArenaVenuesGet,
  mirrorGithubRouteApiV1ForgeReposRepoIdMirrorPost,
  ocrExtractRouteApiV1AiOcrExtractPost,
  provisionRepoRouteApiV1ForgeReposProvisionPost,
  prRubricRouteApiV1ForgePrsPrIdRubricPost,
  pulseMatchmakingRouteApiV1PulseMatchmakingGet,
  ragQueryRouteApiV1AiRagQueryPost,
  resolveTimetableRouteApiV1AcademicsTimetablesResolvePost,
  sandboxGradeRouteApiV1ForgeReposRepoIdGradePost,
  switchRoomModeRouteApiV1RoomsRoomIdModePatch,
  updatePreferencesRouteApiV1IdentityPreferencesPatch,
  updateRoomClockRouteApiV1RoomsRoomIdClockPost,
  type CopilotExecuteRequest,
  type CopilotPlanRequest,
  type CreateGuildRequest,
  type CreatePulsePostRequest,
  type CreateRoomRequest,
  type GitHubMirrorRequest,
  type KaraokeQueueAddRequest,
  type OcrExtractRequest,
  type ProvisionRepoRequest,
  type PrRubricRequest,
  type RagQueryRequest,
  type RoleTier,
  type RoomClockUpdateRequest,
  type RoomSummary,
  type SandboxGradeRequest,
  type UpdatePreferencesRequest,
  type UserProfileResponse,
} from "@ist-os/contracts";
import type { OperationalLens, RoomId } from "@ist-os/ui-tokens";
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

export function useBatchStudentsQuery(
  batchId: string | undefined,
  enabled: boolean
) {
  return useQuery({
    queryKey: ["academics", "batch-students", batchId ?? ""],
    enabled: enabled && Boolean(batchId),
    queryFn: async () => {
      const res =
        await listBatchStudentsRouteApiV1AcademicsBatchesBatchIdStudentsGet({
          client: apiClient,
          path: { batch_id: batchId ?? "" },
          throwOnError: true,
        });
      return res.data;
    },
    staleTime: 60_000,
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

export function useWebQrCheckinMutation() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (payload: {
      session_id: string;
      qr_slot: number;
      qr_hmac: string;
    }) => {
      const suffix =
        typeof crypto !== "undefined" && typeof crypto.randomUUID === "function"
          ? crypto.randomUUID()
          : `${Date.now()}-${Math.random().toString(16).slice(2, 10)}`;
      const res = await attendanceCheckinRouteApiV1AttendanceCheckinPost({
        client: apiClient,
        body: {
          session_id: payload.session_id,
          qr_slot: payload.qr_slot,
          qr_nonce: `webqr-${suffix}`,
          qr_hmac: payload.qr_hmac,
          idempotency_key: `webqr-${payload.session_id}-${payload.qr_slot}-${suffix}`,
          channel: "WEB_QR",
          client_captured_at: new Date().toISOString(),
          is_offline_sync: false,
        },
        throwOnError: true,
      });
      return res.data;
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["attendance", "simulator"] });
      void queryClient.invalidateQueries({ queryKey: ["attendance", "sessions"] });
    },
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

// --- Phase 4A: IST Forge, IST Pulse & Multi-Mode Live Rooms ---

export function useForgeWorkspaceQuery(enabled: boolean) {
  return useQuery({
    queryKey: ["forge", "workspace"],
    enabled,
    queryFn: async () => {
      const res = await listForgeWorkspaceRouteApiV1ForgeReposGet({
        client: apiClient,
        throwOnError: true,
      });
      return res.data;
    },
    staleTime: 15_000,
  });
}

export function useProvisionRepoMutation() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (body: ProvisionRepoRequest) => {
      const res = await provisionRepoRouteApiV1ForgeReposProvisionPost({
        client: apiClient,
        body,
        throwOnError: true,
      });
      return res.data;
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["forge", "workspace"] });
    },
  });
}

export function useSandboxGradeMutation() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (params: { repoId: string; body: SandboxGradeRequest }) => {
      const res = await sandboxGradeRouteApiV1ForgeReposRepoIdGradePost({
        client: apiClient,
        path: { repo_id: params.repoId },
        body: params.body,
        throwOnError: true,
      });
      return res.data;
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["forge", "workspace"] });
    },
  });
}

export function usePrRubricMutation() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (params: { prId: number; body: PrRubricRequest }) => {
      const res = await prRubricRouteApiV1ForgePrsPrIdRubricPost({
        client: apiClient,
        path: { pr_id: params.prId },
        body: params.body,
        throwOnError: true,
      });
      return res.data;
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["forge", "workspace"] });
    },
  });
}

export function useMirrorGithubMutation() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (params: { repoId: string; body: GitHubMirrorRequest }) => {
      const res = await mirrorGithubRouteApiV1ForgeReposRepoIdMirrorPost({
        client: apiClient,
        path: { repo_id: params.repoId },
        body: params.body,
        throwOnError: true,
      });
      return res.data;
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["forge", "workspace"] });
    },
  });
}

export function useGuildsQuery(enabled: boolean) {
  return useQuery({
    queryKey: ["pulse", "guilds"],
    enabled,
    retry: false,
    queryFn: async () => {
      const res = await listGuildsRouteApiV1PulseGuildsGet({
        client: apiClient,
        throwOnError: true,
      });
      return res.data;
    },
    staleTime: 30_000,
  });
}

export function useCreateGuildMutation() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (body: CreateGuildRequest) => {
      const res = await createGuildRouteApiV1PulseGuildsPost({
        client: apiClient,
        body,
        throwOnError: true,
      });
      return res.data;
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["pulse", "guilds"] });
    },
  });
}

export function useJoinGuildMutation() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (guildId: string) => {
      const res = await joinGuildRouteApiV1PulseGuildsGuildIdJoinPost({
        client: apiClient,
        path: { guild_id: guildId },
        throwOnError: true,
      });
      return res.data;
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["pulse", "guilds"] });
    },
  });
}

export function usePulseFeedQuery(
  enabled: boolean,
  filters: {
    campus?: string;
    guildId?: string | null;
    postType?: string | null;
    lens?: OperationalLens;
    mode?: string;
  }
) {
  return useQuery({
    queryKey: [
      "pulse",
      "feed",
      filters.campus ?? "ALL",
      filters.guildId ?? null,
      filters.postType ?? null,
      filters.lens ?? "DEFAULT",
      filters.mode ?? "chronological",
    ],
    enabled,
    retry: false,
    queryFn: async () => {
      const res = await getPulseFeedRouteApiV1PulseFeedGet({
        client: apiClient,
        query: {
          campus: filters.campus && filters.campus !== "ALL" ? filters.campus : undefined,
          guild_id: filters.guildId ?? undefined,
          post_type: filters.postType ?? undefined,
          lens: filters.lens,
          mode: filters.mode ?? "chronological",
        },
        throwOnError: true,
      });
      return res.data;
    },
    staleTime: 10_000,
  });
}

export function useCreatePulsePostMutation() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (body: CreatePulsePostRequest) => {
      const res = await createPulsePostRouteApiV1PulsePostsPost({
        client: apiClient,
        body,
        throwOnError: true,
      });
      return res.data;
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["pulse"] });
    },
  });
}

export function usePulseMatchmakingQuery(enabled: boolean, q = "systems rust python react") {
  return useQuery({
    queryKey: ["pulse", "matchmaking", q],
    enabled,
    retry: false,
    queryFn: async () => {
      const res = await pulseMatchmakingRouteApiV1PulseMatchmakingGet({
        client: apiClient,
        query: { q },
        throwOnError: true,
      });
      return res.data;
    },
    staleTime: 60_000,
  });
}

export function useRoomsListQuery(enabled: boolean) {
  return useQuery({
    queryKey: ["rooms", "list"],
    enabled,
    retry: false,
    queryFn: async () => {
      const res = await listRoomsRouteApiV1RoomsGet({
        client: apiClient,
        throwOnError: true,
      });
      return res.data;
    },
    staleTime: 10_000,
  });
}

export function useCreateRoomMutation() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (body: CreateRoomRequest) => {
      const res = await createRoomRouteApiV1RoomsPost({
        client: apiClient,
        body,
        throwOnError: true,
      });
      return res.data;
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["rooms", "list"] });
    },
  });
}

export function useJoinRoomMutation() {
  return useMutation({
    mutationFn: async (roomId: string) => {
      const res = await joinRoomRouteApiV1RoomsRoomIdJoinPost({
        client: apiClient,
        path: { room_id: roomId },
        throwOnError: true,
      });
      return res.data;
    },
  });
}

export function useSwitchRoomModeMutation() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (params: {
      roomId: string;
      activeMode: RoomSummary["active_mode"];
    }) => {
      const res = await switchRoomModeRouteApiV1RoomsRoomIdModePatch({
        client: apiClient,
        path: { room_id: params.roomId },
        body: { active_mode: params.activeMode },
        throwOnError: true,
      });
      return res.data;
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["rooms", "list"] });
    },
  });
}

export function useKaraokeQueueQuery(roomId: string | null, enabled: boolean) {
  return useQuery({
    queryKey: ["rooms", roomId, "karaoke-queue"],
    enabled: Boolean(roomId) && enabled,
    queryFn: async () => {
      const res = await listKaraokeQueueRouteApiV1RoomsRoomIdKaraokeQueueGet({
        client: apiClient,
        path: { room_id: roomId ?? "" },
        throwOnError: true,
      });
      return res.data;
    },
    staleTime: 5_000,
  });
}

export function useAddKaraokeQueueMutation(roomId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (body: KaraokeQueueAddRequest) => {
      const res = await addKaraokeQueueRouteApiV1RoomsRoomIdKaraokeQueuePost({
        client: apiClient,
        path: { room_id: roomId },
        body,
        throwOnError: true,
      });
      return res.data;
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({
        queryKey: ["rooms", roomId, "karaoke-queue"],
      });
    },
  });
}

export function useActivateKaraokeStageMutation(roomId: string) {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (itemId: string) => {
      const res =
        await activateKaraokeStageRouteApiV1RoomsRoomIdKaraokeStageItemIdActivatePost(
          {
            client: apiClient,
            path: { room_id: roomId, item_id: itemId },
            throwOnError: true,
          }
        );
      return res.data;
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({
        queryKey: ["rooms", roomId, "karaoke-queue"],
      });
    },
  });
}

export function useUpdateRoomClockMutation(roomId: string) {
  return useMutation({
    mutationFn: async (body: RoomClockUpdateRequest) => {
      const res = await updateRoomClockRouteApiV1RoomsRoomIdClockPost({
        client: apiClient,
        path: { room_id: roomId },
        body,
        throwOnError: true,
      });
      return res.data;
    },
  });
}

// --- Phase 4B: Ambient AI Copilot, Policy RAG, Multimodal OCR & Predictive Radar ---

export function useCopilotPlanMutation() {
  return useMutation({
    mutationFn: async (body: CopilotPlanRequest) => {
      const res = await copilotPlanRouteApiV1AiCopilotPlanPost({
        client: apiClient,
        body,
        throwOnError: true,
      });
      return res.data;
    },
  });
}

export function useCopilotExecuteMutation() {
  const queryClient = useQueryClient();
  return useMutation({
    mutationFn: async (body: CopilotExecuteRequest) => {
      const res = await copilotExecuteRouteApiV1AiCopilotExecutePost({
        client: apiClient,
        body,
        throwOnError: true,
      });
      return res.data;
    },
    onSuccess: () => {
      void queryClient.invalidateQueries({ queryKey: ["ops"] });
      void queryClient.invalidateQueries({ queryKey: ["arena"] });
      void queryClient.invalidateQueries({ queryKey: ["attendance"] });
    },
  });
}

export function useRagQueryMutation() {
  return useMutation({
    mutationFn: async (body: RagQueryRequest) => {
      const res = await ragQueryRouteApiV1AiRagQueryPost({
        client: apiClient,
        body,
        throwOnError: true,
      });
      return res.data;
    },
  });
}

export function useOcrExtractMutation() {
  return useMutation({
    mutationFn: async (body: OcrExtractRequest) => {
      const res = await ocrExtractRouteApiV1AiOcrExtractPost({
        client: apiClient,
        body,
        throwOnError: true,
      });
      return res.data;
    },
  });
}

export function useRadarBriefsQuery(enabled: boolean) {
  return useQuery({
    queryKey: ["ai", "radar", "briefs"],
    enabled,
    retry: false,
    queryFn: async () => {
      const res = await listRadarBriefsRouteApiV1AiRadarBriefsGet({
        client: apiClient,
        throwOnError: true,
      });
      return res.data;
    },
    staleTime: 60_000,
  });
}
