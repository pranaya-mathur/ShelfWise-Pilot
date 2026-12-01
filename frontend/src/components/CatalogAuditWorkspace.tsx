"use client";

import React, { useCallback, useEffect, useState } from "react";
import { api, type AuditPack, type AuditRuleDef, type AuditRunV2 } from "@/lib/api";

const AREA_LABEL: Record<string, string> = {
  completeness: "Completeness",
  content: "Content",
  accuracy: "Accuracy",
  seo: "SEO",
  images: "Images",
  taxonomy: "Taxonomy",
  variants: "Variants",
  policy: "Policy",
};

export default function CatalogAuditWorkspace() {
  const [version, setVersion] = useState("v2.0.0");
  const [run, setRun] = useState<AuditRunV2 | null>(null);
  const [rules, setRules] = useState<AuditRuleDef[]>([]);
  const [packs, setPacks] = useState<AuditPack[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      setError(null);
      const [latest, r, p] = await Promise.all([api.getLatestAuditRun(), api.listAuditRules(version), api.getAuditPacks()]);
      setRun(latest);
      setRules(r);
      setPacks(p.packs);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to load audit data");
    }
  }, [version]);

  useEffect(() => {
    void load();
  }, [load]);

  const runAudit = async () => {
    setBusy(true);
    setError(null);
    try {
      setRun(await api.runAuditWithRuleSet(version));
    } catch (e) {
      setError(e instanceof Error ? e.message : "Audit failed");
    } finally {
      setBusy(false);
    }
  };

  const cov = run?.summary_scores.coverage;
  const areas = cov ? Object.entries(cov.by_area) : [];

  return (
    <div className="space-y-5" data-testid="catalog-audit-workspace">
      <div className="flex flex-wrap items-center gap-3 p-4 rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900/60">
        <label className="text-xs font-semibold">
          Rule set{" "}
          <select
            value={version}
            onChange={(e) => setVersion(e.target.value)}
            className="ml-1 px-2 py-1 rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950"
          >
            <option value="v2.0.0">v2.0.0 (rule packs)</option>
            <option value="v1.0.0">v1.0.0 (legacy, reproducible)</option>
          </select>
        </label>
        <button
          onClick={runAudit}
          disabled={busy}
          className="px-4 py-1.5 rounded-lg bg-emerald-600 text-white text-xs font-semibold disabled:opacity-50"
        >
          {busy ? "Running…" : "Run audit"}
        </button>
        <span className="text-xs text-slate-500">{rules.length} rules in {version}</span>
      </div>

      {error && (
        <div role="alert" className="p-3 text-xs rounded-lg bg-rose-50 text-rose-700 border border-rose-200">
          {error}
        </div>
      )}

      {!run ? (
        <p className="text-sm text-slate-500">No audit has been run yet. Import products, then run an audit.</p>
      ) : (
        <div className="grid grid-cols-1 md:grid-cols-4 gap-3">
          <Stat label="Rule set" value={run.rule_set_version} />
          <Stat label="Products evaluated" value={String(run.summary_scores.items_evaluated ?? 0)} />
          <Stat label="Average score" value={String(run.summary_scores.overall_score ?? "—")} />
          <Stat
            label="Rule coverage"
            value={cov ? `${Math.round(cov.evaluated_ratio * 100)}%` : "n/a (v1)"}
            hint={cov ? `${cov.not_evaluated} rule checks could not be evaluated (missing inputs)` : undefined}
          />
        </div>
      )}

      {cov && (
        <section className="p-4 rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900/60 space-y-2">
          <h3 className="text-sm font-bold">Coverage by area</h3>
          <table className="w-full text-xs">
            <thead>
              <tr className="text-left text-slate-500">
                <th className="py-1">Area</th><th>Pass</th><th>Fail</th><th>Not evaluated</th><th>N/A</th>
              </tr>
            </thead>
            <tbody>
              {areas.map(([a, b]) => (
                <tr key={a} className="border-t border-slate-100 dark:border-slate-800">
                  <td className="py-1">{AREA_LABEL[a] || a}</td>
                  <td>{b.pass}</td><td>{b.fail}</td><td>{b.not_evaluated}</td><td>{b.not_applicable}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {Object.keys(cov.missing_inputs).length > 0 && (
            <p className="text-[11px] text-slate-500">
              Missing inputs reduce coverage (never treated as pass or fail):{" "}
              {Object.entries(cov.missing_inputs).map(([k, n]) => `${k} (${n})`).join(", ")}
            </p>
          )}
        </section>
      )}

      {run?.summary_scores.pack_distribution && Object.keys(run.summary_scores.pack_distribution).length > 0 && (
        <section className="p-4 rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900/60">
          <h3 className="text-sm font-bold mb-2">Category packs applied</h3>
          <div className="flex flex-wrap gap-2 text-xs">
            {Object.entries(run.summary_scores.pack_distribution).map(([k, n]) => (
              <span key={k} className="px-2 py-1 rounded bg-slate-100 dark:bg-slate-800">{k}: {n}</span>
            ))}
          </div>
        </section>
      )}

      <section className="p-4 rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900/60 space-y-2">
        <h3 className="text-sm font-bold">Category packs</h3>
        <div className="grid grid-cols-1 md:grid-cols-2 gap-3 text-xs">
          {packs.map((p) => (
            <div key={p.pack} className="p-3 rounded-lg border border-slate-200 dark:border-slate-800">
              <div className="font-semibold capitalize">{p.pack}</div>
              {p.required.length === 0 ? (
                <div className="text-slate-500">Fallback checks only.</div>
              ) : (
                <ul className="list-disc ml-4 text-slate-600 dark:text-slate-300">
                  {p.required.map((r) => (
                    <li key={r.rule}>{r.label} <span className="text-slate-400">({r.severity.toLowerCase()})</span></li>
                  ))}
                </ul>
              )}
            </div>
          ))}
        </div>
      </section>
    </div>
  );
}

function Stat({ label, value, hint }: { label: string; value: string; hint?: string }) {
  return (
    <div className="p-3 rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900/60">
      <div className="text-[11px] uppercase text-slate-500">{label}</div>
      <div className="text-lg font-bold">{value}</div>
      {hint && <div className="text-[11px] text-slate-500">{hint}</div>}
    </div>
  );
}
