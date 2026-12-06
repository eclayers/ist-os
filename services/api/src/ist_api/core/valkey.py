"""Typed async Valkey 9.2 client adapter using native DELIFEQ, HEXPIRE, and GEOSEARCH."""

from __future__ import annotations

import inspect
from collections.abc import Awaitable, Callable, Sequence
from typing import Any, cast

from valkey.asyncio import Valkey

from ist_api.core.config import settings


async def _resolve(value: Any) -> Any:
    """Await a valkey-py return value if it is an Awaitable."""
    if inspect.isawaitable(value):
        return await value
    return value


class ValkeyClient:
    """Typed wrapper around valkey-py 6.2 async client for IST OS ephemeral keyspaces."""

    def __init__(self, client: Valkey) -> None:
        self._client = client

    @classmethod
    def from_url(cls, url: str | None = None) -> ValkeyClient:
        """Construct a ValkeyClient from a valkey:// or redis:// URL."""
        target = url or settings.valkey_url
        factory = cast(Callable[..., Valkey], Valkey.from_url)
        client = factory(target, decode_responses=True)
        return cls(client)

    @property
    def raw(self) -> Valkey:
        """Expose underlying async Valkey client."""
        return self._client

    async def close(self) -> None:
        """Close underlying Valkey connections."""
        await self._client.aclose()

    async def _exec(self, *args: Any) -> Any:
        cmd = cast(Callable[..., Awaitable[Any]], self._client.execute_command)
        return await cmd(*args)

    # 1. qr:nonce:{session_id}:{nonce} (12s TTL + native DELIFEQ)
    @staticmethod
    def qr_nonce_key(session_id: str, nonce: str) -> str:
        return f"qr:nonce:{session_id}:{nonce}"

    async def acquire_qr_nonce(self, key: str, value: str, ttl_ms: int = 12_000) -> bool:
        """Set a single-use QR nonce or lock atomically with NX + PX."""
        res = await self._client.set(key, value, nx=True, px=ttl_ms)
        return bool(res)

    async def del_if_eq(self, key: str, expected: str) -> int:
        """Invoke Valkey 9.0+ native DELIFEQ command atomically without Lua."""
        res = await self._exec("DELIFEQ", key, expected)
        return int(res)

    # 2. att:live:{session_id} (Pub/Sub)
    @staticmethod
    def attendance_channel(session_id: str) -> str:
        return f"att:live:{session_id}"

    async def publish_attendance_event(self, session_id: str, payload: str) -> int:
        """Publish a post-commit attendance telemetry payload to Valkey Pub/Sub."""
        res = await self._client.publish(self.attendance_channel(session_id), payload)
        return int(res)

    # 3. auth:refresh:{user_id} (Hash HSET + native HEXPIRE per-field TTL)
    @staticmethod
    def refresh_hash_key(user_id: str) -> str:
        return f"auth:refresh:{user_id}"

    async def set_refresh_token_field(
        self,
        user_id: str,
        device_id: str,
        token_sha256: str,
        ttl_seconds: int = 7 * 86_400,
    ) -> list[int]:
        """Store a per-device refresh token hash and apply a native HEXPIRE field TTL."""
        key = self.refresh_hash_key(user_id)
        await _resolve(self._client.hset(key, device_id, token_sha256))
        return await self.hexpire(key, ttl_seconds, [device_id])

    async def hexpire(
        self,
        key: str,
        ttl_seconds: int,
        fields: Sequence[str],
        condition: str | None = None,
    ) -> list[int]:
        """Invoke Valkey 9.0+ native HEXPIRE command on specific Hash fields."""
        args: list[Any] = [key, ttl_seconds]
        if condition is not None:
            args.append(condition)
        args.extend(["FIELDS", len(fields), *fields])
        res = await self._exec("HEXPIRE", *args)
        return [int(item) for item in res]

    # 4. campus:geo:{campus_id} (Geospatial set + BYPOLYGON)
    @staticmethod
    def campus_geo_key(campus_id: str) -> str:
        return f"campus:geo:{campus_id}"

    async def add_geo_point(
        self,
        campus_id: str,
        longitude: float,
        latitude: float,
        member: str,
    ) -> int:
        """Register a campus/classroom coordinate in the campus geo set."""
        res = await self._client.geoadd(
            self.campus_geo_key(campus_id),
            (longitude, latitude, member),
        )
        return int(res)

    async def search_geo_radius(
        self,
        campus_id: str,
        longitude: float,
        latitude: float,
        radius_m: float,
    ) -> list[str]:
        """Query nearby geofence members within radius_m meters."""
        res = await self._client.geosearch(
            self.campus_geo_key(campus_id),
            longitude=longitude,
            latitude=latitude,
            radius=radius_m,
            unit="m",
        )
        return [str(item) for item in res]

    # 5. sla:watchdog:{campus_id} (Sorted Set)
    @staticmethod
    def sla_watchdog_key(campus_id: str) -> str:
        return f"sla:watchdog:{campus_id}"

    async def upsert_sla_deadline(
        self, campus_id: str, ticket_id: str, due_epoch: float
    ) -> int:
        """Track an open ticket SLA deadline in the campus watchdog ZSET."""
        res = await self._client.zadd(
            self.sla_watchdog_key(campus_id),
            {ticket_id: due_epoch},
        )
        return int(res)

    # 6. room:clock:{room_id} (Hash + HEXPIRE)
    @staticmethod
    def room_clock_key(room_id: str) -> str:
        return f"room:clock:{room_id}"

    async def set_room_clock(
        self,
        room_id: str,
        fields: dict[str, str],
        ttl_seconds: int = 3600,
    ) -> list[int]:
        """Store master-clock NTP state for a Live Room and apply HEXPIRE."""
        key = self.room_clock_key(room_id)
        await _resolve(self._client.hset(key, mapping=fields))
        return await self.hexpire(key, ttl_seconds, list(fields.keys()))

    # 7. rate:limit:{route}:{id} (Sliding Window ZSET)
    @staticmethod
    def rate_limit_key(route: str, identifier: str) -> str:
        return f"rate:limit:{route}:{identifier}"

    async def check_sliding_window_rate_limit(
        self,
        route: str,
        identifier: str,
        *,
        now_ms: int,
        window_ms: int,
        max_requests: int,
        member_id: str,
    ) -> bool:
        """Record a request timestamp and return True if within the sliding-window cap."""
        key = self.rate_limit_key(route, identifier)
        cutoff = now_ms - window_ms
        pipe = self._client.pipeline(transaction=True)
        pipe.zremrangebyscore(key, "-inf", cutoff)
        pipe.zadd(key, {member_id: float(now_ms)})
        pipe.zcard(key)
        pipe.pexpire(key, window_ms)
        results = await pipe.execute()
        count = int(results[2])
        return count <= max_requests
