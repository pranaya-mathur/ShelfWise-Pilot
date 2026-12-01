"use client";

import React, { useCallback, useEffect, useState } from "react";
import { api, type SeoOverview, type SeoProductAudit } from "@/lib/api";

export default function SeoIntelligence() {
  const [overview, setOverview] = useState<SeoOverview | null>(null);
  const [detail, setDetail] = useState<SeoProductAudit | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(false);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      setOverview(await api.getSeoOverview());
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to load SEO overview");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const open = async (id: string) => {
    try {
      setError(null);
      setDetail(await api.getSeoProduct(id));
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to load product SEO audit");
    }
  };

  return (
    <div className="space-y-5" data-testid="seo-intelligence">
      {error && (
        <div role="alert" className="p-3 text-xs rounded-lg bg-rose-50 text-rose-700 border border-rose-200">
          {error}
        </div>
      )}
      {loading && <p className="text-xs text-slate-500">Loading…</p>}
      {overview && (
        <>
          <div className="p-3 rounded-lg bg-amber-50 border border-amber-200 text-xs text-amber-800 dark:bg-amber-500/10 dark:text-amber-200">
            {overview.data_limits}
          </div>
          <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
            <div className="p-3 rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900/60">
              <div className="text-[11px] uppercase text-slate-500">Products analyzed</div>
              <div className="text-lg font-bold">{overview.products_analyzed}</div>
            </div>
            <div className="p-3 rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900/60">
              <div className="text-[11px] uppercase text-slate-500">Average on-page SEO score</div>
              <div className="text-lg font-bold">{overview.average_score ?? "—"}</div>
            </div>
            <div className="p-3 rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900/60">
              <div className="text-[11px] uppercase text-slate-500">Search volume</div>
              <div className="text-lg font-bold">Not available</div>
            </div>
          </div>

          {overview.products_analyzed === 0 && (
            <p className="text-sm text-slate-500">No products yet. Import a catalog to see SEO findings.</p>
          )}

          {overview.top_issues.length > 0 && (
            <section className="p-4 rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900/60">
              <h3 className="text-sm font-bold mb-2">Most common findings</h3>
              <ul className="text-xs space-y-1">
                {overview.top_issues.map((i) => (
                  <li key={i.rule_id} className="flex justify-between">
                    <span className="font-mono">{i.rule_id}</span>
                    <span>{i.products_affected} products</span>
                  </li>
                ))}
              </ul>
            </section>
          )}

          {Object.keys(overview.missing_inputs).length > 0 && (
            <section className="p-4 rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900/60 text-xs">
              <h3 className="text-sm font-bold mb-1">Not evaluated (data not captured)</h3>
              {Object.entries(overview.missing_inputs).map(([k, n]) => (
                <span key={k} className="inline-block mr-2 px-2 py-0.5 rounded bg-slate-100 dark:bg-slate-800">{k}: {n}</span>
              ))}
            </section>
          )}

          {overview.lowest_scoring.length > 0 && (
            <section className="p-4 rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900/60">
              <h3 className="text-sm font-bold mb-2">Lowest scoring products</h3>
              <ul className="text-xs divide-y divide-slate-100 dark:divide-slate-800">
                {overview.lowest_scoring.map((p) => (
                  <li key={p.product_id} className="py-1.5 flex justify-between items-center">
                    <span>{p.sku}</span>
                    <span>score {p.score} · {p.issues} findings</span>
                    <button onClick={() => void open(p.product_id)} className="px-2 py-1 rounded border border-slate-300 dark:border-slate-700">
                      View
                    </button>
                  </li>
                ))}
              </ul>
            </section>
          )}
        </>
      )}

      {detail && (
        <section className="p-4 rounded-xl border border-emerald-200 dark:border-emerald-900 bg-white dark:bg-slate-900/60 space-y-2" aria-label="Product SEO detail">
          <h3 className="text-sm font-bold">{detail.sku} — {detail.title}</h3>
          <p className="text-xs text-slate-500">
            Score {detail.score ?? "—"} · {detail.checks_passed}/{detail.checks_evaluated} checks passed ·{" "}
            {detail.checks_not_evaluated} not evaluated
          </p>
          <ul className="text-xs space-y-2">
            {detail.recommendations.map((r) => (
              <li key={r.rule_id} className="p-2 rounded border border-slate-200 dark:border-slate-800">
                <div className="font-semibold">{r.finding}</div>
                <div className="text-slate-500">{r.evidence}</div>
                <div>{r.action}</div>
                {r.suggested_value && (
                  <div className="mt-1 font-mono text-emerald-700 dark:text-emerald-300">Suggested: {r.suggested_value}</div>
                )}
              </li>
            ))}
          </ul>
        </section>
      )}
    </div>
  );
}
