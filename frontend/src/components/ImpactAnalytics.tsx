"use client";

import React, { useCallback, useEffect, useState } from "react";
import { api, type ImpactAnalytics as Impact } from "@/lib/api";

const Stat = ({ label, value }: { label: string; value: React.ReactNode }) => (
  <div className="p-3 rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900/60">
    <div className="text-[11px] uppercase text-slate-500">{label}</div>
    <div className="text-lg font-bold">{value}</div>
  </div>
);

export default function ImpactAnalytics() {
  const [days, setDays] = useState(30);
  const [data, setData] = useState<Impact | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      setData(await api.getImpactAnalytics(days));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load analytics");
    }
  }, [days]);

  useEffect(() => {
    void load();
  }, [load]);

  const fmt = (n: number | null | undefined) => (n == null ? "—" : n);
  return (
    <div className="space-y-5" data-testid="impact-analytics">
      {error && (
        <div role="alert" className="p-3 text-xs rounded-lg bg-rose-50 text-rose-700 border border-rose-200">
          {error}
        </div>
      )}
      <div className="flex items-center gap-2 text-xs">
        <label htmlFor="impact-days" className="font-semibold">
          Window
        </label>
        <select id="impact-days" className="px-2 py-1 rounded border border-slate-300 bg-transparent" value={days} onChange={(e) => setDays(Number(e.target.value))}>
          {[7, 30, 90, 365].map((d) => (
            <option key={d} value={d}>
              Last {d} days
            </option>
          ))}
        </select>
      </div>
      {data && (
        <>
          <div className="p-3 rounded-lg bg-amber-50 border border-amber-200 text-xs text-amber-800 dark:bg-amber-500/10 dark:text-amber-200">{data.data_limits}</div>
          <div className="grid grid-cols-2 md:grid-cols-4 gap-3">
            <Stat label="Verified publishes" value={data.totals.publishes_verified} />
            <Stat label="Products changed" value={data.totals.products_changed} />
            <Stat label="Rollbacks" value={data.totals.rollbacks} />
            <Stat label="Avg score change" value={fmt(data.quality.avg_score_delta)} />
            <Stat label="Improved / regressed" value={`${data.quality.improved} / ${data.quality.regressed}`} />
            <Stat label="Net issues resolved" value={data.quality.net_issues_resolved} />
            <Stat label="Revenue / traffic" value="Not measured" />
            <Stat label="Suggestions reviewed" value={data.review.suggestions_total} />
          </div>
          {data.totals.publishes_verified === 0 ? (
            <p className="text-sm text-slate-500">No verified publishes in this window yet, so there is no measured impact to show.</p>
          ) : (
            <>
              <section>
                <h3 className="text-sm font-semibold mb-2">Per-day publishes</h3>
                <table className="w-full text-xs">
                  <thead>
                    <tr className="text-left text-slate-500">
                      <th>Date</th>
                      <th>Publishes</th>
                      <th>Avg score change</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.timeline.map((t) => (
                      <tr key={t.date} className="border-t border-slate-100 dark:border-slate-800">
                        <td>{t.date}</td>
                        <td>{t.publishes}</td>
                        <td>{fmt(t.avg_score_delta)}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </section>
              <section>
                <h3 className="text-sm font-semibold mb-2">Products</h3>
                <table className="w-full text-xs">
                  <thead>
                    <tr className="text-left text-slate-500">
                      <th>SKU</th>
                      <th>Title</th>
                      <th>Publishes</th>
                      <th>Net score change</th>
                    </tr>
                  </thead>
                  <tbody>
                    {data.products.map((p) => (
                      <tr key={p.product_id} className="border-t border-slate-100 dark:border-slate-800">
                        <td>{p.sku}</td>
                        <td>{p.title}</td>
                        <td>{p.publishes}</td>
                        <td>{p.net_score_delta}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </section>
            </>
          )}
        </>
      )}
    </div>
  );
}
