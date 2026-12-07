import Link from "next/link";

export default function OfflineFallbackPage() {
  return (
    <main className="min-h-dvh w-full bg-canvas text-ink flex items-center justify-center p-6">
      <section className="max-w-lg w-full border border-crisp bg-elevated p-8 space-y-4">
        <div className="flex items-center gap-3">
          <span
            aria-hidden="true"
            className="inline-block h-2.5 w-2.5 rounded-full bg-warn"
          />
          <p className="font-mono text-xs uppercase tracking-widest text-muted">
            OFFLINE_EDGE_MODE // SERWIST
          </p>
        </div>
        <h1 className="text-2xl font-semibold tracking-tight">
          Campus Network Unavailable
        </h1>
        <p className="text-sm text-muted leading-relaxed">
          You are currently offline. Cached timetable entries, Safe-Bunk
          standings, and queued attendance or broadcast actions are preserved
          locally in IndexedDB and will sync automatically when connectivity
          returns.
        </p>
        <div className="pt-2 flex flex-wrap gap-3">
          <Link
            href="/horizon"
            className="px-4 py-2 border border-crisp bg-subtle text-sm font-medium hover:border-signal transition-colors"
          >
            Return to My Horizon
          </Link>
        </div>
      </section>
    </main>
  );
}
