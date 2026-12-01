"use client";

import React, { useCallback, useEffect, useState } from "react";
import { api, type DataSourceOut, type SyncRunOut } from "@/lib/api";
import WebsiteDiscoveryPanel from "./WebsiteDiscoveryPanel";

function fmt(d?: string | null) {
  return d ? new Date(d).toLocaleString() : "—";
}

export default function DataSourcesWorkspace({ showDiscovery = true }: { showDiscovery?: boolean }) {
  const [sources, setSources] = useState<DataSourceOut[]>([]);
  const [runs, setRuns] = useState<SyncRunOut[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [name, setName] = useState("");
  const [seed, setSeed] = useState("");
  const [type, setType] = useState("website");
  const [minutes, setMinutes] = useState<string>("");

  const load = useCallback(async () => {
    try {
      setError(null);
      const [s, r] = await Promise.all([api.listDataSources(), api.listSyncRuns(undefined, 15)]);
      setSources(s);
      setRuns(r);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to load data sources");
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const create = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      setError(null);
      await api.createDataSource({
        source_type: type,
        name,
        seed_url: seed || undefined,
        schedule_minutes: minutes ? Number(minutes) : undefined,
      });
      setName("");
      setSeed("");
      setMinutes("");
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Create failed");
    }
  };

  const sync = async (id: string, mode: string) => {
    try {
      setError(null);
      await api.triggerSync(id, { mode, run_now: true });
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Sync failed");
    }
  };

  return (
    <div className="space-y-6" data-testid="data-sources-workspace">
      {error && (
        <div role="alert" className="p-3 text-xs rounded-lg bg-rose-50 text-rose-700 border border-rose-200">
          {error}
        </div>
      )}

      {showDiscovery && (
        <section className="p-4 rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900/60 space-y-3">
          <h3 className="text-sm font-bold">Website / sitemap / collection discovery</h3>
          <WebsiteDiscoveryPanel onConfirmed={() => void load()} />
        </section>
      )}

      <section className="p-4 rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900/60 space-y-3">
        <h3 className="text-sm font-bold">Registered data sources</h3>
        <form onSubmit={create} className="flex flex-wrap gap-2 text-xs items-end">
          <select value={type} onChange={(e) => setType(e.target.value)} aria-label="Source type" className="px-2 py-1.5 rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950">
            <option value="website">Website</option>
            <option value="sitemap">Sitemap</option>
            <option value="collection">Collection</option>
          </select>
          <input value={name} onChange={(e) => setName(e.target.value)} placeholder="Name" required aria-label="Source name" className="px-2 py-1.5 rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950" />
          <input value={seed} onChange={(e) => setSeed(e.target.value)} placeholder="Seed URL" aria-label="Seed URL" className="px-2 py-1.5 rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950 w-64" />
          <input value={minutes} onChange={(e) => setMinutes(e.target.value)} placeholder="Schedule (min)" aria-label="Schedule minutes" className="px-2 py-1.5 w-28 rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950" />
          <button type="submit" className="px-3 py-1.5 rounded bg-emerald-600 text-white font-semibold">Add source</button>
        </form>
        {sources.length === 0 ? (
          <p className="text-xs text-slate-500">No data sources registered yet.</p>
        ) : (
          <table className="w-full text-xs">
            <thead>
              <tr className="text-left text-slate-500">
                <th className="py-1">Name</th><th>Type</th><th>Mode</th><th>Schedule</th><th>Last run</th><th>Status</th><th />
              </tr>
            </thead>
            <tbody>
              {sources.map((s) => (
                <tr key={s.id} className="border-t border-slate-100 dark:border-slate-800">
                  <td className="py-1.5">{s.name}</td>
                  <td>{s.source_type}</td>
                  <td>{s.sync_mode}</td>
                  <td>{s.schedule_minutes ? `${s.schedule_minutes}m` : "manual"}</td>
                  <td>{fmt(s.last_run_at)}</td>
                  <td>{s.last_status || "—"}</td>
                  <td className="space-x-1 text-right">
                    <button onClick={() => void sync(s.id, "incremental")} className="px-2 py-1 rounded border border-slate-300 dark:border-slate-700">Sync</button>
                    <button onClick={() => void sync(s.id, "full")} className="px-2 py-1 rounded border border-slate-300 dark:border-slate-700">Full</button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </section>

      <section className="p-4 rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900/60 space-y-2">
        <h3 className="text-sm font-bold">Recent sync runs</h3>
        {runs.length === 0 ? (
          <p className="text-xs text-slate-500">No sync runs yet.</p>
        ) : (
          <table className="w-full text-xs">
            <thead>
              <tr className="text-left text-slate-500">
                <th className="py-1">Started</th><th>Mode</th><th>Status</th><th>Seen</th><th>New</th><th>Updated</th><th>Skipped</th><th>Missing flagged</th><th>Deleted</th>
              </tr>
            </thead>
            <tbody>
              {runs.map((r) => (
                <tr key={r.id} className="border-t border-slate-100 dark:border-slate-800">
                  <td className="py-1.5">{fmt(r.created_at)}</td>
                  <td>{r.mode}</td>
                  <td title={r.error_message || ""}>{r.status}{r.error_code ? ` (${r.error_code})` : ""}</td>
                  <td>{r.items_seen}</td>
                  <td>{r.items_created}</td>
                  <td>{r.items_updated}</td>
                  <td>{r.items_skipped_fingerprint}</td>
                  <td>{r.missing_flagged}</td>
                  <td>{r.deletions_applied}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        <p className="text-[11px] text-slate-500">Sync never deletes products automatically; crawl failures never flag or remove catalog items.</p>
      </section>
    </div>
  );
}
