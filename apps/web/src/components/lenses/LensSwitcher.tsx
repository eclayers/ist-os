"use client";

import type { OperationalLens } from "@ist-os/ui-tokens";
import { useUpdatePreferencesMutation } from "../../lib/queries";
import { useSpatialStore } from "../../stores/spatialStore";

const LENSES: readonly { id: OperationalLens; label: string }[] = [
  { id: "DEFAULT", label: "Default" },
  { id: "EXAM_FOCUS", label: "Exam Focus" },
  { id: "BUILDER", label: "Builder" },
];

export function LensSwitcher() {
  const activeLens = useSpatialStore((s) => s.activeLens);
  const setActiveLens = useSpatialStore((s) => s.setActiveLens);
  const mutation = useUpdatePreferencesMutation();

  const handleSelect = (lens: OperationalLens) => {
    const previous = activeLens;
    setActiveLens(lens);
    mutation.mutate(
      { active_lens: lens },
      {
        onError: () => {
          setActiveLens(previous);
        },
      }
    );
  };

  return (
    <div
      role="group"
      aria-label="Operational Lens"
      className="inline-flex items-center border border-crisp bg-elevated p-0.5"
    >
      {LENSES.map((lens) => {
        const active = activeLens === lens.id;
        return (
          <button
            key={lens.id}
            type="button"
            aria-pressed={active}
            data-testid={`lens-btn-${lens.id}`}
            onClick={() => handleSelect(lens.id)}
            className={`px-3 py-1 text-xs font-mono uppercase tracking-wider transition-colors ${
              active
                ? "bg-subtle text-signal border border-signal/50"
                : "text-muted hover:text-ink border border-transparent"
            }`}
          >
            {lens.label}
          </button>
        );
      })}
    </div>
  );
}
