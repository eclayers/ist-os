"""Async Forgejo v15.0.12 LTS REST API adapter for headless org/repo provisioning & webhooks."""

from __future__ import annotations

import asyncio
import json
import re
from dataclasses import dataclass
from typing import Any
from uuid import uuid4

import httpx

from ist_api.core.config import settings

_SAFE_SLUG_RE = re.compile(r"[^a-z0-9_-]+")
_DEV_ADMIN_TOKEN_CACHE: str | None = None


def sanitize_forge_slug(value: str) -> str:
    """Normalize an org/repo slug into Forgejo-safe lowercase ASCII."""
    cleaned = _SAFE_SLUG_RE.sub("-", value.lower()).strip("-")
    return cleaned[:60] or "repo"


@dataclass(frozen=True, slots=True)
class ProvisionedForgejoRepo:
    """Metadata returned from Forgejo v15 repository provisioning."""

    forgejo_repo_id: int
    repo_full_name: str
    html_url: str
    clone_url: str
    default_branch: str


class ForgejoClient:
    """Headless Forgejo v15.0.12 LTS REST client."""

    def __init__(
        self,
        *,
        base_url: str | None = None,
        admin_token: str | None = None,
    ) -> None:
        self.base_url = (base_url or settings.forgejo_base_url).rstrip("/")
        self._token = admin_token or settings.forgejo_admin_token

    async def _ensure_dev_admin_token(self) -> str:
        global _DEV_ADMIN_TOKEN_CACHE
        if self._token:
            return self._token
        if _DEV_ADMIN_TOKEN_CACHE:
            self._token = _DEV_ADMIN_TOKEN_CACHE
            return _DEV_ADMIN_TOKEN_CACHE
        if settings.environment == "production":
            raise RuntimeError("Production requires explicit IST_FORGEJO_ADMIN_TOKEN.")

        tok_name = f"ist-api-{uuid4().hex[:12]}"
        # Fast path (~50ms): reuse existing dev admin credentials via HTTP Basic Auth
        async with httpx.AsyncClient(
            base_url=self.base_url,
            auth=(settings.forgejo_admin_user, settings.forgejo_admin_password),
            timeout=5.0,
        ) as client:
            res = await client.post(
                f"/api/v1/users/{settings.forgejo_admin_user}/tokens",
                json={"name": tok_name, "scopes": ["all"]},
            )
            if res.status_code in (200, 201):
                token_str = str(res.json()["sha1"])
                _DEV_ADMIN_TOKEN_CACHE = token_str
                self._token = token_str
                return token_str

        # Run idempotent `forgejo admin user` inside local dev parity container
        async with httpx.AsyncClient(base_url=self.base_url, timeout=5.0) as client:
            health = await client.get("/api/healthz")
            health.raise_for_status()

        create_proc = await asyncio.create_subprocess_exec(
            "docker",
            "exec",
            "-u",
            "git",
            "ist-os-dev-parity-forgejo-1",
            "forgejo",
            "admin",
            "user",
            "create",
            "--username",
            settings.forgejo_admin_user,
            "--password",
            settings.forgejo_admin_password,
            "--email",
            "forge-admin@ist.edu.in",
            "--admin",
            "--must-change-password=false",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        await create_proc.communicate()

        tok_proc = await asyncio.create_subprocess_exec(
            "docker",
            "exec",
            "-u",
            "git",
            "ist-os-dev-parity-forgejo-1",
            "forgejo",
            "admin",
            "user",
            "generate-access-token",
            "--username",
            settings.forgejo_admin_user,
            "--token-name",
            tok_name,
            "--scopes",
            "all",
            "--raw",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        out_b, err_b = await tok_proc.communicate()
        lines = out_b.decode("utf-8", errors="ignore").strip().splitlines()
        token_val = lines[-1].strip() if lines else ""
        if tok_proc.returncode == 0 and token_val:
            _DEV_ADMIN_TOKEN_CACHE = token_val
            self._token = token_val
            return token_val

        raise RuntimeError(
            f"Unable to obtain Forgejo dev admin token: {err_b.decode('utf-8', errors='ignore')}"
        )

    async def _headers(self) -> dict[str, str]:
        token = await self._ensure_dev_admin_token()
        return {"Authorization": f"token {token}", "Accept": "application/json"}

    async def ensure_org(self, org_slug: str, full_name: str) -> None:
        headers = await self._headers()
        async with httpx.AsyncClient(base_url=self.base_url, timeout=10.0) as client:
            check = await client.get(f"/api/v1/orgs/{org_slug}", headers=headers)
            if check.status_code == 200:
                return
            create = await client.post(
                "/api/v1/orgs",
                headers=headers,
                json={
                    "username": org_slug,
                    "full_name": full_name,
                    "visibility": "private",
                },
            )
            if create.status_code not in (200, 201, 422):
                create.raise_for_status()

    async def provision_org_repo(
        self,
        *,
        org_slug: str,
        org_full_name: str,
        repo_name: str,
        description: str,
        private: bool = True,
        default_branch: str = "main",
        webhook_url: str | None = None,
        webhook_secret: str | None = None,
    ) -> ProvisionedForgejoRepo:
        await self.ensure_org(org_slug, org_full_name)
        headers = await self._headers()
        safe_repo = sanitize_forge_slug(repo_name)
        async with httpx.AsyncClient(base_url=self.base_url, timeout=10.0) as client:
            existing = await client.get(f"/api/v1/repos/{org_slug}/{safe_repo}", headers=headers)
            if existing.status_code == 200:
                data: dict[str, Any] = existing.json()
            else:
                create_res = await client.post(
                    f"/api/v1/orgs/{org_slug}/repos",
                    headers=headers,
                    json={
                        "name": safe_repo,
                        "description": description,
                        "private": private,
                        "auto_init": True,
                        "default_branch": default_branch,
                    },
                )
                create_res.raise_for_status()
                data = create_res.json()

            # Configure branch protection (best-effort idempotent)
            await client.post(
                f"/api/v1/repos/{org_slug}/{safe_repo}/branch_protections",
                headers=headers,
                json={
                    "branch_name": default_branch,
                    "enable_push": True,
                    "block_on_rejected_reviews": True,
                    "dismiss_stale_approvals": True,
                },
            )

            # Register Forgejo webhook pointing to FastAPI container-to-host URL
            target_url = webhook_url or settings.forgejo_webhook_target_url
            secret = webhook_secret or settings.forgejo_webhook_secret
            hooks_res = await client.get(
                f"/api/v1/repos/{org_slug}/{safe_repo}/hooks",
                headers=headers,
            )
            existing_urls = (
                {str(h.get("config", {}).get("url", "")) for h in hooks_res.json()}
                if hooks_res.status_code == 200 and isinstance(hooks_res.json(), list)
                else set()
            )
            if target_url not in existing_urls:
                hook_res = await client.post(
                    f"/api/v1/repos/{org_slug}/{safe_repo}/hooks",
                    headers=headers,
                    json={
                        "type": "forgejo",
                        "active": True,
                        "events": ["push", "pull_request", "workflow_run"],
                        "config": {
                            "url": target_url,
                            "content_type": "json",
                            "secret": secret,
                        },
                    },
                )
                if hook_res.status_code not in (200, 201):
                    hook_res.raise_for_status()

        return ProvisionedForgejoRepo(
            forgejo_repo_id=int(data["id"]),
            repo_full_name=str(data["full_name"]),
            html_url=str(data["html_url"]),
            clone_url=str(data["clone_url"]),
            default_branch=str(data.get("default_branch") or default_branch),
        )

    async def create_commit_file(
        self,
        *,
        repo_full_name: str,
        file_path: str,
        content_text: str,
        commit_message: str,
        branch: str = "main",
    ) -> str:
        """Commit a file via Forgejo REST Contents API (triggers real push webhook)."""
        import base64

        headers = await self._headers()
        b64_content = base64.b64encode(content_text.encode("utf-8")).decode("ascii")
        async with httpx.AsyncClient(base_url=self.base_url, timeout=10.0) as client:
            existing = await client.get(
                f"/api/v1/repos/{repo_full_name}/contents/{file_path}",
                headers=headers,
                params={"ref": branch},
            )
            if existing.status_code == 200:
                sha = str(existing.json()["sha"])
                res = await client.put(
                    f"/api/v1/repos/{repo_full_name}/contents/{file_path}",
                    headers=headers,
                    json={
                        "message": commit_message,
                        "content": b64_content,
                        "branch": branch,
                        "sha": sha,
                    },
                )
            else:
                res = await client.post(
                    f"/api/v1/repos/{repo_full_name}/contents/{file_path}",
                    headers=headers,
                    json={
                        "message": commit_message,
                        "content": b64_content,
                        "branch": branch,
                    },
                )
            res.raise_for_status()
            payload = res.json()
            return str(payload.get("commit", {}).get("sha", ""))

    async def post_pr_review(
        self,
        *,
        repo_full_name: str,
        pr_number: int,
        body_md: str,
    ) -> bool:
        """Attach inline rubric review note to Forgejo PR if PR exists."""
        headers = await self._headers()
        async with httpx.AsyncClient(base_url=self.base_url, timeout=5.0) as client:
            res = await client.post(
                f"/api/v1/repos/{repo_full_name}/pulls/{pr_number}/reviews",
                headers=headers,
                json={"body": body_md, "event": "COMMENT"},
            )
            return res.status_code in (200, 201)


def parse_forgejo_webhook_payload(raw_body: bytes) -> dict[str, Any]:
    """Decode validated Forgejo webhook JSON safely."""
    parsed = json.loads(raw_body.decode("utf-8"))
    if not isinstance(parsed, dict):
        raise ValueError("Webhook payload must be a JSON object.")
    return parsed
