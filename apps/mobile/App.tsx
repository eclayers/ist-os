import {
  attendanceCheckinRouteApiV1AttendanceCheckinPost,
  attendanceSimulatorRouteApiV1AttendanceSimulatorGet,
  bindDeviceRouteApiV1IdentityDevicesBindPost,
  getMeRouteApiV1IdentityMeGet,
  oidcBootstrapRouteApiV1IdentityAuthOidcBootstrapPost,
  type AttendanceSimulatorResponse,
  type UserProfileResponse,
} from "@ist-os/contracts";
import { NEO_SWISS_PALETTE, TYPOGRAPHY_SCALES } from "@ist-os/ui-tokens";
import {
  QueryClient,
  QueryClientProvider,
  useQuery,
} from "@tanstack/react-query";
import { CameraView, useCameraPermissions } from "expo-camera";
import * as Crypto from "expo-crypto";
import { useEffect, useState } from "react";
import {
  Pressable,
  SafeAreaView,
  ScrollView,
  StyleSheet,
  Text,
  TextInput,
  View,
} from "react-native";
import { create } from "zustand";
import {
  apiClient,
  clearMobileSession,
  getMobileSession,
  refreshMobileSessionSingleFlight,
} from "./src/lib/apiClient";
import {
  scanStrongestClassroomBeacon,
  type ClassroomBeaconReading,
} from "./src/lib/bleScanner";
import {
  buildCanonicalCheckinPayload,
  getOrCreateHardwareDeviceKeypair,
  signCheckinPayloadDerB64,
} from "./src/lib/deviceKeys";
import {
  enqueueOfflineCheckin,
  flushOfflineCheckins,
  listPendingCheckins,
  openExpoSqliteCheckinDb,
  type SqliteExecutor,
} from "./src/lib/offlineCheckinQueue";

type MobileTab = "horizon" | "scanner" | "simulator";

const useMobileUiStore = create<{
  activeTab: MobileTab;
  setActiveTab: (tab: MobileTab) => void;
}>((set) => ({
  activeTab: "horizon",
  setActiveTab: (activeTab) => set({ activeTab }),
}));

const mobileQueryClient = new QueryClient();

