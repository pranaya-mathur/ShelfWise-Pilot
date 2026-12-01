"use client";

import React, { useCallback, useEffect, useState } from "react";
import { api } from "@/lib/api";

/** Connector / OAuth / MCP status panel for Settings — product-facing, no secrets. */
export default function ClaudeConnectorStatus() {
  const [inventory, setInventory] = useState<any | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [copied, setCopied] = useState<string | null>(null);

  // MCP/OAuth live on the API origin (not the Next UI origin).
  const apiBase =
    typeof window !== "undefined"
      ? process.env.NEXT_PUBLIC_API_PUBLIC_URL || "http://127.0.0.1:8000"
      : "http://127.0.0.1:8000";

  const mcpUrl = `${apiBase.replace(/\/$/, "")}/mcp`;
  const oauthMeta = `${apiBase.replace(/\/$/, "")}/.well-known/oauth-authorization-server`;
  const resourceMeta = `${apiBase.replace(/\/$/, "")}/.well-known/oauth-protected-resource`;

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

  const copy = async (label: string, value: string) => {
    try {
      await navigator.clipboard.writeText(value);
      setCopied(label);
      setTimeout(() => setCopied(null), 1500);
    } catch {
      setError("Clipboard copy failed — select the value manually.");
    }
  };

  const items = inventory?.items || [];
  const mcpItem = items.find((r: any) => /mcp|claude/i.test(String(r.name || "")));

  return (
    <div className="space-y-4" data-testid="claude-connector-status">
      <div className="flex items-start justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold text-slate-900 dark:text-white">Claude MCP connector</h2>
          <p className="text-xs text-slate-500 dark:text-slate-400 mt-1 max-w-2xl">
            Connect Claude to this ShelfWise workspace with OAuth. Tools can read catalog intelligence and queue
            governed drafts — they cannot publish or bypass human review.
          </p>
        </div>
        <button
          type="button"
          onClick={() => void load()}
          className="text-xs px-3 py-1.5 rounded-md border border-slate-200 dark:border-slate-700 text-slate-700 dark:text-slate-200"
        >
          Refresh status
        </button>
      </div>

      <div className="rounded-lg border border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-900/50 p-3 space-y-2">
        <p className="text-[11px] uppercase tracking-wide text-slate-500 font-semibold">Connection</p>
        <p className="text-xs text-slate-700 dark:text-slate-200">
          Status:{" "}
          <span className="font-semibold">
            {mcpItem?.configuration_status ||
              (error ? "Unavailable" : inventory ? "Ready for private install" : "Checking…")}
          </span>
        </p>
        {mcpItem?.blocker && (
          <p className="text-xs text-amber-700 dark:text-amber-300" role="status">
            Blocker: {mcpItem.blocker}
          </p>
        )}
        <p className="text-[11px] text-slate-500">
          Public HTTPS MCP URL is required for Claude-hosted installation. Local development uses the API origin
          below — replace with the owner-approved domain before private Claude install.
        </p>
      </div>

      {error && (
        <p className="text-xs text-rose-600 dark:text-rose-400" role="alert">
          {error}
        </p>
      )}

      <div className="space-y-2">
        {[
          ["MCP endpoint", mcpUrl],
          ["OAuth metadata", oauthMeta],
          ["Protected resource", resourceMeta],
        ].map(([label, value]) => (
          <div
            key={label}
            className="flex flex-col sm:flex-row sm:items-center gap-2 rounded-md border border-slate-200 dark:border-slate-800 px-3 py-2"
          >
            <div className="min-w-[9rem] text-[11px] font-medium text-slate-500">{label}</div>
            <code className="flex-1 text-[11px] break-all text-slate-800 dark:text-slate-100">{value}</code>
            <button
              type="button"
              onClick={() => void copy(label, value)}
              className="text-[11px] px-2 py-1 rounded border border-slate-200 dark:border-slate-700 shrink-0"
              aria-label={`Copy ${label}`}
            >
              {copied === label ? "Copied" : "Copy"}
            </button>
          </div>
        ))}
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
