import { createServer, type IncomingMessage, type ServerResponse } from "node:http";
import { Redis } from "@hocuspocus/extension-redis";
import { Server } from "@hocuspocus/server";
import { createRemoteJWKSet, importSPKI, jwtVerify, type JWTPayload } from "jose";
import { Pool } from "pg";
import * as Y from "yjs";

interface RoomAuthContext {
  userId: string;
  userCampusId: string;
  roomId: string;
  roomCampusId: string;
  isCrossCampus: boolean;
}

interface RoomJwtClaims extends JWTPayload {
  sub?: string;
  cid?: string;
  room_id?: string;
  room_campus_id?: string;
  room_mode?: string;
  can_write?: boolean;
  dpdp_verified?: boolean;
  xc?: boolean;
}

const port = Number(process.env.PORT ?? "1234");
const healthPort = Number(process.env.HEALTH_PORT ?? "1235");
const instanceName = process.env.INSTANCE_NAME ?? `yjs-sync-${port}`;
const valkeyHost = process.env.VALKEY_HOST ?? "localhost";
const valkeyPort = Number(process.env.VALKEY_PORT ?? "6379");
const databaseUrl =
  process.env.DATABASE_URL ??
  "postgresql://ist_app_rw:ist_dev_app_pw@localhost:6432/ist_os";
const jwksUrl =
  process.env.IST_API_JWKS_URL ??
  "http://localhost:8000/api/v1/identity/auth/.well-known/jwks.json";
const staticPublicKeyPem = process.env.IST_JWT_ED25519_PUBLIC_KEY_PEM ?? "";

const pgPool = new Pool({
  connectionString: databaseUrl,
  max: 10,
  idleTimeoutMillis: 30_000,
});

const remoteJwks = createRemoteJWKSet(new URL(jwksUrl), {
  cacheMaxAge: 10_000,
  cooldownDuration: 1_000,
});

const roomContextCache = new Map<string, RoomAuthContext>();

function normalizeRoomId(documentName: string): string {
  return documentName.startsWith("room:") ? documentName.slice(5) : documentName;
}

async function verifyRoomToken(token: string): Promise<RoomJwtClaims> {
  if (!token) {
    throw new Error("Missing Hocuspocus room token.");
  }
  if (staticPublicKeyPem.trim().length > 0) {
    const key = await importSPKI(staticPublicKeyPem, "EdDSA");
    const verified = await jwtVerify<RoomJwtClaims>(token, key, {
      algorithms: ["EdDSA"],
      audience: "hocuspocus-room",
    });
    return verified.payload;
  }
  const verified = await jwtVerify<RoomJwtClaims>(token, remoteJwks, {
    algorithms: ["EdDSA"],
    audience: "hocuspocus-room",
  });
  return verified.payload;
}

async function loadSnapshotFromPg(
  ctx: RoomAuthContext
): Promise<Uint8Array | null> {
  const client = await pgPool.connect();
  try {
    await client.query("BEGIN");
    await client.query(
      "SELECT set_config('app.campus_id', $1, true), set_config('app.user_id', $2, true), set_config('app.cross_campus', 'false', true)",
      [ctx.roomCampusId, ctx.userId]
    );
    const res = await client.query<{ state_vector: Buffer }>(
      "SELECT state_vector FROM live_rooms.yjs_snapshots WHERE room_id = $1",
      [ctx.roomId]
    );
    await client.query("COMMIT");
    const row = res.rows[0];
    return row ? new Uint8Array(row.state_vector) : null;
  } catch (err) {
    await client.query("ROLLBACK").catch(() => undefined);
    throw err;
  } finally {
    client.release();
  }
}

