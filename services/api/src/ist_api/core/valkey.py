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

    # 1. qr:nonce:{session_id}:{student_id}:{nonce} (12s TTL + native DELIFEQ)
    @staticmethod
    def qr_nonce_key(session_id: str, nonce: str, student_id: str | None = None) -> str:
        if student_id is None:
            return f"qr:nonce:{session_id}:{nonce}"
        return f"qr:nonce:{session_id}:{student_id}:{nonce}"

    async def acquire_qr_nonce(self, key: str, value: str, ttl_ms: int = 12_000) -> bool:
        """Set a single-use QR nonce or lock atomically with NX + PX."""
        res = await self._client.set(key, value, nx=True, px=ttl_ms)
        return bool(res)

    async def del_if_eq(self, key: str, expected: str) -> int:
        """Invoke Valkey 9.0+ native DELIFEQ command atomically without Lua."""
        res = await self._exec("DELIFEQ", key, expected)
        return int(res)

    # 1b. auth:webauthn:{challenge_id} & ws:ticket:{ticket_id} (atomic DELIFEQ)
    @staticmethod
    def webauthn_challenge_key(challenge_id: str) -> str:
        return f"auth:webauthn:{challenge_id}"

    async def store_webauthn_challenge(
        self, challenge_id: str, payload: str, ttl_seconds: int = 300
    ) -> None:
        await self._client.set(
            self.webauthn_challenge_key(challenge_id),
            payload,
            ex=ttl_seconds,
        )

    async def consume_webauthn_challenge(self, challenge_id: str) -> str | None:
        key = self.webauthn_challenge_key(challenge_id)
        val = await self._client.get(key)
        if val is None:
            return None
        consumed = await self.del_if_eq(key, str(val))
        return str(val) if consumed == 1 else None

    @staticmethod
    def ws_ticket_key(ticket_id: str) -> str:
        return f"ws:ticket:{ticket_id}"

    async def store_ws_ticket(
        self, ticket_id: str, payload: str, ttl_seconds: int = 30
    ) -> None:
        await self._client.set(
            self.ws_ticket_key(ticket_id),
            payload,
            ex=ttl_seconds,
        )

    async def consume_ws_ticket(self, ticket_id: str) -> str | None:
        key = self.ws_ticket_key(ticket_id)
        val = await self._client.get(key)
        if val is None:
            return None
        consumed = await self.del_if_eq(key, str(val))
        return str(val) if consumed == 1 else None

    # 2. att:live:{session_id} & ops:sla:{campus_id} (Pub/Sub)
    @staticmethod
    def attendance_channel(session_id: str) -> str:
        return f"att:live:{session_id}"

    @staticmethod
    def ops_sla_channel(campus_id: str) -> str:
        return f"ops:sla:{campus_id}"

    async def publish_attendance_event(self, session_id: str, payload: str) -> int:
        """Publish a post-commit attendance telemetry payload to Valkey Pub/Sub."""
        res = await self._client.publish(self.attendance_channel(session_id), payload)
        return int(res)

    async def publish_ops_sla_event(self, campus_id: str, payload: str) -> int:
        """Publish an SLA radar tick/escalation payload to Valkey Pub/Sub."""
        res = await self._client.publish(self.ops_sla_channel(campus_id), payload)
        return int(res)

    # 3. auth:refresh:{user_id} (Hash HSET + native HEXPIRE per-field TTL + reuse panic)
    @staticmethod
    def refresh_hash_key(user_id: str) -> str:
        return f"auth:refresh:{user_id}"

    @staticmethod
    def refresh_meta_key(token_sha256: str) -> str:
        return f"auth:refresh:meta:{token_sha256}"

    async def set_refresh_token_field(
        self,
        user_id: str,
        device_id: str,
        token_sha256: str,
        ttl_seconds: int = 7 * 86_400,
        campus_id: str | None = None,
    ) -> list[int]:
        """Store a per-device refresh token hash and apply a native HEXPIRE field TTL."""
        key = self.refresh_hash_key(user_id)
        await _resolve(self._client.hset(key, device_id, token_sha256))
        if campus_id is not None:
            meta_payload = f"{user_id}:{campus_id}:{device_id}:ACTIVE"
            await self._client.set(
                self.refresh_meta_key(token_sha256), meta_payload, ex=ttl_seconds
            )
        return await self.hexpire(key, ttl_seconds, [device_id])

    async def get_refresh_meta(self, token_sha256: str) -> str | None:
        val = await self._client.get(self.refresh_meta_key(token_sha256))
        return str(val) if val is not None else None

    async def mark_refresh_rotated(
        self, token_sha256: str, user_id: str, campus_id: str, device_id: str, ttl_seconds: int
    ) -> None:
        await self._client.set(
            self.refresh_meta_key(token_sha256),
            f"{user_id}:{campus_id}:{device_id}:ROTATED",
            ex=ttl_seconds,
        )

    async def get_active_refresh_hash(self, user_id: str, device_id: str) -> str | None:
        val = await _resolve(self._client.hget(self.refresh_hash_key(user_id), device_id))
        return str(val) if val is not None else None

    async def revoke_all_refresh_tokens(self, user_id: str) -> int:
        res = await self._client.delete(self.refresh_hash_key(user_id))
        return int(res)

    async def revoke_device_refresh_token(self, user_id: str, device_id: str) -> int:
        res = await _resolve(self._client.hdel(self.refresh_hash_key(user_id), device_id))
        return int(res)

    # 3b. Blind-token issuance per-cycle idempotency cap
    async def claim_anon_cycle_slot(
        self, cycle_slug: str, user_id: str, ttl_seconds: int = 14 * 86_400
    ) -> bool:
        key = f"anon:issued:{cycle_slug}:{user_id}"
        res = await self._client.set(key, "1", nx=True, ex=ttl_seconds)
        return bool(res)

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

    async def remove_sla_deadline(self, campus_id: str, ticket_id: str) -> int:
        """Remove a resolved ticket from the campus watchdog ZSET."""
        res = await self._client.zrem(self.sla_watchdog_key(campus_id), ticket_id)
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

    async def get_room_clock(self, room_id: str) -> dict[str, str]:
        """Fetch master-clock NTP state hash for a Live Room."""
        raw = await _resolve(self._client.hgetall(self.room_clock_key(room_id)))
        return {str(k): str(v) for k, v in dict(raw or {}).items()}

    @staticmethod
    def room_events_channel(room_id: str) -> str:
        return f"room:events:{room_id}"

    async def publish_room_event(self, room_id: str, payload: str) -> int:
        """Publish room mode/clock/stage events to Valkey Pub/Sub."""
        res = await self._client.publish(self.room_events_channel(room_id), payload)
        return int(res)

    # 6b. Phase 4A: Forge webhook delivery dedup + Pulse feed fan-out (max 200, 24h TTL)
    @staticmethod
    def forge_delivery_key(delivery_uuid: str) -> str:
        return f"forge:webhook:delivery:{delivery_uuid}"

    async def claim_forge_delivery_id(
        self, delivery_uuid: str, ttl_seconds: int = 86_400
    ) -> bool:
        """Atomically deduplicate X-Forgejo-Delivery UUID for 24h via SET NX EX."""
        res = await self._client.set(
            self.forge_delivery_key(delivery_uuid),
            "1",
            nx=True,
            ex=ttl_seconds,
        )
        return bool(res)

    @staticmethod
    def pulse_feed_key(user_id: str) -> str:
        return f"pulse:feed:{user_id}"

    @staticmethod
    def pulse_events_channel(campus_id: str) -> str:
        return f"pulse:events:{campus_id}"

    async def push_pulse_feed_item(
        self,
        user_id: str,
        post_id: str,
        score_ms: float,
        *,
        max_items: int = 200,
        ttl_seconds: int = 86_400,
    ) -> None:
        """Cache up to 200 post IDs per user in Valkey with 24h TTL."""
        key = self.pulse_feed_key(user_id)
        pipe = self._client.pipeline(transaction=True)
        pipe.zadd(key, {post_id: score_ms})
        pipe.zremrangebyrank(key, 0, -(max_items + 1))
        pipe.expire(key, ttl_seconds)
        await pipe.execute()

    async def get_pulse_feed_ids(self, user_id: str, limit: int = 50) -> list[str]:
        """Return newest cached post IDs for user from Valkey."""
        res = await _resolve(
            self._client.zrevrange(self.pulse_feed_key(user_id), 0, max(0, limit - 1))
        )
        return [str(item) for item in (res or [])]

    async def publish_pulse_event(self, campus_id: str, payload: str) -> int:
        """Publish IST Pulse fan-out event to campus Valkey Pub/Sub channel."""
        res = await self._client.publish(self.pulse_events_channel(campus_id), payload)
        return int(res)

    # 7. rate:limit:{route}:{id} (Sliding Window ZSET) & ai:proposal:{id} (DELIFEQ)
    @staticmethod
    def ai_proposal_key(proposal_id: str) -> str:
        return f"ai:proposal:{proposal_id}"

    async def store_ai_proposal(
        self, proposal_id: str, payload: str, ttl_seconds: int = 300
    ) -> None:
        """Store a single-use HITL AI action proposal with 5-minute TTL."""
        await self._client.set(self.ai_proposal_key(proposal_id), payload, ex=ttl_seconds)

    async def get_ai_proposal(self, proposal_id: str) -> str | None:
        """Fetch raw AI action proposal JSON without consuming it."""
        val = await self._client.get(self.ai_proposal_key(proposal_id))
        return str(val) if val is not None else None

    async def consume_ai_proposal_if_eq(self, proposal_id: str, expected: str) -> bool:
        """Atomically consume a single-use HITL AI proposal via native Valkey DELIFEQ."""
        consumed = await self.del_if_eq(self.ai_proposal_key(proposal_id), expected)
        return consumed == 1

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
