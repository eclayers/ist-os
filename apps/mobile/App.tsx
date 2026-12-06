import type { HealthResponse } from "@ist-os/contracts";
import { NEO_SWISS_PALETTE } from "@ist-os/ui-tokens";
import { StyleSheet, Text, View } from "react-native";

const PHASE_ZERO_TARGET: HealthResponse["service"] = "ist-api";

export default function App() {
  return (
    <View style={styles.container}>
      <Text style={styles.title}>IST OS // Companion ({PHASE_ZERO_TARGET})</Text>
    </View>
  );
}

const styles = StyleSheet.create({
  container: {
    flex: 1,
    alignItems: "center",
    justifyContent: "center",
    backgroundColor: NEO_SWISS_PALETTE.canvas,
  },
  title: {
    color: NEO_SWISS_PALETTE.inkPrimary,
  },
});
