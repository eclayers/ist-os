import type { ReactNode } from "react";
import { SpatialShell } from "../../components/chrome/SpatialShell";

export default function RoomsLayout({ children }: { children: ReactNode }) {
  return (
    <SpatialShell>
      <div className="pb-28">{children}</div>
    </SpatialShell>
  );
}
