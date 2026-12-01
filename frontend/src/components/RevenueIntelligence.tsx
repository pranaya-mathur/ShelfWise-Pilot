"use client";

import React, { useCallback, useEffect, useState } from "react";
import { api } from "@/lib/api";

export default function RevenueIntelligence() {
  const [overview, setOverview] = useState<any | null>(null);
  const [caps, setCaps] = useState<any | null>(null);
  const [windows, setWindows] = useState<any | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [o, c, w] = await Promise.all([
        api.getRevenueOverview(30),
        api.getConnectorCapabilities(),
        api.getCommercialImpactWindows(),
      ]);
      setOverview(o);
      setCaps(c);
      setWindows(w);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load revenue intelligence");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  return (
    <div className="space-y-5" data-testid="revenue-intelligence">
      <div>
        <h2 className="text-lg font-semibold">Revenue Intelligence</h2>
        <p className="text-xs text-slate-500">
          CSV-first commercial metrics. Live Shopify/GA4/GSC connectors remain NOT VALIDATED without credentials.
        </p>
      </div>
      {error && (
        <div role="alert" className="p-3 text-xs rounded-lg bg-rose-50 text-rose-700 border border-rose-200">
          {error}
        </div>
      )}
      {loading ? (
        <p className="text-sm text-slate-500">Loading…</p>
      ) : (
        <>
          {overview?.empty ? (
            <p className="text-sm text-slate-500" data-testid="revenue-empty">
              No commercial metrics ingested yet. Upload a CSV sales export to populate revenue intelligence.
            </p>
          ) : (
            <section>
              <h3 className="text-sm font-semibold mb-2">Per-source totals (no double-count)</h3>
              <ul className="text-xs space-y-2">
                {(overview?.sources || []).map((s: any) => (
                  <li key={s.source_id} className="p-2 rounded border border-slate-200 dark:border-slate-800">
                    <div className="font-medium">Source {s.source_id.slice(0, 8)}…</div>
                    <div>Revenue: {s.totals?.revenue ?? "—"} · Orders: {s.totals?.orders ?? "—"}</div>
                  </li>
                ))}
              </ul>
              <p className="text-[11px] text-slate-500 mt-2">{overview?.note}</p>
            </section>
          )}
          {caps && (
            <section>
              <h3 className="text-sm font-semibold mb-2">Connector capabilities</h3>
              <ul className="text-xs space-y-1">
                {Object.entries(caps).map(([k, v]: any) => (
                  <li key={k} className="flex justify-between border-b border-slate-100 dark:border-slate-800 py-1">
                    <span>{k}</span>
                    <span>
                      {v.available ? "available" : "needs setup"}
                      {!v.live_validated ? " · NOT VALIDATED" : ""}
                    </span>
                  </li>
                ))}
              </ul>
            </section>
          )}
          {windows && (
            <section className="text-xs text-amber-800 dark:text-amber-200 bg-amber-50 dark:bg-amber-500/10 border border-amber-200 rounded-lg p-3">
              {windows.disclaimer}
              {windows.empty ? " No publish windows with revenue yet." : ` ${windows.count} window(s) computed.`}
            </section>
          )}
        </>
      )}
    </div>
  );
}
