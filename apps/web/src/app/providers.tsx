"use client";

import { SerwistProvider } from "@serwist/turbopack/react";
import { createAsyncStoragePersister } from "@tanstack/query-async-storage-persister";
import { QueryClient } from "@tanstack/react-query";
import { PersistQueryClientProvider } from "@tanstack/react-query-persist-client";
import { del, get, set } from "idb-keyval";
import { MotionConfig } from "motion/react";
import { useEffect, useState, type ReactNode } from "react";
import { initApiClients } from "../lib/apiClient";
import { flushOfflineQueue } from "../lib/offlineQueue";
import { useSpatialStore } from "../stores/spatialStore";

const idbStorage = {
  getItem: async (key: string): Promise<string | null> => {
    const val = await get<string>(key);
    return val ?? null;
  },
  setItem: async (key: string, value: string): Promise<void> => {
    await set(key, value);
  },
  removeItem: async (key: string): Promise<void> => {
    await del(key);
  },
};

const PERSISTABLE_QUERY_ROOTS = new Set(["academics", "attendance", "ops", "arena"]);

export function Providers({ children }: { children: ReactNode }) {
  initApiClients();

  const theme = useSpatialStore((s) => s.theme);

  const [queryClient] = useState(
    () =>
      new QueryClient({
        defaultOptions: {
          queries: {
            gcTime: 24 * 60 * 60 * 1000,
            staleTime: 30_000,
            retry: (failureCount, error) => {
              const status =
                typeof error === "object" &&
                error !== null &&
                "status" in error
                  ? Number((error as { status: unknown }).status)
                  : 0;
              if (status >= 400 && status < 500) {
                return false;
              }
              return failureCount < 1;
            },
            networkMode: "offlineFirst",
          },
          mutations: {
            networkMode: "online",
          },
        },
      })
  );

  const [persister] = useState(() =>
    createAsyncStoragePersister({
      storage: idbStorage,
      key: "IST_OS_TQ_CACHE_V1",
    })
  );

  useEffect(() => {
    document.documentElement.setAttribute("data-theme", theme);
  }, [theme]);

  useEffect(() => {
    const handleOnline = () => {
      void flushOfflineQueue().then(({ flushed }) => {
        if (flushed > 0) {
          void queryClient.invalidateQueries({ queryKey: ["ops"] });
        }
      });
    };
    window.addEventListener("online", handleOnline);
    if (navigator.onLine) {
      handleOnline();
    }
    return () => {
      window.removeEventListener("online", handleOnline);
    };
  }, [queryClient]);

  return (
    <SerwistProvider swUrl="/serwist/sw.js" reloadOnOnline={false}>
      <MotionConfig reducedMotion="user">
        <PersistQueryClientProvider
          client={queryClient}
          persistOptions={{
            persister,
            maxAge: 24 * 60 * 60 * 1000,
            dehydrateOptions: {
              shouldDehydrateQuery: (query) => {
                if (query.state.status !== "success") return false;
                const root = String(query.queryKey[0] ?? "");
                // Never persist identity/auth tokens or profile secrets
                return PERSISTABLE_QUERY_ROOTS.has(root);
              },
            },
          }}
        >
          {children}
        </PersistQueryClientProvider>
      </MotionConfig>
    </SerwistProvider>
  );
}
