"use client";

import { Gamepad2, Trophy } from "lucide-react";
import { useEffect, useState } from "react";
import type * as Y from "yjs";
import { NeoCard } from "../primitives/NeoCard";

export function GamingRoomView({ ydoc }: { ydoc: Y.Doc }) {
  const yBoard = ydoc.getArray<string>("gaming-ttt");
  const [cells, setCells] = useState<string[]>(Array(9).fill(""));

  useEffect(() => {
    const sync = () => {
      const arr = yBoard.toArray();
      setCells(
        Array.from({ length: 9 }, (_, i) => (arr[i] ? String(arr[i]) : ""))
      );
    };
    sync();
    yBoard.observe(sync);
    return () => yBoard.unobserve(sync);
  }, [yBoard]);

  const playCell = (idx: number) => {
    if (cells[idx]) return;
    const xCount = cells.filter((c) => c === "X").length;
    const oCount = cells.filter((c) => c === "O").length;
    const mark = xCount <= oCount ? "X" : "O";
    ydoc.transact(() => {
      const next = Array.from({ length: 9 }, (_, i) =>
        i === idx ? mark : cells[i] ?? ""
      );
      yBoard.delete(0, yBoard.length);
      yBoard.insert(0, next);
    });
  };

  const resetBoard = () => {
    ydoc.transact(() => {
      yBoard.delete(0, yBoard.length);
    });
  };

  return (
    <div className="grid grid-cols-1 lg:grid-cols-2 gap-4" data-testid="room-view-GAMING">
      <NeoCard accent="signal" className="space-y-4">
        <div className="flex items-center justify-between">
          <h3 className="text-sm font-semibold flex items-center gap-2">
            <Gamepad2 className="h-4 w-4 text-signal" aria-hidden="true" />
            60fps Watch Party &amp; Multiplayer Mini-Arena
          </h3>
          <span className="font-mono text-[11px] text-signal">
            VP9/AV1 + DATA_CHANNEL
          </span>
        </div>
        <div className="grid grid-cols-3 gap-2 max-w-[240px]">
          {cells.map((val, idx) => (
            <button
              key={idx}
              type="button"
              onClick={() => playCell(idx)}
              aria-label={`Board cell ${idx + 1}`}
              className="h-16 border border-crisp bg-canvas font-mono text-lg font-semibold hover:border-signal"
            >
              {val || "·"}
            </button>
          ))}
        </div>
        <button
          type="button"
          onClick={resetBoard}
          className="border border-crisp bg-subtle px-3 py-1.5 text-xs font-mono hover:border-signal"
        >
          RESET MATCH
        </button>
      </NeoCard>

      <NeoCard className="space-y-3">
        <h3 className="text-sm font-semibold flex items-center gap-2">
          <Trophy className="h-4 w-4 text-warn" aria-hidden="true" />
          Cross-Campus Tournament Bracket
        </h3>
        <div className="space-y-2 text-xs font-mono">
          <div className="border border-crisp bg-canvas p-2.5 flex justify-between">
            <span>QF-1 // PNE-DYPU vs BLR-HQ (CodeGolf)</span>
            <span className="text-signal">LIVE</span>
          </div>
          <div className="border border-crisp bg-canvas p-2.5 flex justify-between">
            <span>QF-2 // HYD-01 vs PNE-DYPU (Chess Blitz)</span>
            <span className="text-muted">QUEUED</span>
          </div>
        </div>
      </NeoCard>
    </div>
  );
}
