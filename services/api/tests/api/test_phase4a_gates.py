"""Phase 4A Machine-Verifiable Ecosystem Acceptance Gate (Backend Gates 1-5 + Clock/Hocuspocus).

Executes against live PostgreSQL 18.7 + PgBouncer 1.26 (:6432), Valkey 9.2 (:6379),
Forgejo 15.0.12 (:3001), LiveKit v1.9.12 (:7880), and Hardened Docker sandbox.
Zero skipped tests, zero mocked RLS.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import statistics
import time
from datetime import date
from decimal import Decimal
from uuid import UUID, uuid4

import httpx
import jwt
import pytest
from livekit import api as lk_api
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from temporalio.testing import WorkflowEnvironment
from temporalio.worker import Worker

from ist_api.core.config import settings
from ist_api.core.db import build_async_engine, rls_transaction
from ist_api.core.security import get_ed25519_keyring, issue_access_token
from ist_api.core.valkey import ValkeyClient
from ist_api.domains.forge.sandbox import get_sandbox_driver
from ist_api.domains.identity.models import RoleTier
from ist_api.main import app
from ist_workers.activities.ist_activities import ISTWorkerActivities
from ist_workers.outbox_relay import OutboxRelayWorker
from ist_workers.workflows import ForgeGitHubMirrorWorkflow, ForgeWebhookIngestWorkflow


async def _seed_campus(
    factory: async_sessionmaker[AsyncSession],
    campus_id: UUID,
    code: str,
    name: str,
) -> None:
    async with rls_transaction(campus_id=campus_id, session_factory=factory) as s:
        await s.execute(
            text(
                """
                INSERT INTO identity.campuses (id, code, name, nisp_founder_relief)
                VALUES (:id, :code, :name, true)
                ON CONFLICT (code) DO NOTHING
                """
            ),
            {"id": campus_id, "code": code, "name": name},
        )


async def _seed_user(
    factory: async_sessionmaker[AsyncSession],
    *,
    campus_id: UUID,
    user_id: UUID,
    email: str,
    full_name: str,
    role: RoleTier,
    is_minor: bool = False,
) -> None:
    dob = date(2010, 5, 1) if is_minor else date(2004, 5, 1)
    async with rls_transaction(campus_id=campus_id, session_factory=factory) as s:
        await s.execute(
            text(
                """
                INSERT INTO identity.users (
                    id, campus_id, institutional_id, email, full_name, date_of_birth,
                    is_minor, has_lawful_guardian, behavioral_profiling_enabled, base_role
                )
                VALUES (
                    :uid, :cid, :inst, :email, :name, :dob,
                    :minor, :minor, :prof, CAST(:role AS identity.role_tier)
                )
                """
            ),
            {
                "uid": user_id,
                "cid": campus_id,
                "inst": f"P4A-{uuid4().hex[:10]}",
                "email": email,
                "name": full_name,
                "dob": dob,
                "minor": is_minor,
                "prof": not is_minor,
                "role": role.value,
            },
        )


def _sign_forgejo_payload(raw_body: bytes) -> str:
    return hmac.new(
        settings.forgejo_webhook_secret.encode("utf-8"),
        raw_body,
        hashlib.sha256,
    ).hexdigest()


@pytest.mark.asyncio
async def test_phase4a_gate_1_forgejo_provision_webhook_rubric_and_mirror() -> None:
    """Gate 1: Forgejo v15 provision, HMAC webhook dedup, Temporal PoW, PR rubric, KMS mirror."""
    engine = build_async_engine(settings.database_url)
    factory = async_sessionmaker(engine, expire_on_commit=False)

    campus_id = uuid4()
    student_id = uuid4()
    faculty_id = uuid4()
    campus_code = f"F4A-{uuid4().hex[:5]}".upper()

    try:
        await _seed_campus(factory, campus_id, campus_code, "Forge Gate 1 Campus")
        await _seed_user(
            factory,
            campus_id=campus_id,
            user_id=student_id,
            email=f"stu-f1-{uuid4().hex[:6]}@ist.edu.in",
            full_name="Ananya Forge",
            role=RoleTier.STUDENT,
        )
        await _seed_user(
            factory,
            campus_id=campus_id,
            user_id=faculty_id,
            email=f"fac-f1-{uuid4().hex[:6]}@ist.edu.in",
            full_name="Prof Forge",
            role=RoleTier.FACULTY,
        )

        stu_jwt, _ = issue_access_token(
            user_id=student_id, campus_id=campus_id, role=RoleTier.STUDENT, is_minor=False
        )
        fac_jwt, _ = issue_access_token(
            user_id=faculty_id, campus_id=campus_id, role=RoleTier.FACULTY, is_minor=False
        )

        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app),
                base_url="http://localhost",
            ) as client,
        ):
                prov_res = await client.post(
                    "/api/v1/forge/repos/provision",
                    headers={"Authorization": f"Bearer {stu_jwt}"},
                    json={
                        "repo_name": f"ist-kv-{uuid4().hex[:6]}",
                        "visibility": "CROSS_CAMPUS",
                        "description": "Phase 4A Gate 1 Test Repo",
                    },
                )
                assert prov_res.status_code == 200, prov_res.text
                repo = prov_res.json()
                assert int(repo["forgejo_repo_id"]) > 0
                assert "github_pat_enc" not in repo

                # Invalid HMAC signature -> 401
                bad_wh = await client.post(
                    "/api/v1/forge/webhooks",
                    content=b'{"repository":{"id":1}}',
                    headers={
                        "X-Forgejo-Signature": "deadbeef",
                        "X-Forgejo-Delivery": str(uuid4()),
                        "X-Forgejo-Event": "push",
                    },
                )
                assert bad_wh.status_code == 401

                # Valid HMAC webhook -> 202 accepted, replay -> 202 duplicate
                delivery_id = str(uuid4())
                commit_sha = uuid4().hex + uuid4().hex[:8]
                wh_bytes = json.dumps(
                    {
                        "after": commit_sha,
                        "repository": {
                            "id": repo["forgejo_repo_id"],
                            "full_name": repo["repo_full_name"],
                        },
                        "commits": [{"id": commit_sha, "message": "feat: initial commit"}],
                    }
                ).encode("utf-8")
                sig = _sign_forgejo_payload(wh_bytes)

                ok_wh = await client.post(
                    "/api/v1/forge/webhooks",
                    content=wh_bytes,
                    headers={
                        "Content-Type": "application/json",
                        "X-Forgejo-Signature": f"sha256={sig}",
                        "X-Forgejo-Delivery": delivery_id,
                        "X-Forgejo-Event": "push",
                    },
                )
                assert ok_wh.status_code == 202
                assert ok_wh.json()["status"] == "accepted"

                dup_wh = await client.post(
                    "/api/v1/forge/webhooks",
                    content=wh_bytes,
                    headers={
                        "Content-Type": "application/json",
                        "X-Forgejo-Signature": sig,
                        "X-Forgejo-Delivery": delivery_id,
                        "X-Forgejo-Event": "push",
                    },
                )
                assert dup_wh.status_code == 202
                assert dup_wh.json()["status"] == "duplicate"

                # Public GitHub mirror (encrypted PAT never returned) -> ForgeGitHubMirrorWorkflow
                mirror_res = await client.post(
                    f"/api/v1/forge/repos/{repo['id']}/mirror",
                    headers={"Authorization": f"Bearer {stu_jwt}"},
                    json={
                        "github_repo_url": "https://github.com/ist-os-demo/gate1-mirror",
                        "github_pat": "ghp_demoScopedPatToken1234567890",
                    },
                )
                assert mirror_res.status_code == 200
                assert "ghp_" not in mirror_res.text

                # Execute Temporal outbox workflows -> FORGE_COMMIT_BATCH + Mirror audit
                async with await WorkflowEnvironment.start_time_skipping() as env:
                    acts = ISTWorkerActivities()
                    relay = OutboxRelayWorker(
                        database_url=settings.database_url,
                        temporal_client=env.client,
                    )
                    try:
                        async with Worker(
                            env.client,
                            task_queue=settings.temporal_task_queue,
                            workflows=[ForgeWebhookIngestWorkflow, ForgeGitHubMirrorWorkflow],
                            activities=[
                                acts.ingest_forge_webhook_activity,
                                acts.mirror_repo_to_github_activity,
                            ],
                        ):
                            dispatched = await relay.poll_once()
                            assert dispatched >= 2
                            await asyncio.sleep(0.8)
                    finally:
                        await relay.close()
                        await acts.close()

                # Faculty inline PR rubric -> mints CI_ASSIGNMENT_PASS
                rubric_res = await client.post(
                    "/api/v1/forge/prs/7/rubric",
                    headers={"Authorization": f"Bearer {fac_jwt}"},
                    json={
                        "repository_id": repo["id"],
                        "student_user_id": str(student_id),
                        "rubric_score_pct": "95.00",
                        "criteria": {"correctness": 50, "tests": 45},
                        "feedback_md": "Strong implementation.",
                        "skills": ["distributed-systems", "python"],
                    },
                )
                assert rubric_res.status_code == 200, rubric_res.text
                assert Decimal(str(rubric_res.json()["rubric_score_pct"])) == Decimal("95.00")

        async with rls_transaction(campus_id=campus_id, session_factory=factory) as s:
            rows = (
                await s.execute(
                    text(
                        """
                        SELECT artifact_type, source_ref_id
                        FROM forge_pulse.pow_artifacts
                        WHERE user_id = :uid
                        """
                    ),
                    {"uid": student_id},
                )
            ).all()
            types = {str(r[0]) for r in rows}
            assert "FORGE_COMMIT_BATCH" in types
            assert "CI_ASSIGNMENT_PASS" in types

            enc_pat = (
                await s.execute(
                    text("SELECT github_pat_enc FROM forge_pulse.repositories WHERE id = :rid"),
                    {"rid": UUID(repo["id"])},
                )
            ).scalar_one()
            assert enc_pat is not None
            assert str(enc_pat).startswith("aesgcm:")
            assert "ghp_demoScopedPatToken" not in str(enc_pat)
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_phase4a_gate_2_sandbox_escape_and_production_fail_closed() -> None:
    """Gate 2: Production fails closed; Docker sandbox blocks fork bomb + IMDS."""
    prev_env = settings.environment
    prev_driver = settings.sandbox_driver
    settings.environment = "production"
    settings.sandbox_driver = "docker"
    try:
        with pytest.raises(RuntimeError, match="Firecracker"):
            get_sandbox_driver()
    finally:
        settings.environment = prev_env
        settings.sandbox_driver = prev_driver

    engine = build_async_engine(settings.database_url)
    factory = async_sessionmaker(engine, expire_on_commit=False)
    campus_id = uuid4()
    student_id = uuid4()

    try:
        await _seed_campus(factory, campus_id, f"G2F-{uuid4().hex[:5]}", "Gate 2 Sandbox Campus")
        await _seed_user(
            factory,
            campus_id=campus_id,
            user_id=student_id,
            email=f"stu-f2-{uuid4().hex[:6]}@ist.edu.in",
            full_name="Sandbox Tester",
            role=RoleTier.STUDENT,
        )
        stu_jwt, _ = issue_access_token(
            user_id=student_id, campus_id=campus_id, role=RoleTier.STUDENT, is_minor=False
        )

        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app),
                base_url="http://localhost",
            ) as client,
        ):
                prov = await client.post(
                    "/api/v1/forge/repos/provision",
                    headers={"Authorization": f"Bearer {stu_jwt}"},
                    json={"repo_name": f"sbx-{uuid4().hex[:6]}", "visibility": "CAMPUS"},
                )
                assert prov.status_code == 200
                repo_id = prov.json()["id"]

                # Malicious submission: IMDS metadata probe + fork bomb attempt
                malicious_code = (
                    "import os, urllib.request\n"
                    "for _ in range(40):\n"
                    "    try:\n"
                    "        if os.fork() == 0:\n"
                    "            pass\n"
                    "    except Exception:\n"
                    "        pass\n"
                    "urllib.request.urlopen("
                    "'http://169.254.169.254/latest/meta-data/', timeout=2)\n"
                )
                mal_res = await client.post(
                    f"/api/v1/forge/repos/{repo_id}/grade",
                    headers={"Authorization": f"Bearer {stu_jwt}"},
                    json={"script_source": malicious_code, "timeout_sec": 8},
                )
                assert mal_res.status_code == 200, mal_res.text
                mal_data = mal_res.json()
                assert mal_data["status"] == "FAILED"
                assert mal_data["exit_code"] != 0
                assert mal_data["pow_artifact_id"] is None

                # Clean valid submission -> PASSED + PoW artifact
                ok_res = await client.post(
                    f"/api/v1/forge/repos/{repo_id}/grade",
                    headers={"Authorization": f"Bearer {stu_jwt}"},
                    json={
                        "script_source": "print('SANDBOX_PASS_OK')",
                        "skills": ["python", "sandbox-verified"],
                        "timeout_sec": 8,
                    },
                )
                assert ok_res.status_code == 200
                ok_data = ok_res.json()
                assert ok_data["status"] == "PASSED"
                assert "SANDBOX_PASS_OK" in ok_data["stdout"]
                assert ok_data["pow_artifact_id"] is not None
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_phase4a_gate_3_dpdp_minor_pulse_rooms_and_exam_lens() -> None:
    """Gate 3: Unconsented minor 403; consented minor chrono-only; EXAM_FOCUS hides social; HNSW."""
    engine = build_async_engine(settings.database_url)
    factory = async_sessionmaker(engine, expire_on_commit=False)

    campus_id = uuid4()
    minor_id = uuid4()
    adult_id = uuid4()
    ops_id = uuid4()

    try:
        await _seed_campus(factory, campus_id, f"G3P-{uuid4().hex[:5]}", "Gate 3 DPDP Campus")
        await _seed_user(
            factory,
            campus_id=campus_id,
            user_id=minor_id,
            email=f"min-p3-{uuid4().hex[:6]}@ist.edu.in",
            full_name="Minor Fresher",
            role=RoleTier.STUDENT,
            is_minor=True,
        )
        await _seed_user(
            factory,
            campus_id=campus_id,
            user_id=adult_id,
            email=f"adu-p3-{uuid4().hex[:6]}@ist.edu.in",
            full_name="Adult Builder",
            role=RoleTier.STUDENT,
            is_minor=False,
        )
        await _seed_user(
            factory,
            campus_id=campus_id,
            user_id=ops_id,
            email=f"ops-p3-{uuid4().hex[:6]}@ist.edu.in",
            full_name="Ops Reviewer",
            role=RoleTier.CAMPUS_OPS,
            is_minor=False,
        )

        minor_jwt, _ = issue_access_token(
            user_id=minor_id, campus_id=campus_id, role=RoleTier.STUDENT, is_minor=True
        )
        adult_jwt, _ = issue_access_token(
            user_id=adult_id, campus_id=campus_id, role=RoleTier.STUDENT, is_minor=False
        )
        ops_jwt, _ = issue_access_token(
            user_id=ops_id, campus_id=campus_id, role=RoleTier.CAMPUS_OPS, is_minor=False
        )

        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app),
                base_url="http://localhost",
            ) as client,
        ):
                # 1. Unconsented minor -> 403 on Pulse and Live Rooms
                for ep in ("/api/v1/pulse/feed", "/api/v1/pulse/matchmaking", "/api/v1/rooms"):
                    r = await client.get(ep, headers={"Authorization": f"Bearer {minor_jwt}"})
                    assert r.status_code == 403
                    assert r.json()["code"] == "DPDP_PARENTAL_CONSENT_REQUIRED"

                # 2. Grant verifiable parental consent
                consent_res = await client.post(
                    "/api/v1/identity/dpdp/consent",
                    headers={"Authorization": f"Bearer {ops_jwt}"},
                    json={
                        "student_user_id": str(minor_id),
                        "guardian_full_name": "Parent Guardian",
                        "guardian_contact": "+919900112233",
                        "consent_scope": "ALL_NON_ACADEMIC",
                        "verification_method": "DIGILOCKER_TOKEN",
                        "verification_token": "digilocker-signed-token-001",
                        "action": "GRANT",
                    },
                )
                assert consent_res.status_code == 200

                # 3. Adult creates one academic-safe post and one social post
                acad_post = await client.post(
                    "/api/v1/pulse/posts",
                    headers={"Authorization": f"Bearer {adult_jwt}"},
                    json={
                        "post_type": "TEARDOWN_TIL",
                        "title": "OS Paging Deep Dive",
                        "body_md": "TLB shootdown notes for CS301 exam.",
                        "is_academic_safe": True,
                        "is_cross_campus": False,
                    },
                )
                assert acad_post.status_code == 200
                soc_post = await client.post(
                    "/api/v1/pulse/posts",
                    headers={"Authorization": f"Bearer {adult_jwt}"},
                    json={
                        "post_type": "CAMPUS_CULTURE",
                        "title": "Friday Jam Night",
                        "body_md": "Acoustic jam at Amphitheatre!",
                        "is_academic_safe": False,
                        "is_cross_campus": False,
                    },
                )
                assert soc_post.status_code == 200

                # 4. Consented minor gets strictly chronological feed & zero vector matchmaking
                m_feed = await client.get(
                    "/api/v1/pulse/feed?mode=matchmaking",
                    headers={"Authorization": f"Bearer {minor_jwt}"},
                )
                assert m_feed.status_code == 200
                m_body = m_feed.json()
                assert m_body["ranking_mode"] == "CHRONOLOGICAL_ONLY"
                assert m_body["behavioral_profiling_active"] is False

                m_match = await client.get(
                    "/api/v1/pulse/matchmaking",
                    headers={"Authorization": f"Bearer {minor_jwt}"},
                )
                assert m_match.status_code == 200
                assert m_match.json()["ranking_mode"] == "CHRONOLOGICAL_ONLY"
                assert m_match.json()["candidates"] == []

                # 5. Adult matchmaking uses pgvector 0.8.7 iterative HNSW
                a_match = await client.get(
                    "/api/v1/pulse/matchmaking?q=paging+cs301",
                    headers={"Authorization": f"Bearer {adult_jwt}"},
                )
                assert a_match.status_code == 200
                assert a_match.json()["ranking_mode"] == "VECTOR_ITERATIVE"
                assert len(a_match.json()["candidates"]) >= 1

                # 6. EXAM_FOCUS lens hides is_academic_safe = false posts
                lens_res = await client.patch(
                    "/api/v1/identity/preferences",
                    headers={"Authorization": f"Bearer {adult_jwt}"},
                    json={"active_lens": "EXAM_FOCUS"},
                )
                assert lens_res.status_code == 200

                exam_feed = await client.get(
                    "/api/v1/pulse/feed",
                    headers={"Authorization": f"Bearer {adult_jwt}"},
                )
                assert exam_feed.status_code == 200
                ef = exam_feed.json()
                assert ef["exam_focus_muted"] is True
                titles = {p["title"] for p in ef["posts"]}
                assert "OS Paging Deep Dive" in titles
                assert "Friday Jam Night" not in titles
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_phase4a_gate_4_cross_campus_guild_and_lfb_telemetry() -> None:
    """Gate 4: Pune LFB post appears in Bengaluru & Hyderabad feeds with live Forge telemetry."""
    engine = build_async_engine(settings.database_url)
    factory = async_sessionmaker(engine, expire_on_commit=False)

    pune_id = uuid4()
    blr_id = uuid4()
    hyd_id = uuid4()
    pune_stu = uuid4()
    blr_stu = uuid4()
    hyd_stu = uuid4()
    pune_code = f"PNE-{uuid4().hex[:4]}".upper()
    blr_code = f"BLR-{uuid4().hex[:4]}".upper()
    hyd_code = f"HYD-{uuid4().hex[:4]}".upper()

    try:
        await _seed_campus(factory, pune_id, pune_code, "Pune Gate 4")
        await _seed_campus(factory, blr_id, blr_code, "BLR Gate 4")
        await _seed_campus(factory, hyd_id, hyd_code, "HYD Gate 4")

        await _seed_user(
            factory,
            campus_id=pune_id,
            user_id=pune_stu,
            email=f"pne-g4-{uuid4().hex[:6]}@ist.edu.in",
            full_name="Pune Builder",
            role=RoleTier.STUDENT,
        )
        await _seed_user(
            factory,
            campus_id=blr_id,
            user_id=blr_stu,
            email=f"blr-g4-{uuid4().hex[:6]}@ist.edu.in",
            full_name="BLR Builder",
            role=RoleTier.STUDENT,
        )
        await _seed_user(
            factory,
            campus_id=hyd_id,
            user_id=hyd_stu,
            email=f"hyd-g4-{uuid4().hex[:6]}@ist.edu.in",
            full_name="HYD Builder",
            role=RoleTier.STUDENT,
        )

        pune_jwt, _ = issue_access_token(
            user_id=pune_stu, campus_id=pune_id, role=RoleTier.STUDENT, is_minor=False
        )
        blr_jwt, _ = issue_access_token(
            user_id=blr_stu, campus_id=blr_id, role=RoleTier.STUDENT, is_minor=False
        )
        hyd_jwt, _ = issue_access_token(
            user_id=hyd_stu, campus_id=hyd_id, role=RoleTier.STUDENT, is_minor=False
        )

        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app),
                base_url="http://localhost",
            ) as client,
        ):
                repo_res = await client.post(
                    "/api/v1/forge/repos/provision",
                    headers={"Authorization": f"Bearer {pune_jwt}"},
                    json={
                        "repo_name": f"xc-lfb-{uuid4().hex[:6]}",
                        "visibility": "CROSS_CAMPUS",
                    },
                )
                assert repo_res.status_code == 200
                repo = repo_res.json()

                guild_res = await client.post(
                    "/api/v1/pulse/guilds",
                    headers={"Authorization": f"Bearer {pune_jwt}"},
                    json={
                        "slug": f"systems-guild-{uuid4().hex[:5]}",
                        "name": "IST Systems Guild",
                        "description": "Cross-campus distributed systems guild",
                    },
                )
                assert guild_res.status_code == 200
                guild_id = guild_res.json()["id"]

                lfb_title = f"Cross-Campus Rust Judge {uuid4().hex[:6]}"
                post_res = await client.post(
                    "/api/v1/pulse/posts",
                    headers={"Authorization": f"Bearer {pune_jwt}"},
                    json={
                        "post_type": "LOOKING_FOR_BUILDERS",
                        "title": lfb_title,
                        "body_md": "Need BLR/HYD collaborators for WebAssembly runner UI.",
                        "guild_id": guild_id,
                        "linked_repo_id": repo["id"],
                        "lfb_roles_needed": ["React 19", "WebRTC"],
                        "is_academic_safe": True,
                        "is_cross_campus": True,
                    },
                )
                assert post_res.status_code == 200

                for peer_jwt in (blr_jwt, hyd_jwt):
                    feed = await client.get(
                        f"/api/v1/pulse/feed?campus={pune_code}&post_type=LOOKING_FOR_BUILDERS",
                        headers={"Authorization": f"Bearer {peer_jwt}"},
                    )
                    assert feed.status_code == 200
                    posts = feed.json()["posts"]
                    matched = [p for p in posts if p["title"] == lfb_title]
                    assert len(matched) == 1
                    assert matched[0]["forge_telemetry"] is not None
                    assert (
                        matched[0]["forge_telemetry"]["repo_full_name"] == repo["repo_full_name"]
                    )
    finally:
        await engine.dispose()


@pytest.mark.asyncio
async def test_phase4a_gate_5_livekit_tokens_mode_switch_and_master_clock() -> None:
    """Gate 5 + Clock: LiveKit Stage vs Audience JWTs, <100ms mode switch, <50ms clock skew."""
    engine = build_async_engine(settings.database_url)
    factory = async_sessionmaker(engine, expire_on_commit=False)

    campus_id = uuid4()
    host_id = uuid4()
    audience_id = uuid4()

    try:
        await _seed_campus(factory, campus_id, f"G5R-{uuid4().hex[:5]}", "Gate 5 Rooms Campus")
        await _seed_user(
            factory,
            campus_id=campus_id,
            user_id=host_id,
            email=f"host-g5-{uuid4().hex[:6]}@ist.edu.in",
            full_name="Room Host",
            role=RoleTier.STUDENT,
        )
        await _seed_user(
            factory,
            campus_id=campus_id,
            user_id=audience_id,
            email=f"aud-g5-{uuid4().hex[:6]}@ist.edu.in",
            full_name="Room Audience",
            role=RoleTier.STUDENT,
        )

        host_jwt, _ = issue_access_token(
            user_id=host_id, campus_id=campus_id, role=RoleTier.STUDENT, is_minor=False
        )
        aud_jwt, _ = issue_access_token(
            user_id=audience_id, campus_id=campus_id, role=RoleTier.STUDENT, is_minor=False
        )

        verifier = lk_api.TokenVerifier(settings.livekit_api_key, settings.livekit_api_secret)
        ring = get_ed25519_keyring()

        async with (
            app.router.lifespan_context(app),
            httpx.AsyncClient(
                transport=httpx.ASGITransport(app=app),
                base_url="http://localhost",
            ) as client,
        ):
                create_res = await client.post(
                    "/api/v1/rooms",
                    headers={"Authorization": f"Bearer {host_jwt}"},
                    json={"title": "Gate 5 Multi-Mode Room", "active_mode": "BUILD"},
                )
                assert create_res.status_code == 200, create_res.text
                room_data = create_res.json()
                room_id = room_data["room"]["id"]

                # Verify LiveKit JWT and Hocuspocus Ed25519 JWT (with room_campus_id)
                lk_claims = verifier.verify(room_data["livekit_token"])
                assert lk_claims.video is not None
                assert lk_claims.video.room_join is True
                assert lk_claims.video.can_publish is True

                hp_claims = jwt.decode(
                    room_data["hocuspocus_token"],
                    ring.public_key,
                    algorithms=["EdDSA"],
                    audience="hocuspocus-room",
                )
                assert hp_claims["room_campus_id"] == str(campus_id)
                assert hp_claims["room_id"] == room_id

                # Verify room actually exists on live LiveKit v1.9.12 container
                async with lk_api.LiveKitAPI(
                    url=settings.livekit_url,
                    api_key=settings.livekit_api_key,
                    api_secret=settings.livekit_api_secret,
                ) as lk:
                    lk_rooms = await lk.room.list_rooms(
                        lk_api.ListRoomsRequest(names=[room_data["room"]["livekit_room_name"]])
                    )
                    assert len(lk_rooms.rooms) == 1

                # Subscribe to Valkey room events and time mode switches (< 100ms)
                valkey = ValkeyClient.from_url(settings.valkey_url)
                pubsub = valkey.raw.pubsub()
                await pubsub.subscribe(valkey.room_events_channel(room_id))
                try:
                    t0 = time.perf_counter()
                    sw1 = await client.patch(
                        f"/api/v1/rooms/{room_id}/mode",
                        headers={"Authorization": f"Bearer {host_jwt}"},
                        json={"active_mode": "KARAOKE_JAM"},
                    )
                    assert sw1.status_code == 200

                    received_mode: str | None = None
                    while (time.perf_counter() - t0) < 1.0:
                        msg = await pubsub.get_message(
                            ignore_subscribe_messages=True, timeout=0.05
                        )
                        if msg and msg.get("data"):
                            parsed = json.loads(str(msg["data"]))
                            if parsed.get("type") == "MODE_SWITCHED":
                                received_mode = str(parsed["active_mode"])
                                break
                    elapsed_ms = (time.perf_counter() - t0) * 1000.0
                    assert received_mode == "KARAOKE_JAM"
                    assert elapsed_ms < 100.0

                    # Audience joining KARAOKE_JAM receives canPublish=False LiveKit token
                    aud_join = await client.post(
                        f"/api/v1/rooms/{room_id}/join",
                        headers={"Authorization": f"Bearer {aud_jwt}"},
                    )
                    assert aud_join.status_code == 200
                    assert aud_join.json()["can_publish"] is False
                    aud_lk_claims = verifier.verify(aud_join.json()["livekit_token"])
                    assert aud_lk_claims.video is not None
                    assert aud_lk_claims.video.can_publish is False

                    # Switch KARAOKE_JAM -> STUDY_LIBRARY
                    sw2 = await client.patch(
                        f"/api/v1/rooms/{room_id}/mode",
                        headers={"Authorization": f"Bearer {host_jwt}"},
                        json={"active_mode": "STUDY_LIBRARY"},
                    )
                    assert sw2.status_code == 200
                    assert sw2.json()["active_mode"] == "STUDY_LIBRARY"
                finally:
                    await pubsub.unsubscribe(valkey.room_events_channel(room_id))
                    await pubsub.aclose()  # type: ignore[no-untyped-call]
                    await valkey.close()

                # Simulated 120ms RTT difference Master-Clock skew check (< 50ms)
                clk_start = await client.post(
                    f"/api/v1/rooms/{room_id}/clock",
                    headers={"Authorization": f"Bearer {host_jwt}"},
                    json={
                        "state": "PLAYING",
                        "track_id": "karaoke-1",
                        "track_title": "Campus Anthem",
                        "offset_ms": 0,
                    },
                )
                assert clk_start.status_code == 200

                async def _estimate_clock_offset() -> tuple[float, int, int]:
                    """3-ping RTT clock-skew estimator returning (offset_ms, started_at, offset)."""
                    samples: list[tuple[float, float, int, int]] = []
                    for _ in range(3):
                        t_send_perf = time.perf_counter()
                        c_res = await client.get(
                            f"/api/v1/rooms/{room_id}/clock",
                            headers={"Authorization": f"Bearer {host_jwt}"},
                        )
                        t_recv_perf = time.perf_counter()
                        recv_wall_ms = time.time() * 1000.0
                        rtt_ms = (t_recv_perf - t_send_perf) * 1000.0
                        data = c_res.json()
                        est_server_at_recv = data["server_now_ms"] + (rtt_ms / 2.0)
                        clock_offset = est_server_at_recv - recv_wall_ms
                        samples.append(
                            (
                                rtt_ms,
                                clock_offset,
                                int(data["started_at_ms"]),
                                int(data["offset_ms"]),
                            )
                        )
                    best = min(samples, key=lambda x: x[0])
                    return best[1], best[2], best[3]

                async def _estimate_client_with_rtt(
                    synthetic_delay_s: float,
                ) -> tuple[float, int, int]:
                    samples: list[tuple[float, float, int, int]] = []
                    for _ in range(3):
                        t_send_perf = time.perf_counter()
                        await asyncio.sleep(synthetic_delay_s / 2.0)
                        c_res = await client.get(
                            f"/api/v1/rooms/{room_id}/clock",
                            headers={"Authorization": f"Bearer {host_jwt}"},
                        )
                        await asyncio.sleep(synthetic_delay_s / 2.0)
                        t_recv_perf = time.perf_counter()
                        recv_wall_ms = time.time() * 1000.0
                        rtt_ms = (t_recv_perf - t_send_perf) * 1000.0
                        data = c_res.json()
                        est_server_at_recv = data["server_now_ms"] + (rtt_ms / 2.0)
                        clock_offset = est_server_at_recv - recv_wall_ms
                        samples.append(
                            (
                                rtt_ms,
                                clock_offset,
                                int(data["started_at_ms"]),
                                int(data["offset_ms"]),
                            )
                        )
                    best = min(samples, key=lambda x: x[0])
                    return best[1], best[2], best[3]

                _ = _estimate_clock_offset  # keep linter clean
                est_a, est_b = await asyncio.gather(
                    _estimate_client_with_rtt(0.010),
                    _estimate_client_with_rtt(0.130),
                )
                eval_wall_ms = time.time() * 1000.0
                playhead_a = ((eval_wall_ms + est_a[0]) - est_a[1]) + est_a[2]
                playhead_b = ((eval_wall_ms + est_b[0]) - est_b[1]) + est_b[2]
                assert abs(playhead_a - playhead_b) < 50.0
                assert statistics.pstdev([playhead_a, playhead_b]) < 50.0
    finally:
        await engine.dispose()
