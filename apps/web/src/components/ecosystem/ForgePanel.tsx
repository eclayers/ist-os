"use client";

import type { RoleTier } from "@ist-os/contracts";
import {
  CheckCircle2,
  ExternalLink,
  GitBranch,
  Play,
  ShieldCheck,
  Terminal,
  XCircle,
} from "lucide-react";
import { useState } from "react";
import {
  useForgeWorkspaceQuery,
  useMirrorGithubMutation,
  useProvisionRepoMutation,
  usePrRubricMutation,
  useSandboxGradeMutation,
} from "../../lib/queries";
import { NeoCard } from "../primitives/NeoCard";

export function ForgePanel({
  enabled,
  role,
}: {
  enabled: boolean;
  role: RoleTier | undefined;
}) {
  const workspaceQuery = useForgeWorkspaceQuery(enabled);
  const provisionMut = useProvisionRepoMutation();
  const gradeMut = useSandboxGradeMutation();
  const rubricMut = usePrRubricMutation();
  const mirrorMut = useMirrorGithubMutation();

  const [repoName, setRepoName] = useState("");
  const [visibility, setVisibility] = useState<
    "PRIVATE" | "CAMPUS" | "CROSS_CAMPUS"
  >("CROSS_CAMPUS");
  const [selectedRepoId, setSelectedRepoId] = useState<string | null>(null);
  const [scriptSource, setScriptSource] = useState(
    "print('IST Forge Sandbox CI OK: 2+2 =', 2 + 2)"
  );
  const [mirrorUrl, setMirrorUrl] = useState("https://github.com/ist-builder/demo-mirror");
  const [mirrorPat, setMirrorPat] = useState("");
  const [rubricScore, setRubricScore] = useState("92");
  const [rubricFeedback, setRubricFeedback] = useState(
    "Clean separation of concerns and verified test coverage."
  );

  const repos = workspaceQuery.data?.repositories ?? [];
  const artifacts = workspaceQuery.data?.pow_artifacts ?? [];
  const activeRepoId = selectedRepoId ?? repos[0]?.id ?? null;
  const isReviewer = role === "FACULTY" || role === "INDUSTRY_MENTOR";

  const handleProvision = (e: React.FormEvent) => {
    e.preventDefault();
    if (!repoName.trim()) return;
    provisionMut.mutate(
      {
        repo_name: repoName.trim(),
        visibility,
        description: "IST Forge Builder Repository",
      },
      {
        onSuccess: (created) => {
          setRepoName("");
          setSelectedRepoId(created.id);
        },
      }
    );
  };

  return (
    <div className="grid grid-cols-1 lg:grid-cols-3 gap-6" data-testid="forge-panel">
      <section className="lg:col-span-2 space-y-4">
        <NeoCard accent="signal" className="space-y-4">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div>
              <h2 className="text-sm font-semibold flex items-center gap-2">
                <GitBranch className="h-4 w-4 text-signal" aria-hidden="true" />
                Headless Forgejo v15.0.12 LTS Auto-Provisioner
              </h2>
              <p className="text-xs text-muted mt-1">
                Provisions private institutional Git repositories with branch
                protection and HMAC-SHA256 webhooks.
              </p>
            </div>
            <span className="font-mono text-[11px] text-signal border border-signal/40 px-2 py-0.5">
              SANDBOX_CI_READY
            </span>
          </div>

          <form
            onSubmit={handleProvision}
            data-testid="forge-provision-form"
            className="grid grid-cols-1 sm:grid-cols-4 gap-3"
          >
            <label className="sm:col-span-2 block">
              <span className="sr-only">Repository Slug</span>
              <input
                type="text"
                value={repoName}
                onChange={(e) => setRepoName(e.target.value)}
                data-testid="forge-repo-name-input"
                placeholder="e.g. distributed-kv-lab"
                className="w-full border border-crisp bg-canvas px-3 py-2 text-xs font-mono text-ink placeholder:text-muted"
              />
            </label>
            <label className="block">
              <span className="sr-only">Repository Visibility</span>
              <select
                value={visibility}
                onChange={(e) =>
                  setVisibility(
                    e.target.value as "PRIVATE" | "CAMPUS" | "CROSS_CAMPUS"
                  )
                }
                aria-label="Repository Visibility"
                className="w-full border border-crisp bg-canvas px-3 py-2 text-xs font-mono text-ink"
              >
                <option value="CROSS_CAMPUS">CROSS_CAMPUS</option>
                <option value="CAMPUS">CAMPUS</option>
                <option value="PRIVATE">PRIVATE</option>
              </select>
            </label>
            <button
              type="submit"
              disabled={provisionMut.isPending}
              data-testid="forge-provision-btn"
              className="border border-signal bg-signal/15 px-3 py-2 text-xs font-mono text-signal hover:bg-signal/25 transition-colors"
            >
              {provisionMut.isPending ? "PROVISIONING..." : "+ PROVISION REPO"}
            </button>
          </form>
        </NeoCard>

        <div className="space-y-3">
          <h3 className="font-mono text-xs uppercase tracking-wider text-muted">
            Provisioned Repositories ({repos.length})
          </h3>
          {repos.length === 0 ? (
            <NeoCard>
              <p className="text-xs font-mono text-muted">
                No IST Forge repositories provisioned yet. Create one above to
                bind CI auto-grading and Pulse Proof-of-Work telemetry.
              </p>
            </NeoCard>
          ) : (
            repos.map((repo) => {
              const isSelected = repo.id === activeRepoId;
              return (
                <NeoCard
                  key={repo.id}
                  accent={isSelected ? "signal" : "none"}
                  data-testid={`forge-repo-card-${repo.id}`}
                  className="space-y-3"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <button
                      type="button"
                      onClick={() => setSelectedRepoId(repo.id)}
                      className="text-left font-mono text-sm font-semibold text-ink hover:text-signal transition-colors"
                    >
                      {repo.repo_full_name}
                    </button>
                    <div className="flex items-center gap-2">
                      <span className="font-mono text-[11px] border border-crisp bg-subtle px-2 py-0.5 text-muted">
                        {repo.visibility}
                      </span>
                      {repo.latest_ci_status === "PASSED" ? (
                        <span className="font-mono text-[11px] text-signal flex items-center gap-1">
                          <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />
                          PASSED
                        </span>
                      ) : repo.latest_ci_status === "FAILED" ? (
                        <span className="font-mono text-[11px] text-critical flex items-center gap-1">
                          <XCircle className="h-3.5 w-3.5" aria-hidden="true" />
                          FAILED
                        </span>
                      ) : (
                        <span className="font-mono text-[11px] text-warn">
                          PENDING
                        </span>
                      )}
                    </div>
                  </div>
                  <div className="flex flex-wrap items-center justify-between gap-2 text-xs font-mono text-muted">
                    <span>
                      BRANCH: {repo.default_branch} // SHA:{" "}
                      {repo.latest_commit_sha
                        ? repo.latest_commit_sha.slice(0, 8)
                        : "HEAD"}
                    </span>
                    {repo.github_mirror_url ? (
                      <span className="text-signal flex items-center gap-1">
                        <ExternalLink className="h-3 w-3" aria-hidden="true" />
                        MIRRORED
                      </span>
                    ) : null}
                  </div>
                </NeoCard>
              );
            })
          )}
        </div>

        {activeRepoId ? (
          <NeoCard className="space-y-4">
            <h3 className="text-sm font-semibold flex items-center gap-2">
              <Terminal className="h-4 w-4 text-signal" aria-hidden="true" />
              Isolated Sandbox Auto-Grader (Firecracker Prod / Hardened Docker Dev)
            </h3>
            <label className="block">
              <span className="sr-only">Submission Test Script</span>
              <textarea
                rows={3}
                value={scriptSource}
                onChange={(e) => setScriptSource(e.target.value)}
                data-testid="forge-sandbox-script-input"
                className="w-full border border-crisp bg-canvas p-3 text-xs font-mono text-ink"
              />
            </label>
            <div className="flex flex-wrap items-center gap-3">
              <button
                type="button"
                disabled={gradeMut.isPending}
                data-testid="forge-run-sandbox-btn"
                onClick={() =>
                  gradeMut.mutate({
                    repoId: activeRepoId,
                    body: {
                      script_source: scriptSource,
                      skills: ["python", "systems"],
                      timeout_sec: 10,
                    },
                  })
                }
                className="flex items-center gap-1.5 border border-signal bg-signal/15 px-3 py-1.5 text-xs font-mono text-signal hover:bg-signal/25"
              >
                <Play className="h-3.5 w-3.5" aria-hidden="true" />
                {gradeMut.isPending ? "RUNNING IN SANDBOX..." : "RUN ISOLATED GRADE"}
              </button>
              {gradeMut.data ? (
                <span
                  data-testid="forge-sandbox-result"
                  className={`font-mono text-xs ${
                    gradeMut.data.status === "PASSED"
                      ? "text-signal"
                      : "text-critical"
                  }`}
                >
                  {gradeMut.data.status} // DRIVER: {gradeMut.data.driver} //{" "}
                  {gradeMut.data.duration_ms}ms
                </span>
              ) : null}
            </div>

            {isReviewer ? (
              <div className="border-t border-crisp pt-4 space-y-2">
                <p className="font-mono text-xs text-muted">
                  FACULTY / MENTOR INLINE PR RUBRIC
                </p>
                <div className="grid grid-cols-1 sm:grid-cols-4 gap-2">
                  <input
                    type="number"
                    min={0}
                    max={100}
                    value={rubricScore}
                    onChange={(e) => setRubricScore(e.target.value)}
                    aria-label="Rubric Score Percentage"
                    className="border border-crisp bg-canvas px-3 py-1.5 text-xs font-mono"
                  />
                  <input
                    type="text"
                    value={rubricFeedback}
                    onChange={(e) => setRubricFeedback(e.target.value)}
                    aria-label="PR Rubric Feedback"
                    className="sm:col-span-2 border border-crisp bg-canvas px-3 py-1.5 text-xs"
                  />
                  <button
                    type="button"
                    disabled={rubricMut.isPending}
                    data-testid="forge-submit-rubric-btn"
                    onClick={() =>
                      rubricMut.mutate({
                        prId: 1,
                        body: {
                          repository_id: activeRepoId,
                          rubric_score_pct: rubricScore,
                          feedback_md: rubricFeedback,
                          skills: ["architecture", "code-review"],
                        },
                      })
                    }
                    className="border border-crisp bg-subtle px-3 py-1.5 text-xs font-mono hover:border-signal"
                  >
                    MINT PR RUBRIC
                  </button>
                </div>
              </div>
            ) : null}

            <div className="border-t border-crisp pt-4 space-y-2">
              <p className="font-mono text-xs text-muted">
                1-CLICK PUBLIC GITHUB MIRROR (KMS ENCRYPTED PAT)
              </p>
              <div className="grid grid-cols-1 sm:grid-cols-3 gap-2">
                <input
                  type="url"
                  value={mirrorUrl}
                  onChange={(e) => setMirrorUrl(e.target.value)}
                  aria-label="Public GitHub Mirror URL"
                  className="border border-crisp bg-canvas px-3 py-1.5 text-xs font-mono"
                />
                <input
                  type="password"
                  value={mirrorPat}
                  onChange={(e) => setMirrorPat(e.target.value)}
                  placeholder="Scoped GitHub PAT (write-only)"
                  aria-label="Scoped GitHub PAT"
                  className="border border-crisp bg-canvas px-3 py-1.5 text-xs font-mono"
                />
                <button
                  type="button"
                  disabled={mirrorMut.isPending || mirrorPat.length < 8}
                  data-testid="forge-mirror-submit-btn"
                  onClick={() =>
                    mirrorMut.mutate({
                      repoId: activeRepoId,
                      body: {
                        github_repo_url: mirrorUrl,
                        github_pat: mirrorPat,
                      },
                    })
                  }
                  className="border border-crisp bg-subtle px-3 py-1.5 text-xs font-mono hover:border-signal disabled:opacity-50"
                >
                  {mirrorMut.isPending ? "ENCRYPTING..." : "MIRROR TO GITHUB"}
                </button>
              </div>
            </div>
          </NeoCard>
        ) : null}
      </section>

      <section className="space-y-3" data-testid="pow-artifacts-list">
        <h3 className="font-mono text-xs uppercase tracking-wider text-muted flex items-center gap-2">
          <ShieldCheck className="h-3.5 w-3.5 text-signal" aria-hidden="true" />
          Verified Proof-of-Work Graph ({artifacts.length})
        </h3>
        {artifacts.length === 0 ? (
          <NeoCard>
            <p className="text-xs font-mono text-muted">
              Push commits or pass a sandbox CI grade to mint verified PoW
              artifacts.
            </p>
          </NeoCard>
        ) : (
          artifacts.map((art) => (
            <NeoCard key={art.id} className="space-y-2">
              <div className="flex items-center justify-between gap-2">
                <span className="font-mono text-[11px] text-signal border border-signal/40 px-1.5 py-0.5">
                  {art.artifact_type}
                </span>
                <span className="font-mono text-[10px] text-muted">
                  {art.source_ref_id.slice(0, 18)}
                </span>
              </div>
              <p className="text-xs font-semibold text-ink">{art.title}</p>
              <div className="flex flex-wrap gap-1.5">
                {art.skills_extracted.map((skill) => (
                  <span
                    key={skill}
                    className="font-mono text-[10px] bg-subtle border border-crisp px-1.5 py-0.5 text-muted"
                  >
                    #{skill}
                  </span>
                ))}
              </div>
            </NeoCard>
          ))
        )}
      </section>
    </div>
  );
}
