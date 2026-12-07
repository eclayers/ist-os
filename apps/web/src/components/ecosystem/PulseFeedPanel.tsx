"use client";

import type { UserProfileResponse } from "@ist-os/contracts";
import {
  BellOff,
  Compass,
  GitCommit,
  ShieldAlert,
  Sparkles,
  Users,
} from "lucide-react";
import { useCallback, useState } from "react";
import {
  useCreateGuildMutation,
  useCreatePulsePostMutation,
  useForgeWorkspaceQuery,
  useGuildsQuery,
  useJoinGuildMutation,
  usePulseFeedQuery,
  usePulseMatchmakingQuery,
} from "../../lib/queries";
import { usePulseEventsStream } from "../../lib/realtime";
import { useSpatialStore } from "../../stores/spatialStore";
import { NeoCard } from "../primitives/NeoCard";

const CAMPUSES = ["ALL", "PNE-DYPU", "BLR-HQ", "HYD-01"] as const;

export function PulseFeedPanel({
  enabled,
  profile,
}: {
  enabled: boolean;
  profile: UserProfileResponse | undefined;
}) {
  const activeLens = useSpatialStore((s) => s.activeLens);
  const incrementSuppressedCount = useSpatialStore(
    (s) => s.incrementSuppressedCount
  );

  const [campusFilter, setCampusFilter] = useState<string>("ALL");
  const [selectedGuildId, setSelectedGuildId] = useState<string | null>(null);
  const [postTypeFilter, setPostTypeFilter] = useState<string | null>(null);
  const [feedMode, setFeedMode] = useState<"chronological" | "matchmaking">(
    "chronological"
  );

  const [postType, setPostType] = useState<
    "SHIPPED" | "TEARDOWN_TIL" | "LOOKING_FOR_BUILDERS" | "CAMPUS_CULTURE"
  >("LOOKING_FOR_BUILDERS");
  const [title, setTitle] = useState("");
  const [bodyMd, setBodyMd] = useState("");
  const [linkedRepoId, setLinkedRepoId] = useState<string>("");
  const [lfbRoles, setLfbRoles] = useState("Rust, React 19, Systems");
  const [isAcademicSafe, setIsAcademicSafe] = useState(false);

  const [guildName, setGuildName] = useState("");
  const [guildDesc, setGuildDesc] = useState("");

  const guildsQuery = useGuildsQuery(enabled);
  const forgeQuery = useForgeWorkspaceQuery(enabled);
  const feedQuery = usePulseFeedQuery(enabled, {
    campus: campusFilter,
    guildId: selectedGuildId,
    postType: postTypeFilter,
    lens: activeLens,
    mode: feedMode,
  });

  const canProfileAdults = Boolean(
    profile && !profile.is_minor && profile.behavioral_profiling_enabled
  );
  const matchmakingQuery = usePulseMatchmakingQuery(
    enabled && canProfileAdults && activeLens !== "EXAM_FOCUS"
  );

  const createPostMut = useCreatePulsePostMutation();
  const createGuildMut = useCreateGuildMutation();
  const joinGuildMut = useJoinGuildMutation();

  const onSuppressed = useCallback(() => {
    incrementSuppressedCount();
  }, [incrementSuppressedCount]);

  usePulseEventsStream(enabled, onSuppressed);

  const guilds = guildsQuery.data?.guilds ?? [];
  const posts = feedQuery.data?.posts ?? [];
  const repos = forgeQuery.data?.repositories ?? [];

  const handlePublish = (e: React.FormEvent) => {
    e.preventDefault();
    if (!title.trim() || !bodyMd.trim()) return;
    createPostMut.mutate(
      {
        post_type: postType,
        title: title.trim(),
        body_md: bodyMd.trim(),
        guild_id: selectedGuildId ?? undefined,
        linked_repo_id: linkedRepoId || undefined,
        lfb_roles_needed:
          postType === "LOOKING_FOR_BUILDERS"
            ? lfbRoles
                .split(",")
                .map((s) => s.trim())
                .filter(Boolean)
            : [],
        is_academic_safe: isAcademicSafe,
        is_cross_campus: true,
      },
      {
        onSuccess: () => {
          setTitle("");
          setBodyMd("");
        },
      }
    );
  };

  return (
    <div className="grid grid-cols-1 lg:grid-cols-3 gap-6" data-testid="pulse-panel">
      <section className="lg:col-span-2 space-y-4">
        {activeLens === "EXAM_FOCUS" || feedQuery.data?.exam_focus_muted ? (
          <NeoCard
            accent="warn"
            data-testid="pulse-exam-muted-banner"
            className="flex items-center justify-between gap-3 py-3"
          >
            <div className="flex items-center gap-2 text-xs font-mono text-warn">
              <BellOff className="h-4 w-4" aria-hidden="true" />
              <span>
                EXAM_FOCUS LENS ACTIVE — Non-academic posts &amp; Guild push
                notifications muted (is_academic_safe = true only).
              </span>
            </div>
          </NeoCard>
        ) : null}

        {!canProfileAdults ? (
          <div
            data-testid="pulse-minor-chronological-banner"
            className="border border-crisp bg-subtle px-4 py-2.5 text-xs font-mono text-muted flex items-center gap-2"
          >
            <ShieldAlert className="h-4 w-4 text-warn" aria-hidden="true" />
            <span>
              DPDP RULE 10 PROTECTION: Strictly reverse-chronological Guild &amp;
              course feeds (zero behavioral profiling or vector ranking).
            </span>
          </div>
        ) : null}

        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-crisp pb-3">
          <div className="flex flex-wrap items-center gap-1.5" role="group" aria-label="Campus Filter">
            {CAMPUSES.map((c) => (
              <button
                key={c}
                type="button"
                data-testid={`pulse-campus-filter-${c}`}
                onClick={() => setCampusFilter(c)}
                className={`px-2.5 py-1 text-xs font-mono border transition-colors ${
                  campusFilter === c
                    ? "border-signal bg-subtle text-signal"
                    : "border-crisp bg-canvas text-muted hover:text-ink"
                }`}
              >
                {c}
              </button>
            ))}
          </div>

          <div className="flex items-center gap-2">
            <select
              value={postTypeFilter ?? ""}
              onChange={(e) => setPostTypeFilter(e.target.value || null)}
              aria-label="Filter by Post Type"
              className="border border-crisp bg-canvas px-2.5 py-1 text-xs font-mono text-ink"
            >
              <option value="">ALL TYPES</option>
              <option value="SHIPPED">SHIPPED</option>
              <option value="LOOKING_FOR_BUILDERS">LOOKING_FOR_BUILDERS</option>
              <option value="TEARDOWN_TIL">TEARDOWN_TIL</option>
              <option value="CAMPUS_CULTURE">CAMPUS_CULTURE</option>
            </select>

            {canProfileAdults && activeLens !== "EXAM_FOCUS" ? (
              <button
                type="button"
                data-testid="pulse-toggle-matchmaking-btn"
                onClick={() =>
                  setFeedMode((m) =>
                    m === "chronological" ? "matchmaking" : "chronological"
                  )
                }
                className={`px-2.5 py-1 text-xs font-mono border ${
                  feedMode === "matchmaking"
                    ? "border-signal bg-signal/15 text-signal"
                    : "border-crisp bg-canvas text-muted hover:text-ink"
                }`}
              >
                {feedMode === "matchmaking" ? "HNSW_MATCH" : "CHRONO"}
              </button>
            ) : null}
          </div>
        </div>

        <NeoCard className="space-y-3">
          <h2 className="text-sm font-semibold">Publish Builder Post</h2>
          <form
            onSubmit={handlePublish}
            data-testid="pulse-composer"
            className="space-y-3"
          >
            <div className="grid grid-cols-1 sm:grid-cols-3 gap-2">
              <select
                value={postType}
                onChange={(e) =>
                  setPostType(
                    e.target.value as
                      | "SHIPPED"
                      | "TEARDOWN_TIL"
                      | "LOOKING_FOR_BUILDERS"
                      | "CAMPUS_CULTURE"
                  )
                }
                aria-label="Pulse Post Type"
                data-testid="pulse-post-type-select"
                className="border border-crisp bg-canvas px-3 py-2 text-xs font-mono"
              >
                <option value="LOOKING_FOR_BUILDERS">LOOKING_FOR_BUILDERS</option>
                <option value="SHIPPED">SHIPPED</option>
                <option value="TEARDOWN_TIL">TEARDOWN_TIL</option>
                <option value="CAMPUS_CULTURE">CAMPUS_CULTURE</option>
              </select>
              <input
                type="text"
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                data-testid="pulse-title-input"
                placeholder="Headline (e.g. Building Rust WASM Judge — Need BLR/HYD Frontend)"
                className="sm:col-span-2 border border-crisp bg-canvas px-3 py-2 text-xs text-ink"
              />
            </div>

            <textarea
              rows={2}
              value={bodyMd}
              onChange={(e) => setBodyMd(e.target.value)}
              data-testid="pulse-body-input"
              placeholder="Technical details, architecture notes, or squad pitch..."
              className="w-full border border-crisp bg-canvas p-3 text-xs text-ink"
            />

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
              <select
                value={linkedRepoId}
                onChange={(e) => setLinkedRepoId(e.target.value)}
                aria-label="Attach IST Forge Repository"
                data-testid="pulse-linked-repo-select"
                className="border border-crisp bg-canvas px-3 py-1.5 text-xs font-mono"
              >
                <option value="">Optional: Attach IST Forge Repo</option>
                {repos.map((r) => (
                  <option key={r.id} value={r.id}>
                    {r.repo_full_name} ({r.latest_ci_status ?? "PENDING"})
                  </option>
                ))}
              </select>

              {postType === "LOOKING_FOR_BUILDERS" ? (
                <input
                  type="text"
                  value={lfbRoles}
                  onChange={(e) => setLfbRoles(e.target.value)}
                  data-testid="pulse-lfb-roles-input"
                  aria-label="Roles Needed"
                  placeholder="Roles needed (comma separated)"
                  className="border border-crisp bg-canvas px-3 py-1.5 text-xs font-mono"
                />
              ) : null}
            </div>

            <div className="flex flex-wrap items-center justify-between gap-3">
              <label className="flex items-center gap-2 text-xs font-mono text-muted cursor-pointer">
                <input
                  type="checkbox"
                  checked={isAcademicSafe}
                  onChange={(e) => setIsAcademicSafe(e.target.checked)}
                  data-testid="pulse-academic-safe-checkbox"
                />
                <span>Academic-Safe (visible in EXAM_FOCUS lens)</span>
              </label>
              <button
                type="submit"
                disabled={createPostMut.isPending}
                data-testid="pulse-submit-btn"
                className="border border-signal bg-signal/15 px-4 py-1.5 text-xs font-mono text-signal hover:bg-signal/25"
              >
                {createPostMut.isPending ? "PUBLISHING..." : "PUBLISH TO PULSE"}
              </button>
            </div>
          </form>
        </NeoCard>

        <div className="space-y-3" data-testid="pulse-feed-list">
          {posts.length === 0 ? (
            <NeoCard>
              <p className="text-xs font-mono text-muted">
                No Pulse posts match the active campus/lens filter.
              </p>
            </NeoCard>
          ) : (
            posts.map((post) => (
              <NeoCard
                key={post.id}
                data-testid={`pulse-post-card-${post.id}`}
                data-academic-safe={String(post.is_academic_safe)}
                className="space-y-3"
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex items-center gap-2">
                    <span className="font-mono text-[11px] border border-signal/40 bg-signal/10 px-2 py-0.5 text-signal">
                      {post.post_type}
                    </span>
                    <span className="font-mono text-[11px] text-muted">
                      {post.author_campus_code || "IST"} //{" "}
                      {post.author_display_name}
                    </span>
                  </div>
                  <span className="font-mono text-[10px] text-muted">
                    {post.is_academic_safe ? "ACADEMIC_SAFE" : "SOCIAL"}
                  </span>
                </div>

                <h3 className="text-base font-semibold">{post.title}</h3>
                <p className="text-xs text-muted whitespace-pre-line">
                  {post.body_md}
                </p>

                {post.lfb_roles_needed.length > 0 ? (
                  <div className="flex flex-wrap gap-1.5">
                    {post.lfb_roles_needed.map((roleTag) => (
                      <span
                        key={roleTag}
                        className="font-mono text-[11px] border border-warn/40 bg-warn/10 px-2 py-0.5 text-warn"
                      >
                        NEEDED: {roleTag}
                      </span>
                    ))}
                  </div>
                ) : null}

                {post.forge_telemetry ? (
                  <div
                    data-testid={`pulse-forge-telemetry-${post.id}`}
                    className="border border-crisp bg-subtle px-3 py-2 flex flex-wrap items-center justify-between gap-2 text-xs font-mono"
                  >
                    <span className="flex items-center gap-1.5 text-ink">
                      <GitCommit className="h-3.5 w-3.5 text-signal" aria-hidden="true" />
                      {post.forge_telemetry.repo_full_name}
                    </span>
                    <span className="text-signal">
                      CI: {post.forge_telemetry.latest_ci_status ?? "PENDING"}
                      {post.forge_telemetry.latest_commit_sha
                        ? ` // ${post.forge_telemetry.latest_commit_sha.slice(0, 8)}`
                        : ""}
                    </span>
                  </div>
                ) : null}
              </NeoCard>
            ))
          )}
        </div>
      </section>

      <section aria-label="Guilds and Matchmaking" className="space-y-4">
        <NeoCard className="space-y-3" data-testid="pulse-guilds-strip">
          <h3 className="font-mono text-xs uppercase tracking-wider text-muted flex items-center gap-2">
            <Users className="h-3.5 w-3.5 text-signal" aria-hidden="true" />
            Cross-Campus Guilds ({guilds.length})
          </h3>
          <div className="space-y-2">
            {guilds.map((g) => (
              <div
                key={g.id}
                className="border border-crisp bg-canvas p-2.5 flex items-center justify-between gap-2"
              >
                <button
                  type="button"
                  onClick={() =>
                    setSelectedGuildId((cur) => (cur === g.id ? null : g.id))
                  }
                  className="text-left"
                >
                  <p className="text-xs font-semibold text-ink">{g.name}</p>
                  <p className="font-mono text-[10px] text-muted">
                    {g.member_count} builders
                  </p>
                </button>
                <button
                  type="button"
                  onClick={() => joinGuildMut.mutate(g.id)}
                  className="border border-crisp px-2 py-1 text-[11px] font-mono hover:border-signal"
                >
                  {g.is_member ? "JOINED" : "JOIN"}
                </button>
              </div>
            ))}
          </div>

          <div className="border-t border-crisp pt-3 space-y-2">
            <input
              type="text"
              value={guildName}
              onChange={(e) => setGuildName(e.target.value)}
              placeholder="New Guild Name"
              aria-label="New Guild Name"
              className="w-full border border-crisp bg-canvas px-2.5 py-1.5 text-xs"
            />
            <input
              type="text"
              value={guildDesc}
              onChange={(e) => setGuildDesc(e.target.value)}
              placeholder="Mission / Tech Stack"
              aria-label="New Guild Description"
              className="w-full border border-crisp bg-canvas px-2.5 py-1.5 text-xs"
            />
            <button
              type="button"
              disabled={createGuildMut.isPending || !guildName.trim()}
              onClick={() =>
                createGuildMut.mutate(
                  {
                    slug: guildName.trim().toLowerCase().replace(/\s+/g, "-"),
                    name: guildName.trim(),
                    description: guildDesc.trim() || "IST Cross-Campus Guild",
                  },
                  {
                    onSuccess: () => {
                      setGuildName("");
                      setGuildDesc("");
                    },
                  }
                )
              }
              className="w-full border border-crisp bg-subtle py-1.5 text-xs font-mono hover:border-signal"
            >
              + CREATE GUILD
            </button>
          </div>
        </NeoCard>

        {canProfileAdults ? (
          <NeoCard
            accent="signal"
            data-testid="behavioral-recommendation-widget"
            className="space-y-3"
          >
            <div className="flex items-center gap-2 text-signal">
              <Sparkles className="h-4 w-4" aria-hidden="true" />
              <h3 className="text-xs font-mono uppercase tracking-wider">
                pgvector 0.8.7 Squad Matchmaking
              </h3>
            </div>
            <p className="text-xs text-muted">
              Iterative HNSW cosine scan across Pune, Bengaluru, and Hyderabad
              builder skills (adult consented accounts only).
            </p>
            <div className="space-y-2">
              {(matchmakingQuery.data?.candidates ?? []).slice(0, 4).map((cand) => (
                <div
                  key={`${cand.source_id}-${cand.section_title}`}
                  className="border border-crisp bg-canvas p-2 text-xs"
                >
                  <div className="flex items-center justify-between font-mono text-[10px] text-signal">
                    <span>{cand.source_type}</span>
                    <span>SIM: {cand.similarity_score}</span>
                  </div>
                  <p className="font-semibold mt-0.5">{cand.section_title}</p>
                </div>
              ))}
              {(matchmakingQuery.data?.candidates ?? []).length === 0 ? (
                <p className="font-mono text-[11px] text-muted flex items-center gap-1">
                  <Compass className="h-3 w-3" aria-hidden="true" />
                  Publish builder posts to populate HNSW vectors.
                </p>
              ) : null}
            </div>
          </NeoCard>
        ) : null}
      </section>
    </div>
  );
}
