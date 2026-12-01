"use client";

import React, { useCallback, useEffect, useState } from "react";
import { api, type DataSourceOut, type SyncRunOut } from "@/lib/api";
import ShopifyConnectCard from "@/components/ShopifyConnectCard";

/** Integrations: Shopify connection/sync plus the connected sources and their recent sync runs. */
export default function IntegrationsWorkspace({ onSyncComplete }: { onSyncComplete?: () => void }) {
  const [sources, setSources] = useState<DataSourceOut[]>([]);
  const [runs, setRuns] = useState<SyncRunOut[]>([]);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      setError(null);
      const [s, r] = await Promise.all([api.listDataSources(), api.listSyncRuns(undefined, 10)]);
      setSources(s.filter((d) => d.source_type === "shopify"));
      setRuns(r);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to load integrations");
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  return (
    <div className="space-y-6" data-testid="integrations-workspace">
      <ShopifyConnectCard
        onSyncComplete={() => {
          void load();
          onSyncComplete?.();
        }}
      />
      {error && (
        <div role="alert" className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-800">
          {error}
        </div>
      )}
      <section className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900/60 p-4 space-y-2">
        <h3 className="text-sm font-bold text-slate-900 dark:text-white">Shopify connections</h3>
        {sources.length === 0 ? (
          <p className="text-xs text-slate-500">No Shopify data source yet. Connect a store above.</p>
        ) : (
          <ul className="text-xs space-y-1">
            {sources.map((d) => (
              <li key={d.id} className="flex justify-between border border-slate-100 dark:border-slate-800 rounded px-2 py-1">
                <span>{d.name}</span>
                <span className="text-slate-500">
                  {d.last_status ?? "never synced"}
                  {d.last_success_at ? ` · last success ${new Date(d.last_success_at).toLocaleString()}` : ""}
                </span>
              </li>
            ))}
          </ul>
        )}
      </section>
      <section className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900/60 p-4 space-y-2">
        <h3 className="text-sm font-bold text-slate-900 dark:text-white">Recent sync runs</h3>
        {runs.length === 0 ? (
          <p className="text-xs text-slate-500">No sync runs recorded yet.</p>
        ) : (
          <table className="w-full text-xs">
            <thead>
              <tr className="text-left text-slate-500">
                <th>Mode</th>
                <th>Status</th>
                <th>Seen</th>
                <th>Created</th>
                <th>Updated</th>
                <th>Failed</th>
              </tr>
            </thead>
            <tbody>
              {runs.map((r) => (
                <tr key={r.id} className="border-t border-slate-100 dark:border-slate-800">
                  <td>{r.mode}</td>
                  <td>{r.status}</td>
                  <td>{r.items_seen}</td>
                  <td>{r.items_created}</td>
                  <td>{r.items_updated}</td>
                  <td>{r.items_failed}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>
    </div>
  );
}
