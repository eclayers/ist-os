import type { ReactNode } from "react";
import { SpatialShell } from "../../components/chrome/SpatialShell";

export default function RoomsLayout({ children }: { children: ReactNode }) {
  return <SpatialShell>{children}</SpatialShell>;
}