function CompanionShell() {
  const activeTab = useMobileUiStore((s) => s.activeTab);
  const setActiveTab = useMobileUiStore((s) => s.setActiveTab);

  const [campusId] = useState("019b0000-0000-7000-8000-000000000001");
  const [email, setEmail] = useState("student.pne-dypu@ist.edu.in");
  const [sessionReady, setSessionReady] = useState(false);
  const [statusLog, setStatusLog] = useState("Ready (Expo SDK 58 Custom Dev Build)");
  const [beacon, setBeacon] = useState<ClassroomBeaconReading | null>(null);
  const [sqliteDb, setSqliteDb] = useState<SqliteExecutor | null>(null);
  const [pendingCount, setPendingCount] = useState(0);
  const [cameraPermission, requestCameraPermission] = useCameraPermissions();
  const [scanningQr, setScanningQr] = useState(false);

  useEffect(() => {
    void openExpoSqliteCheckinDb().then(async (db) => {
      setSqliteDb(db);
      const pending = await listPendingCheckins(db);
      setPendingCount(pending.length);
    });
    void refreshMobileSessionSingleFlight().then((sess) => {
      if (sess) setSessionReady(true);
    });
  }, []);

  const profileQuery = useQuery<UserProfileResponse>({
    queryKey: ["mobile", "me"],
    enabled: sessionReady && Boolean(getMobileSession()),
    queryFn: async () => {
      const res = await getMeRouteApiV1IdentityMeGet({
        client: apiClient,
        throwOnError: true,
      });
      return res.data;
    },
  });

  const simQuery = useQuery<AttendanceSimulatorResponse>({
    queryKey: ["mobile", "simulator"],
    enabled: sessionReady && Boolean(getMobileSession()),
    queryFn: async () => {
      const res = await attendanceSimulatorRouteApiV1AttendanceSimulatorGet({
        client: apiClient,
        throwOnError: true,
      });
      return res.data;
    },
  });

  const handleBootstrap = async () => {
    try {
      const res = await oidcBootstrapRouteApiV1IdentityAuthOidcBootstrapPost({
        client: apiClient,
        body: { campus_id: campusId, dev_email: email.trim() },
        throwOnError: true,
      });
      setStatusLog(
        `Verified ${res.data.full_name} (${res.data.role}). Complete passkey step-up in Custom Dev Build.`
      );
    } catch (err) {
      setStatusLog(
        err instanceof Error ? err.message : "OIDC bootstrap failed."
      );
    }
  };

  const handleBleScan = async () => {
    setStatusLog("Scanning BLE classroom beacons...");
    const reading = await scanStrongestClassroomBeacon(2500);
    setBeacon(reading);
    setStatusLog(
      reading
        ? `Beacon ${reading.beaconId} RSSI ${reading.rssi} dBm (${reading.meetsThreshold ? "PROXIMITY OK" : "TOO FAR"})`
        : "No BLE beacon detected nearby."
    );
  };

  const handleQrScanned = async (rawData: string) => {
    setScanningQr(false);
    try {
      const parsed = JSON.parse(rawData) as {
        sid: string;
        slot: number;
        hmac: string;
      };
      const keys = await getOrCreateHardwareDeviceKeypair();
      const idempotencyKey = Crypto.randomUUID();
      const qrNonce = Crypto.randomUUID();
      const canonical = buildCanonicalCheckinPayload({
        sessionId: parsed.sid,
        qrSlot: parsed.slot,
        qrNonce,
        idempotencyKey,
      });
      const sigB64 = signCheckinPayloadDerB64(keys.privateKeyHex, canonical);
      const payload = {
        session_id: parsed.sid,
        qr_slot: parsed.slot,
        qr_nonce: qrNonce,
        qr_hmac: parsed.hmac,
        idempotency_key: idempotencyKey,
        device_pubkey_pem: keys.publicKeyPem,
        device_signature_b64: sigB64,
        client_captured_at: new Date().toISOString(),
        is_offline_sync: false,
        ble_beacon_id: beacon?.beaconId ?? null,
        ble_rssi: beacon?.rssi ?? null,
      };

      try {
        const res = await attendanceCheckinRouteApiV1AttendanceCheckinPost({
          client: apiClient,
          body: payload,
          throwOnError: true,
        });
        setStatusLog(`Check-in recorded: ${res.data.status} (${res.data.source})`);
      } catch {
        if (sqliteDb) {
          await enqueueOfflineCheckin(sqliteDb, payload);
          const pending = await listPendingCheckins(sqliteDb);
          setPendingCount(pending.length);
          setStatusLog(`Queued offline in SQLite WAL (${pending.length} pending).`);
        }
      }
    } catch {
      setStatusLog("Invalid classroom QR payload.");
    }
  };

  const handleFlushQueue = async () => {
    if (!sqliteDb) return;
    const result = await flushOfflineCheckins(sqliteDb);
    setPendingCount(result.remaining);
    setStatusLog(
      `WAL Flush: synced=${result.synced}, remaining=${result.remaining}`
    );
  };

  const handleBindPreviewKey = async () => {
    const keys = await getOrCreateHardwareDeviceKeypair();
    setStatusLog(
      `Hardware ECDSA P-256 key ready (${keys.publicKeyPem.slice(27, 47)}...). Bind endpoint: ${bindDeviceRouteApiV1IdentityDevicesBindPost.name}`
    );
  };

  return (
    <SafeAreaView style={styles.root}>
      <View style={styles.header}>
        <Text style={styles.monoBadge}>IST OS // EXPO SDK 58 DEV BUILD</Text>
        <Text style={styles.title}>
          {profileQuery.data ? profileQuery.data.full_name : "Mobile Companion"}
        </Text>
        <Text style={styles.mutedText}>{statusLog}</Text>
      </View>

      <ScrollView contentContainerStyle={styles.content}>
        {activeTab === "horizon" ? (
          <View style={styles.card}>
            <Text style={styles.sectionTitle}>Institutional Sign-In</Text>
            <TextInput
              value={email}
              onChangeText={setEmail}
              style={styles.input}
              autoCapitalize="none"
              placeholder="student.pne-dypu@ist.edu.in"
              placeholderTextColor={NEO_SWISS_PALETTE.inkMuted}
            />
            <Pressable style={styles.primaryBtn} onPress={handleBootstrap}>
              <Text style={styles.btnText}>Verify Institutional Identity</Text>
            </Pressable>
            <Pressable style={styles.secondaryBtn} onPress={handleBindPreviewKey}>
              <Text style={styles.btnText}>Provision ECDSA Device Key</Text>
            </Pressable>
            {sessionReady ? (
              <Pressable
                style={styles.secondaryBtn}
                onPress={() => {
                  void clearMobileSession().then(() => setSessionReady(false));
                }}
              >
                <Text style={styles.btnText}>Sign Out (Clear SecureStore)</Text>
              </Pressable>
            ) : null}
          </View>
        ) : null}

        {activeTab === "scanner" ? (
          <View style={styles.card}>
            <Text style={styles.sectionTitle}>
              Triple-Signal QR + BLE Check-In
            </Text>
            <Text style={styles.monoText}>
              SQLite WAL Pending Queue: {pendingCount}
            </Text>
            <Pressable style={styles.secondaryBtn} onPress={handleBleScan}>
              <Text style={styles.btnText}>Scan Classroom BLE Beacon</Text>
            </Pressable>
            <Pressable
              style={styles.primaryBtn}
              onPress={async () => {
                if (!cameraPermission?.granted) {
                  await requestCameraPermission();
                }
                setScanningQr((v) => !v);
              }}
            >
              <Text style={styles.btnText}>
                {scanningQr ? "Close QR Camera" : "Open 5s QR Scanner"}
              </Text>
            </Pressable>
            {scanningQr && cameraPermission?.granted ? (
              <View style={styles.cameraBox}>
                <CameraView
                  style={styles.camera}
                  barcodeScannerSettings={{ barcodeTypes: ["qr"] }}
                  onBarcodeScanned={(ev) => {
                    void handleQrScanned(ev.data);
                  }}
                />
              </View>
            ) : null}
            <Pressable style={styles.secondaryBtn} onPress={handleFlushQueue}>
              <Text style={styles.btnText}>Sync Offline SQLite WAL Queue</Text>
            </Pressable>
          </View>
        ) : null}

        {activeTab === "simulator" ? (
          <View style={styles.card}>
            <Text style={styles.sectionTitle}>Safe-Bunk Telemetry</Text>
            {(simQuery.data?.courses ?? []).map((c) => (
              <View key={c.course_id} style={styles.courseRow}>
                <Text style={styles.btnText}>{c.course_code}</Text>
                <Text style={styles.monoBadge}>
                  {c.attendance_pct}% // B_SAFE:{c.b_safe} // R_NEEDED:
                  {c.r_needed}
                </Text>
              </View>
            ))}
          </View>
        ) : null}
      </ScrollView>

      <View style={styles.dock}>
        {(["horizon", "scanner", "simulator"] as const).map((tab) => (
          <Pressable
            key={tab}
            onPress={() => setActiveTab(tab)}
            style={[
              styles.dockBtn,
              activeTab === tab ? styles.dockBtnActive : null,
            ]}
          >
            <Text style={styles.dockText}>{tab.toUpperCase()}</Text>
          </Pressable>
        ))}
      </View>
    </SafeAreaView>
  );
}

