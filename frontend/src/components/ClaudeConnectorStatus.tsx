"use client";

import React, { useCallback, useEffect, useState } from "react";
import { api } from "@/lib/api";

/** Minimal connector / OAuth / MCP status panel (SW-063) — no workspace redesign. */
export default function ClaudeConnectorStatus() {
  const [inventory, setInventory] = useState<any | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setError(null);
    try {
      setInventory(await api.getIntegrationInventory());
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load integration inventory");
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const items = inventory?.items || [];

  return (
    <div className="space-y-3" data-testid="claude-connector-status">
      <div className="flex items-start justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold text-slate-900 dark:text-white">Claude MCP connector</h2>
          <p className="text-xs text-slate-500 dark:text-slate-400 mt-1">
            Sanitized integration status and deep links for OAuth / MCP. Publish remains out of band.
          </p>
        </div>
        <button
          type="button"
          onClick={() => void load()}
          className="text-xs px-3 py-1.5 rounded-md border border-slate-200 dark:border-slate-700 text-slate-700 dark:text-slate-200"
        >
          Refresh
        </button>
      </div>

      {error && (
        <p className="text-xs text-rose-600 dark:text-rose-400" role="alert">
          {error}
        </p>
      )}

      <div className="text-xs text-slate-600 dark:text-slate-300 space-y-1 font-mono">
        <p>
          MCP: <span className="text-slate-900 dark:text-white">POST /mcp</span>
        </p>
        <p>
          OAuth metadata:{" "}
          <span className="text-slate-900 dark:text-white">/.well-known/oauth-authorization-server</span>
        </p>
        <p>
          Resource metadata:{" "}
          <span className="text-slate-900 dark:text-white">/.well-known/oauth-protected-resource</span>
        </p>
      </div>

      <div className="overflow-x-auto border border-slate-200 dark:border-slate-800 rounded-lg">
        <table className="min-w-full text-xs">
          <thead className="bg-slate-50 dark:bg-slate-900/80 text-left text-slate-500">
            <tr>
              <th className="px-3 py-2 font-medium">Integration</th>
              <th className="px-3 py-2 font-medium">Status</th>
              <th className="px-3 py-2 font-medium">Blocker</th>
            </tr>
          </thead>
          <tbody>
            {items.map((row: any) => (
              <tr key={row.name} className="border-t border-slate-100 dark:border-slate-800">
                <td className="px-3 py-2 font-medium text-slate-800 dark:text-slate-100">{row.name}</td>
                <td className="px-3 py-2 text-slate-600 dark:text-slate-300">{row.configuration_status}</td>
                <td className="px-3 py-2 text-slate-500 dark:text-slate-400 max-w-md truncate">
                  {row.blocker || "—"}
                </td>
              </tr>
            ))}
            {!items.length && !error && (
              <tr>
                <td colSpan={3} className="px-3 py-4 text-slate-500">
                  Loading inventory…
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
      {inventory?.note && <p className="text-[11px] text-slate-400">{inventory.note}</p>}
    </div>
  );
}
