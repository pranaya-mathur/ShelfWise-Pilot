"use client";

import React, { useCallback, useEffect, useState } from "react";
import { api } from "@/lib/api";

export default function OpportunityIntelligence() {
  const [items, setItems] = useState<any[]>([]);
  const [config, setConfig] = useState<any | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    setError(null);
    try {
      const [list, cfg] = await Promise.all([api.listOpportunities(), api.getOpportunityConfig()]);
      setItems(list);
      setConfig(cfg);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load opportunities");
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const recompute = async () => {
    setBusy(true);
    try {
      await api.recomputeOpportunities();
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Recompute failed");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-5" data-testid="opportunity-intelligence">
      <div className="flex items-center justify-between gap-3">
        <div>
          <h2 className="text-lg font-semibold">Opportunity Intelligence</h2>
          <p className="text-xs text-slate-500">
            Control tower over catalog, commercial, competitor, visual, evidence, and monitoring signals.
          </p>
        </div>
        <button
          type="button"
          disabled={busy}
          onClick={() => void recompute()}
          className="text-xs px-3 py-1.5 rounded-lg bg-emerald-600 text-white disabled:opacity-50"
          data-testid="opportunity-recompute"
        >
          {busy ? "Recomputing…" : "Recompute"}
        </button>
      </div>
      {error && (
        <div role="alert" className="p-3 text-xs rounded-lg bg-rose-50 text-rose-700 border border-rose-200">
          {error}
        </div>
      )}
      {config && (
        <p className="text-[11px] text-slate-500">
          Weights: catalog {config.weights?.catalog_quality}/commercial {config.weights?.commercial_impact}
          /competitor {config.weights?.competitor_gap}/visual {config.weights?.visual_issues}/evidence{" "}
          {config.weights?.evidence_conflicts}/monitoring {config.weights?.monitoring_alerts}
        </p>
      )}
      {items.length === 0 ? (
        <p className="text-sm text-slate-500" data-testid="opportunity-empty">
          No open opportunities. Recompute after audits, commercial ingest, or competitor matching.
        </p>
      ) : (
        <table className="w-full text-xs" data-testid="opportunity-table">
          <thead>
            <tr className="text-left text-slate-500">
              <th>Priority</th>
              <th>Score</th>
              <th>Confidence</th>
              <th>Explanation</th>
            </tr>
          </thead>
          <tbody>
            {items.map((o) => (
              <tr key={o.id} className="border-t border-slate-100 dark:border-slate-800 align-top">
                <td>
                  {o.priority}
                  {o.policy_bypass ? " · policy" : ""}
                </td>
                <td>{o.score}</td>
                <td>{o.confidence}</td>
                <td className="max-w-md">{o.explanation}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  );
}
