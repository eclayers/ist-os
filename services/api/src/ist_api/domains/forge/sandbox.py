"""Isolated CI Sandbox Drivers: Firecracker v1.18 (Prod) & Hardened Docker (Dev/Test)."""

from __future__ import annotations

import asyncio
import contextlib
import time
from dataclasses import dataclass
from typing import Any, Literal, Protocol
from uuid import uuid4

import httpx

from ist_api.core.config import settings


@dataclass(frozen=True, slots=True)
class SandboxRunResult:
    """Deterministic outcome of an isolated student code execution."""

    status: Literal["PASSED", "FAILED"]
    exit_code: int
    stdout: str
    stderr: str
    timed_out: bool
    duration_ms: int
    driver: str


class SandboxDriver(Protocol):
    """Abstract CI execution driver."""

    async def run(self, *, script_source: str, timeout_sec: int | None = None) -> SandboxRunResult:
        """Execute untrusted student code inside an isolated sandbox."""
        ...


class FirecrackerMicroVMDriver:
    """Production Firecracker v1.18 microVM driver via Forgejo Runner v13.1 gRPC/HTTP bridge."""

    def __init__(self, endpoint: str) -> None:
        self.endpoint = endpoint.rstrip("/")

    async def run(self, *, script_source: str, timeout_sec: int | None = None) -> SandboxRunResult:
        started = time.perf_counter()
        effective_timeout = min(90, timeout_sec or 90)
        async with httpx.AsyncClient(timeout=float(effective_timeout + 5)) as client:
            resp = await client.post(
                f"{self.endpoint}/v1/microvm/execute",
                json={
                    "vcpu_count": 2,
                    "mem_size_mib": 2048,
                    "timeout_sec": effective_timeout,
                    "egress_policy": "internal-mirror-only",
                    "runtime": "python3.13",
                    "script_source": script_source,
                },
            )
            resp.raise_for_status()
            payload: dict[str, Any] = resp.json()
        duration_ms = int((time.perf_counter() - started) * 1000)
        exit_code = int(payload.get("exit_code", 1))
        timed_out = bool(payload.get("timed_out", False))
        status: Literal["PASSED", "FAILED"] = (
            "PASSED" if exit_code == 0 and not timed_out else "FAILED"
        )
        return SandboxRunResult(
            status=status,
            exit_code=exit_code,
            stdout=str(payload.get("stdout", ""))[:4000],
            stderr=str(payload.get("stderr", ""))[:4000],
            timed_out=timed_out,
            duration_ms=duration_ms,
            driver="firecracker-v1.18",
        )


class HardenedDockerSandboxDriver:
    """Non-production hardened Docker sandbox (--network=none, --read-only, --cap-drop=ALL)."""

    def __init__(self, *, image: str, default_timeout_sec: int) -> None:
        self.image = image
        self.default_timeout_sec = default_timeout_sec

    async def run(self, *, script_source: str, timeout_sec: int | None = None) -> SandboxRunResult:
        if settings.environment == "production":
            raise RuntimeError("HardenedDockerSandboxDriver is forbidden in production.")

        started = time.perf_counter()
        effective_timeout = max(1, min(30, timeout_sec or self.default_timeout_sec))
        container_name = f"ist-sbx-{uuid4().hex[:12]}"

        # Strictly invoke docker via create_subprocess_exec argument list (NEVER shell=True)
        cmd_args = [
            "docker",
            "run",
            "--rm",
            "--name",
            container_name,
            "--network=none",
            "--read-only",
            "--tmpfs",
            "/tmp:rw,noexec,nosuid,size=64m",
            "--cap-drop=ALL",
            "--security-opt=no-new-privileges:true",
            "--user",
            "65534:65534",
            "--cpus=1.0",
            "--memory=256m",
            "--memory-swap=256m",
            "--pids-limit=32",
            self.image,
            "python",
            "-I",
            "-c",
            script_source,
        ]

        proc = await asyncio.create_subprocess_exec(
            *cmd_args,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        timed_out = False
        try:
            stdout_b, stderr_b = await asyncio.wait_for(
                proc.communicate(),
                timeout=float(effective_timeout),
            )
            exit_code = proc.returncode if proc.returncode is not None else 1
        except TimeoutError:
            timed_out = True
            exit_code = 137
            with contextlib.suppress(ProcessLookupError):
                proc.kill()
            rm_proc = await asyncio.create_subprocess_exec(
                "docker",
                "rm",
                "-f",
                container_name,
                stdout=asyncio.subprocess.DEVNULL,
                stderr=asyncio.subprocess.DEVNULL,
            )
            await rm_proc.wait()
            stdout_b, stderr_b = b"", b"Sandbox execution timed out and container was terminated."

        duration_ms = int((time.perf_counter() - started) * 1000)
        status: Literal["PASSED", "FAILED"] = (
            "PASSED" if exit_code == 0 and not timed_out else "FAILED"
        )
        return SandboxRunResult(
            status=status,
            exit_code=exit_code,
            stdout=stdout_b.decode("utf-8", errors="replace")[:4000],
            stderr=stderr_b.decode("utf-8", errors="replace")[:4000],
            timed_out=timed_out,
            duration_ms=duration_ms,
            driver="hardened-docker-local",
        )


def get_sandbox_driver() -> SandboxDriver:
    """Select Firecracker v1.18 in production (fail-closed) or Hardened Docker in dev/test."""
    if settings.environment == "production":
        if settings.sandbox_driver != "firecracker" or not settings.firecracker_runner_endpoint:
            raise RuntimeError(
                "Production fail-closed: Firecracker v1.18 microVM driver is mandatory."
            )
        return FirecrackerMicroVMDriver(settings.firecracker_runner_endpoint)

    if settings.sandbox_driver == "firecracker":
        if not settings.firecracker_runner_endpoint:
            raise RuntimeError(
                "Firecracker driver selected without IST_FIRECRACKER_RUNNER_ENDPOINT."
            )
        return FirecrackerMicroVMDriver(settings.firecracker_runner_endpoint)

    return HardenedDockerSandboxDriver(
        image=settings.sandbox_docker_image,
        default_timeout_sec=settings.sandbox_timeout_sec,
    )