async function persistSnapshotToPg(
  ctx: RoomAuthContext,
  doc: Y.Doc
): Promise<void> {
  const stateVector = Buffer.from(Y.encodeStateAsUpdate(doc));
  const client = await pgPool.connect();
  try {
    await client.query("BEGIN");
    await client.query(
      "SELECT set_config('app.campus_id', $1, true), set_config('app.user_id', $2, true), set_config('app.cross_campus', 'false', true)",
      [ctx.roomCampusId, ctx.userId]
    );
    await client.query(
      `
      INSERT INTO live_rooms.yjs_snapshots (campus_id, room_id, state_vector, updated_at)
      VALUES ($1, $2, $3, now())
      ON CONFLICT (room_id) DO UPDATE
        SET state_vector = EXCLUDED.state_vector,
            updated_at = now()
      `,
      [ctx.roomCampusId, ctx.roomId, stateVector]
    );
    await client.query("COMMIT");
  } catch (err) {
    await client.query("ROLLBACK").catch(() => undefined);
    throw err;
  } finally {
    client.release();
  }
}

const hocuspocus = new Server({
  port,
  name: instanceName,
  debounce: 10_000,
  maxDebounce: 10_000,
  unloadImmediately: true,
  extensions: [
    new Redis({
      host: valkeyHost,
      port: valkeyPort,
      identifier: instanceName,
      prefix: "ist:yjs",
    }),
  ],
  async onAuthenticate(data) {
    const rawToken =
      data.token || data.requestParameters.get("token") || "";
    const claims = await verifyRoomToken(rawToken);
    const expectedRoomId = normalizeRoomId(data.documentName);

    if (!claims.dpdp_verified) {
      throw new Error("DPDP consent verification required for Live Rooms.");
    }
    if (!claims.room_id || claims.room_id !== expectedRoomId) {
      throw new Error("Room token does not match requested document.");
    }
    if (!claims.room_campus_id || !claims.sub || !claims.cid) {
      throw new Error("Incomplete room token claims.");
    }

    data.connectionConfig.readOnly = claims.can_write === false;

    const ctx: RoomAuthContext = {
      userId: String(claims.sub),
      userCampusId: String(claims.cid),
      roomId: String(claims.room_id),
      roomCampusId: String(claims.room_campus_id),
      isCrossCampus: Boolean(claims.xc),
    };
    roomContextCache.set(data.documentName, ctx);
    return ctx;
  },
  async onLoadDocument(data) {
    const ctx =
      (data.context as RoomAuthContext | undefined) ??
      roomContextCache.get(data.documentName);
    if (!ctx?.roomCampusId) {
      return;
    }
    const existing = await loadSnapshotFromPg(ctx);
    if (existing && existing.byteLength > 0) {
      Y.applyUpdate(data.document, existing);
    }
  },
  async onStoreDocument(data) {
    const ctx = roomContextCache.get(data.documentName);
    if (!ctx?.roomCampusId) {
      return;
    }
    await persistSnapshotToPg(ctx, data.document);
  },
  async onDisconnect(data) {
    if (data.clientsCount === 0) {
      const ctx =
        (data.context as RoomAuthContext | undefined) ??
        roomContextCache.get(data.documentName);
      if (ctx?.roomCampusId) {
        await persistSnapshotToPg(ctx, data.document);
      }
    }
  },
});

const healthServer = createServer(
  (req: IncomingMessage, res: ServerResponse) => {
    if (req.url === "/health") {
      res.writeHead(200, { "content-type": "application/json" });
      res.end(
        JSON.stringify({
          status: "ok",
          service: "yjs-sync",
          instance: instanceName,
          connections: hocuspocus.hocuspocus.getConnectionsCount(),
          documents: hocuspocus.hocuspocus.getDocumentsCount(),
        })
      );
      return;
    }
    res.writeHead(404);
    res.end();
  }
);

async function shutdown(): Promise<void> {
  hocuspocus.hocuspocus.flushPendingStores();
  await hocuspocus.destroy().catch(() => undefined);
  await pgPool.end().catch(() => undefined);
  healthServer.close();
  process.exit(0);
}

process.on("SIGTERM", () => {
  void shutdown();
});
process.on("SIGINT", () => {
  void shutdown();
});

async function main(): Promise<void> {
  await hocuspocus.listen();
  healthServer.listen(healthPort, "0.0.0.0");
}

void main();
