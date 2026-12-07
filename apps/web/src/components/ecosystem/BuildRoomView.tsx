"use client";

import type { HocuspocusProvider } from "@hocuspocus/provider";
import { Code2, Layers, PlusSquare } from "lucide-react";
import dynamic from "next/dynamic";
import { useEffect, useState } from "react";
import type * as Y from "yjs";
import { useSpatialStore } from "../../stores/spatialStore";
import { NeoCard } from "../primitives/NeoCard";

const MonacoYjsClient = dynamic(() => import("./MonacoYjsClient"), {
  ssr: false,
  loading: () => (
    <div className="h-64 border border-crisp bg-canvas flex items-center justify-center font-mono text-xs text-muted">
      Loading Monaco Yjs CRDT Editor...
    </div>
  ),
});

const ExcalidrawCanvasClient = dynamic(
  () => import("./ExcalidrawCanvasClient"),
  {
    ssr: false,
    loading: () => (
      <div className="h-72 border border-crisp bg-canvas flex items-center justify-center font-mono text-xs text-muted">
        Loading Excalidraw 0.18 Architecture Whiteboard...
      </div>
    ),
  }
);

type ExcalidrawElem = Record<string, unknown> & { id: string };

export function BuildRoomView({
  ydoc,
  provider,
  crdtStatus,
}: {
  ydoc: Y.Doc;
  provider: HocuspocusProvider | null;
  crdtStatus: string;
}) {
  const theme = useSpatialStore((s) => s.theme);
  const yText = ydoc.getText("monaco");
  const yElementsMap = ydoc.getMap<ExcalidrawElem>("excalidraw-elements-map");

  const [syncedCode, setSyncedCode] = useState("");
  const [appendLine, setAppendLine] = useState("");
  const [elementIds, setElementIds] = useState<string[]>([]);

  useEffect(() => {
    const syncText = () => setSyncedCode(yText.toString());
    const syncElems = () =>
      setElementIds(
        Array.from(yElementsMap.values())
          .filter((el) => el && el.isDeleted !== true)
          .map((el) => String(el.id))
      );

    syncText();
    syncElems();
    yText.observe(syncText);
    yElementsMap.observe(syncElems);
    return () => {
      yText.unobserve(syncText);
      yElementsMap.unobserve(syncElems);
    };
  }, [yText, yElementsMap]);

  const handleAppendLine = (e: React.FormEvent) => {
    e.preventDefault();
    if (!appendLine.trim()) return;
    ydoc.transact(() => {
      const prefix = yText.length > 0 ? "\n" : "";
      yText.insert(yText.length, `${prefix}${appendLine.trim()}`);
    });
    setAppendLine("");
  };

  const handleAddExcalidrawNode = () => {
    const id = `ist-node-${Date.now()}-${Math.random().toString(36).slice(2, 6)}`;
    const idx = yElementsMap.size;
    const rect: ExcalidrawElem = {
      id,
      type: "rectangle",
      x: 40 + (idx % 4) * 140,
      y: 40 + Math.floor(idx / 4) * 90,
      width: 120,
      height: 60,
      angle: 0,
      strokeColor: "#10b981",
      backgroundColor: "transparent",
      fillStyle: "solid",
      strokeWidth: 2,
      strokeStyle: "solid",
      roughness: 0,
      opacity: 100,
      groupIds: [],
      frameId: null,
      roundness: null,
      seed: idx + 1,
      version: 1,
      versionNonce: idx + 1,
      isDeleted: false,
      boundElements: null,
      updated: Date.now(),
      link: null,
      locked: false,
    };
    ydoc.transact(() => {
      yElementsMap.set(id, rect);
    });
  };

  return (
    <div className="grid grid-cols-1 xl:grid-cols-2 gap-4" data-testid="room-view-BUILD">
      <NeoCard className="space-y-3">
        <div className="flex items-center justify-between gap-2">
          <h3 className="text-sm font-semibold flex items-center gap-2">
            <Code2 className="h-4 w-4 text-signal" aria-hidden="true" />
            Monaco Yjs CRDT Editor
          </h3>
          <span
            data-testid="build-crdt-status"
            className="font-mono text-[11px] text-signal"
          >
            HOCUSPOCUS: {crdtStatus}
          </span>
        </div>

        <MonacoYjsClient
          yText={yText}
          awareness={provider?.awareness ?? null}
          theme={theme}
        />

        <form onSubmit={handleAppendLine} className="flex gap-2">
          <input
            type="text"
            value={appendLine}
            onChange={(e) => setAppendLine(e.target.value)}
            data-testid="build-monaco-sync-input"
            aria-label="Append CRDT Code Line"
            placeholder="Append TypeScript/Rust line via Yjs CRDT..."
            className="flex-1 border border-crisp bg-canvas px-3 py-1.5 text-xs font-mono text-ink"
          />
          <button
            type="submit"
            data-testid="build-monaco-append-btn"
            className="border border-signal bg-signal/15 px-3 py-1.5 text-xs font-mono text-signal hover:bg-signal/25"
          >
            SYNC LINE
          </button>
        </form>

        <pre
          data-testid="build-monaco-synced-text"
          className="border border-crisp bg-canvas p-2.5 text-xs font-mono text-muted max-h-28 overflow-auto whitespace-pre-wrap"
        >
          {syncedCode || "// Empty CRDT buffer"}
        </pre>
      </NeoCard>

      <NeoCard className="space-y-3">
        <div className="flex items-center justify-between gap-2">
          <h3 className="text-sm font-semibold flex items-center gap-2">
            <Layers className="h-4 w-4 text-signal" aria-hidden="true" />
            Excalidraw 0.18 Architecture Whiteboard
          </h3>
          <div className="flex items-center gap-2">
            <span
              data-testid="build-excalidraw-count"
              className="font-mono text-xs text-signal"
            >
              ELEMENTS: {elementIds.length}
            </span>
            <button
              type="button"
              onClick={handleAddExcalidrawNode}
              data-testid="build-excalidraw-add-node-btn"
              className="flex items-center gap-1 border border-crisp bg-subtle px-2.5 py-1 text-xs font-mono hover:border-signal"
            >
              <PlusSquare className="h-3.5 w-3.5" aria-hidden="true" />
              ADD NODE
            </button>
          </div>
        </div>

        <ExcalidrawCanvasClient yElementsMap={yElementsMap} theme={theme} />

        <div
          data-testid="build-excalidraw-nodes"
          className="font-mono text-[11px] text-muted truncate"
        >
          NODES: {elementIds.join(", ") || "none"}
        </div>
      </NeoCard>
    </div>
  );
}
