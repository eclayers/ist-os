import type { Device } from "react-native-ble-plx";

export const BLE_PROXIMITY_MIN_RSSI_DBM = -82;

export interface ClassroomBeaconReading {
  beaconId: string;
  rssi: number;
  name: string | null;
  meetsThreshold: boolean;
}

export function isBeaconWithinClassroomProximity(rssi: number | null): boolean {
  return rssi !== null && rssi >= BLE_PROXIMITY_MIN_RSSI_DBM;
}

export async function scanStrongestClassroomBeacon(
  durationMs = 2500
): Promise<ClassroomBeaconReading | null> {
  const { BleManager } = await import("react-native-ble-plx");
  const manager = new BleManager();
  let best: ClassroomBeaconReading | null = null;

  return new Promise((resolve) => {
    const timer = setTimeout(() => {
      manager.stopDeviceScan();
      void manager.destroy();
      resolve(best);
    }, durationMs);

    manager.startDeviceScan(
      null,
      { allowDuplicates: true },
      (error, device: Device | null) => {
        if (error) {
          clearTimeout(timer);
          manager.stopDeviceScan();
          void manager.destroy();
          resolve(best);
          return;
        }
        if (!device || device.rssi === null) return;
        if (!best || device.rssi > best.rssi) {
          best = {
            beaconId: device.id,
            rssi: device.rssi,
            name: device.localName ?? device.name ?? null,
            meetsThreshold: isBeaconWithinClassroomProximity(device.rssi),
          };
        }
      }
    );
  });
}
