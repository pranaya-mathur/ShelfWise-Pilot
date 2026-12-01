"use client";

import React, { useEffect, useState } from "react";
import { api, type OverviewMetrics as Metrics } from "@/lib/api";

const Tile = ({ label, value, hint }: { label: string; value: React.ReactNode; hint?: string }) => (
  <div className="p-3 rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900/60">
    <div className="text-[11px] uppercase text-slate-500">{label}</div>
    <div className="text-lg font-bold">{value}</div>
    {hint && <div className="text-[11px] text-slate-500">{hint}</div>}
  </div>
);

export default function OverviewMetrics() {
  const [m, setM] = useState<Metrics | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api
      .getOverviewMetrics()
      .then(setM)
      .catch((e) => setError(e instanceof Error ? e.message : "Failed to load metrics"));
  }, []);

  if (error) {
    return (
      <div role="alert" className="p-3 text-xs rounded-lg bg-rose-50 text-rose-700 border border-rose-200">
        {error}
      </div>
    );
  }
  if (!m) return <p className="text-xs text-slate-500">Loading live metrics…</p>;
  return (
    <div className="space-y-3">
      <section data-testid="overview-metrics" className="grid grid-cols-2 md:grid-cols-4 gap-3">
        <Tile label="Products" value={m.catalog.products} hint={`${m.catalog.audited_products} audited`} />
        <Tile label="Avg quality score" value={m.catalog.avg_quality_score ?? "—"} hint={m.last_audit ? `Last audit ${m.last_audit.rule_set_version}` : "No audit yet"} />
        <Tile label="Pending review" value={m.ai_review.pending_review} hint={`${m.ai_review.blocked} blocked by safeguards`} />
        <Tile label="Published" value={m.publishing.published} hint={`${m.publishing.pending_publish} waiting to publish`} />
        <Tile label="Needs attention" value={m.publishing.needs_attention} hint="uncertain / stale publishes" />
        <Tile label="Open monitoring events" value={m.monitoring.unresolved_total} />
        <Tile label="Evidence conflicts" value={m.knowledge.open_evidence_conflicts} />
        <Tile label="Last sync" value={m.sync ? m.sync.status : "—"} hint={m.sync ? new Date(m.sync.created_at).toLocaleString() : "No sync yet"} />
      </section>
      {m.catalog.products === 0 && (
        <div
          className="p-3 rounded-lg border border-emerald-200 dark:border-emerald-800/50 bg-emerald-50/70 dark:bg-emerald-950/30 text-xs text-emerald-900 dark:text-emerald-100"
          data-testid="overview-first-action"
        >
          <p className="font-semibold">First recommended action</p>
          <p className="mt-1 text-emerald-800/90 dark:text-emerald-200/90">
            Connect a data source or import a catalog (CSV / URL / Shopify), then run Catalog Audit. Intelligence
            workspaces stay empty until real sources are connected — ShelfWise will not invent metrics.
          </p>
        </div>
      )}
      <p className="text-[11px] text-slate-500" data-testid="overview-intel-links">
        Advanced intelligence: Competitor · Visual · Revenue · Opportunity workspaces are available in the sidebar.
        Metrics there stay empty until sources are connected — no fabricated numbers.
      </p>
    </div>
  );
}
