"use client";

import "@excalidraw/excalidraw/index.css";
import { Excalidraw } from "@excalidraw/excalidraw";
import { useEffect, useRef } from "react";
import type * as Y from "yjs";

type ExcalidrawElem = Record<string, unknown> & { id: string };

interface ExcalidrawApiHandle {
  updateScene: (scene: { elements: ExcalidrawElem[] }) => void;
  getSceneElements: () => readonly ExcalidrawElem[];
}

export default function ExcalidrawCanvasClient({
  yElementsMap,
  theme,
}: {
  yElementsMap: Y.Map<ExcalidrawElem>;
  theme: "dark" | "light";
}) {
  const apiRef = useRef<ExcalidrawApiHandle | null>(null);
  const applyingRemoteRef = useRef(false);
  const readyRef = useRef(false);

  const readActiveElements = (): ExcalidrawElem[] =>
    Array.from(yElementsMap.values()).filter(
      (el) => el && el.isDeleted !== true
    );

  useEffect(() => {
    const syncToExcalidraw = () => {
      if (!apiRef.current) return;
      applyingRemoteRef.current = true;
      try {
        apiRef.current.updateScene({
          elements: readActiveElements(),
        });
      } finally {
        applyingRemoteRef.current = false;
      }
    };

    yElementsMap.observe(syncToExcalidraw);
    return () => {
      yElementsMap.unobserve(syncToExcalidraw);
    };
  }, [yElementsMap]);

  return (
    <div
      data-testid="excalidraw-canvas-container"
      className="h-72 w-full border border-crisp overflow-hidden"
    >
      <Excalidraw
        theme={theme === "dark" ? "dark" : "light"}
        initialData={{
          elements: readActiveElements() as never,
        }}
        excalidrawAPI={(api) => {
          apiRef.current = api as unknown as ExcalidrawApiHandle;
          const existing = readActiveElements();
          if (existing.length > 0) {
            applyingRemoteRef.current = true;
            try {
              apiRef.current.updateScene({ elements: existing });
            } finally {
              applyingRemoteRef.current = false;
            }
          }
          queueMicrotask(() => {
            readyRef.current = true;
          });
        }}
        onChange={(elements) => {
          if (applyingRemoteRef.current || !readyRef.current) return;
          const next = elements as unknown as ExcalidrawElem[];
          if (next.length === 0 && yElementsMap.size > 0) {
            return;
          }
          const changed = next.filter((el) => {
            const cur = yElementsMap.get(el.id);
            if (!cur) return true;
            return (
              cur.versionNonce !== el.versionNonce ||
              cur.x !== el.x ||
              cur.y !== el.y ||
              cur.width !== el.width ||
              cur.height !== el.height ||
              cur.isDeleted !== el.isDeleted
            );
          });
          if (changed.length === 0) return;
          yElementsMap.doc?.transact(() => {
            for (const el of changed) {
              yElementsMap.set(el.id, el);
            }
          }, "excalidraw-local");
        }}
      />
    </div>
  );
}
