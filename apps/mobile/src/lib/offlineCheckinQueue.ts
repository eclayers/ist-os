import {
  attendanceCheckinRouteApiV1AttendanceCheckinPost,
  type AttendanceCheckInRequest,
} from "@ist-os/contracts";
import { apiClient } from "./apiClient";

export interface SqliteExecutor {
  execAsync(source: string): Promise<void>;
  runAsync(
    source: string,
    params: (string | number | null)[]
  ): Promise<unknown>;
  getAllAsync<T>(
    source: string,
    params: (string | number | null)[]
  ): Promise<T[]>;
}

export interface PendingCheckinRow {
  idempotency_key: string;
  payload_json: string;
  client_captured_at: string;
  attempts: number;
  last_error: string | null;
}

export async function initOfflineCheckinWalDb(
  db: SqliteExecutor
): Promise<void> {
  await db.execAsync(`
    PRAGMA journal_mode = WAL;
    PRAGMA synchronous = NORMAL;
    CREATE TABLE IF NOT EXISTS pending_checkins (
      idempotency_key TEXT PRIMARY KEY NOT NULL,
      payload_json TEXT NOT NULL,
      client_captured_at TEXT NOT NULL,
      attempts INTEGER NOT NULL DEFAULT 0,
      last_error TEXT,
      created_at TEXT NOT NULL
    );
  `);
}

export async function enqueueOfflineCheckin(
  db: SqliteExecutor,
  payload: AttendanceCheckInRequest
): Promise<void> {
  const offlinePayload: AttendanceCheckInRequest = {
    ...payload,
    is_offline_sync: true,
  };
  await db.runAsync(
    `INSERT OR IGNORE INTO pending_checkins (
      idempotency_key, payload_json, client_captured_at, attempts, created_at
    ) VALUES (?, ?, ?, 0, ?)`,
    [
      offlinePayload.idempotency_key,
      JSON.stringify(offlinePayload),
      offlinePayload.client_captured_at,
      new Date().toISOString(),
    ]
  );
}

export async function listPendingCheckins(
  db: SqliteExecutor
): Promise<PendingCheckinRow[]> {
  return db.getAllAsync<PendingCheckinRow>(
    `SELECT idempotency_key, payload_json, client_captured_at, attempts, last_error
     FROM pending_checkins
     ORDER BY created_at ASC`,
    []
  );
}

export async function flushOfflineCheckins(db: SqliteExecutor): Promise<{
  synced: number;
  failed: number;
  remaining: number;
}> {
  const pending = await listPendingCheckins(db);
  let synced = 0;
  let failed = 0;

  for (const row of pending) {
    try {
      const payload = JSON.parse(row.payload_json) as AttendanceCheckInRequest;
      const res = await attendanceCheckinRouteApiV1AttendanceCheckinPost({
        client: apiClient,
        body: { ...payload, is_offline_sync: true },
        throwOnError: false,
      });

      if (res.response.ok) {
        await db.runAsync(
          `DELETE FROM pending_checkins WHERE idempotency_key = ?`,
          [row.idempotency_key]
        );
        synced += 1;
      } else if (res.response.status >= 400 && res.response.status < 500) {
        await db.runAsync(
          `DELETE FROM pending_checkins WHERE idempotency_key = ?`,
          [row.idempotency_key]
        );
        failed += 1;
      } else {
        await db.runAsync(
          `UPDATE pending_checkins SET attempts = attempts + 1, last_error = ? WHERE idempotency_key = ?`,
          [`HTTP ${res.response.status}`, row.idempotency_key]
        );
        failed += 1;
      }
    } catch (err) {
      await db.runAsync(
        `UPDATE pending_checkins SET attempts = attempts + 1, last_error = ? WHERE idempotency_key = ?`,
        [
          err instanceof Error ? err.message : "Network error",
          row.idempotency_key,
        ]
      );
      failed += 1;
    }
  }

  const remainingRows = await listPendingCheckins(db);
  return { synced, failed, remaining: remainingRows.length };
}

export async function openExpoSqliteCheckinDb(): Promise<SqliteExecutor> {
  const SQLite = await import("expo-sqlite");
  const db = await SQLite.openDatabaseAsync("ist_os_offline_checkins.db");
  await initOfflineCheckinWalDb(db);
  return db;
}
