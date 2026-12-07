"""Orchestrate live FastAPI (:8000), Anon-Pulse (:8001), and Next.js (:3000) for Phase 3 gates."""

from __future__ import annotations

import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

REPO_ROOT = Path(__file__).resolve().parents[4]
WEB_DIR = REPO_ROOT / "apps" / "web"
VENV_PY = REPO_ROOT / ".venv" / "Scripts" / "python.exe"


def _wait_ready(url: str, timeout_sec: float = 45.0) -> None:
    deadline = time.monotonic() + timeout_sec
    last_err: str = "no response"
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(url, timeout=2.0) as resp:
                if 200 <= resp.status < 400:
                    return
        except Exception as exc:  # noqa: BLE001
            last_err = str(exc)
        time.sleep(0.5)
    raise RuntimeError(f"Service did not become ready at {url}: {last_err}")


def main() -> int:
    priv = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    priv_pem = priv.private_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PrivateFormat.PKCS8,
        encryption_algorithm=serialization.NoEncryption(),
    ).decode("ascii")
    pub_pem = priv.public_key().public_bytes(
        encoding=serialization.Encoding.PEM,
        format=serialization.PublicFormat.SubjectPublicKeyInfo,
    ).decode("ascii")

    api_env = os.environ.copy()
    api_env["IST_ANON_RSA_PRIVATE_KEY_PEM"] = priv_pem
    api_env["IST_ANON_RSA_PUBLIC_KEY_PEM"] = pub_pem

    anon_env = os.environ.copy()
    anon_env["IST_ANON_RSA_PUBLIC_KEY_PEM"] = pub_pem
    anon_env["IST_ANON_JITTER_MIN_SEC"] = "1"
    anon_env["IST_ANON_JITTER_MAX_SEC"] = "2"

    web_env = os.environ.copy()
    web_env["IST_API_ORIGIN"] = "http://127.0.0.1:8000"
    web_env["NEXT_PUBLIC_ANON_PULSE_ORIGIN"] = "http://localhost:8001"
    web_env["NEXT_PUBLIC_WS_ORIGIN"] = "ws://localhost:8000"

    procs: list[subprocess.Popen[bytes]] = []
    try:
        api_proc = subprocess.Popen(
            [
                str(VENV_PY),
                "-m",
                "uvicorn",
                "ist_api.main:app",
                "--host",
                "127.0.0.1",
                "--port",
                "8000",
            ],
            cwd=str(REPO_ROOT),
            env=api_env,
        )
        procs.append(api_proc)

        anon_proc = subprocess.Popen(
            [
                str(VENV_PY),
                "-m",
                "uvicorn",
                "ist_anon_pulse.main:app",
                "--host",
                "127.0.0.1",
                "--port",
                "8001",
            ],
            cwd=str(REPO_ROOT),
            env=anon_env,
        )
        procs.append(anon_proc)

        pnpm_cmd = "pnpm.cmd" if os.name == "nt" else "pnpm"
        web_proc = subprocess.Popen(
            [
                pnpm_cmd,
                "--filter",
                "@ist-os/web",
                "exec",
                "next",
                "start",
                "-p",
                "3000",
                "-H",
                "localhost",
            ],
            cwd=str(REPO_ROOT),
            env=web_env,
        )
        procs.append(web_proc)

        _wait_ready("http://127.0.0.1:8000/healthz")
        _wait_ready("http://127.0.0.1:8001/healthz")
        _wait_ready("http://localhost:3000/login")

        pw_rc = subprocess.run(
            [
                pnpm_cmd,
                "--filter",
                "@ist-os/web",
                "exec",
                "playwright",
                "test",
                "tests/e2e/phase3_gates.spec.ts",
            ],
            cwd=str(REPO_ROOT),
            env=web_env,
        ).returncode
        if pw_rc != 0:
            return pw_rc

        lh_rc = subprocess.run(
            ["node", str(WEB_DIR / "tests" / "e2e" / "lighthouse_gate.mjs")],
            cwd=str(WEB_DIR),
            env=web_env,
        ).returncode
        return lh_rc
    finally:
        for p in reversed(procs):
            if p.poll() is None:
                p.terminate()
        for p in reversed(procs):
            try:
                p.wait(timeout=5)
            except subprocess.TimeoutExpired:
                p.kill()


if __name__ == "__main__":
    sys.exit(main())
