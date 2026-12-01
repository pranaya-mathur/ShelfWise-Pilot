"use client";

import React, { useCallback, useEffect, useState } from "react";
import {
  api,
  type AiFieldCapability,
  type EffectivePolicyOut,
  type UsageSummary,
  type WorkspaceInfo,
} from "@/lib/api";
import PilotReadinessCard from "@/components/PilotReadinessCard";

/** Settings: workspace, quota, AI usage, effective brand policy and system safeguards - all API-backed. */
export default function SettingsWorkspace() {
  const [ws, setWs] = useState<WorkspaceInfo | null>(null);
  const [usage, setUsage] = useState<UsageSummary | null>(null);
  const [policy, setPolicy] = useState<EffectivePolicyOut | null>(null);
  const [fields, setFields] = useState<AiFieldCapability[]>([]);
  const [note, setNote] = useState<string>("");
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    setError(null);
    const results = await Promise.allSettled([
      api.fetchWorkspace(),
      api.fetchUsageSummary(),
      api.getEffectivePolicy(),
      api.listAiFields(),
    ]);
    if (results[0].status === "fulfilled") setWs(results[0].value);
    if (results[1].status === "fulfilled") setUsage(results[1].value);
    if (results[2].status === "fulfilled") setPolicy(results[2].value);
    if (results[3].status === "fulfilled") {
      setFields(results[3].value.fields);
      setNote(results[3].value.writeback_note);
    }
    const failed = results.filter((r) => r.status === "rejected") as PromiseRejectedResult[];
    if (failed.length) setError(failed.map((f) => (f.reason instanceof Error ? f.reason.message : String(f.reason))).join("; "));
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const skuPct =
    ws?.sku_quota_limit && ws.sku_quota_used != null ? Math.min(100, Math.round((ws.sku_quota_used / ws.sku_quota_limit) * 100)) : null;

  return (
    <div className="space-y-6" data-testid="settings-workspace">
      {error && (
        <div role="alert" className="rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs text-amber-800">
          Some settings could not be loaded: {error}
        </div>
      )}

      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        <section className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900/60 p-4 space-y-2">
          <h3 className="text-sm font-bold text-slate-900 dark:text-white">Workspace</h3>
          {ws ? (
            <dl className="text-xs grid grid-cols-2 gap-y-1">
              <dt className="text-slate-500">Organization</dt>
              <dd>{ws.org_name}</dd>
              <dt className="text-slate-500">Plan</dt>
              <dd>{ws.plan}</dd>
              <dt className="text-slate-500">Status</dt>
              <dd>{ws.status}</dd>
              <dt className="text-slate-500">Signed in as</dt>
              <dd>{ws.user_email ? `${ws.user_email} (${ws.user_role ?? "member"})` : "demo / header tenancy"}</dd>
              <dt className="text-slate-500">SKU quota</dt>
              <dd>
                {ws.sku_quota_limit != null ? `${ws.sku_quota_used ?? 0} / ${ws.sku_quota_limit}${skuPct != null ? ` (${skuPct}%)` : ""}` : "unlimited"}
              </dd>
            </dl>
          ) : (
            <p className="text-xs text-slate-500">Loading workspace…</p>
          )}
        </section>

        <section className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900/60 p-4 space-y-2">
          <h3 className="text-sm font-bold text-slate-900 dark:text-white">AI usage (this month)</h3>
          {usage ? (
            <dl className="text-xs grid grid-cols-2 gap-y-1">
              <dt className="text-slate-500">Tokens</dt>
              <dd>
                {usage.current_month_tokens.toLocaleString()} / {usage.monthly_token_quota.toLocaleString()} ({Math.round(usage.quota_used_percentage)}%)
              </dd>
              <dt className="text-slate-500">Requests</dt>
              <dd>{usage.total_requests}</dd>
              <dt className="text-slate-500">Approx. cost</dt>
              <dd>${usage.approximate_cost_usd.toFixed(4)}</dd>
            </dl>
          ) : (
            <p className="text-xs text-slate-500">Loading usage…</p>
          )}
        </section>
      </div>

      <section className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900/60 p-4 space-y-2">
        <h3 className="text-sm font-bold text-slate-900 dark:text-white">Effective brand policy</h3>
        {policy?.effective ? (
          <p className="text-xs text-slate-600 dark:text-slate-300">
            Active, built from {policy.effective.sources.length} layer(s) ({policy.precedence.join(" > ")}). Manage rules under Brand Policies.
          </p>
        ) : (
          <p className="text-xs text-slate-500">No org/store brand policy defined. System safety rules still apply.</p>
        )}
        <p className="text-xs text-slate-500">
          System-banned terms ({policy?.system_banned_terms.length ?? 0}) can never be allowed by an org or store policy.
        </p>
      </section>

      <section className="rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900/60 p-4 space-y-2">
        <h3 className="text-sm font-bold text-slate-900 dark:text-white">AI field writeback</h3>
        {note && <p className="text-xs text-slate-500">{note}</p>}
        <ul className="text-xs grid grid-cols-1 sm:grid-cols-2 gap-1">
          {fields.map((f) => (
            <li key={f.name} className="flex justify-between border border-slate-100 dark:border-slate-800 rounded px-2 py-1">
              <span>{f.label}</span>
              <span className={f.shopify_writable ? "text-emerald-600" : "text-slate-500"}>
                {f.shopify_writable ? "Shopify-writable" : "Review / export only"}
              </span>
            </li>
          ))}
        </ul>
      </section>

      <PilotReadinessCard />
    </div>
  );
}