export default function App() {
  return (
    <QueryClientProvider client={mobileQueryClient}>
      <CompanionShell />
    </QueryClientProvider>
  );
}

const styles = StyleSheet.create({
  root: {
    flex: 1,
    backgroundColor: NEO_SWISS_PALETTE.canvas,
  },
  header: {
    padding: 16,
    borderBottomWidth: 1,
    borderBottomColor: NEO_SWISS_PALETTE.hairline,
    backgroundColor: NEO_SWISS_PALETTE.surface,
    gap: 4,
  },
  content: {
    padding: 16,
    gap: 16,
  },
  card: {
    padding: 16,
    borderWidth: 1,
    borderColor: NEO_SWISS_PALETTE.hairline,
    backgroundColor: NEO_SWISS_PALETTE.surface,
    gap: 12,
  },
  title: {
    color: NEO_SWISS_PALETTE.inkPrimary,
    fontSize: TYPOGRAPHY_SCALES.scalePx.heading,
    fontWeight: "600",
  },
  sectionTitle: {
    color: NEO_SWISS_PALETTE.inkPrimary,
    fontSize: TYPOGRAPHY_SCALES.scalePx.subheading,
    fontWeight: "600",
  },
  mutedText: {
    color: NEO_SWISS_PALETTE.inkMuted,
    fontSize: TYPOGRAPHY_SCALES.scalePx.caption,
  },
  monoBadge: {
    color: NEO_SWISS_PALETTE.signalGreen,
    fontSize: TYPOGRAPHY_SCALES.scalePx.micro,
  },
  monoText: {
    color: NEO_SWISS_PALETTE.signalAmber,
    fontSize: TYPOGRAPHY_SCALES.scalePx.caption,
  },
  input: {
    borderWidth: 1,
    borderColor: NEO_SWISS_PALETTE.hairline,
    backgroundColor: NEO_SWISS_PALETTE.canvas,
    color: NEO_SWISS_PALETTE.inkPrimary,
    padding: 10,
    fontSize: TYPOGRAPHY_SCALES.scalePx.body,
  },
  primaryBtn: {
    borderWidth: 1,
    borderColor: NEO_SWISS_PALETTE.signalGreen,
    backgroundColor: NEO_SWISS_PALETTE.surfaceElevated,
    padding: 12,
    alignItems: "center",
  },
  secondaryBtn: {
    borderWidth: 1,
    borderColor: NEO_SWISS_PALETTE.hairline,
    backgroundColor: NEO_SWISS_PALETTE.canvas,
    padding: 12,
    alignItems: "center",
  },
  btnText: {
    color: NEO_SWISS_PALETTE.inkPrimary,
    fontSize: TYPOGRAPHY_SCALES.scalePx.body,
  },
  cameraBox: {
    height: 220,
    borderWidth: 1,
    borderColor: NEO_SWISS_PALETTE.signalGreen,
    overflow: "hidden",
  },
  camera: {
    flex: 1,
  },
  courseRow: {
    padding: 10,
    borderWidth: 1,
    borderColor: NEO_SWISS_PALETTE.hairline,
    gap: 4,
  },
  dock: {
    flexDirection: "row",
    borderTopWidth: 1,
    borderTopColor: NEO_SWISS_PALETTE.hairline,
    backgroundColor: NEO_SWISS_PALETTE.surface,
    padding: 8,
    gap: 8,
  },
  dockBtn: {
    flex: 1,
    paddingVertical: 10,
    alignItems: "center",
    borderWidth: 1,
    borderColor: NEO_SWISS_PALETTE.hairline,
  },
  dockBtnActive: {
    borderColor: NEO_SWISS_PALETTE.signalGreen,
    backgroundColor: NEO_SWISS_PALETTE.surfaceElevated,
  },
  dockText: {
    color: NEO_SWISS_PALETTE.inkPrimary,
    fontSize: TYPOGRAPHY_SCALES.scalePx.micro,
  },
});
