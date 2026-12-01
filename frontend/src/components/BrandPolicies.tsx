"use client";

import React, { useCallback, useEffect, useState } from "react";
import { api, type BrandPolicyOut, type BrandPolicyVersionOut, type EffectivePolicyOut, type PolicyRulesIn } from "@/lib/api";

const split = (s: string): string[] =>
  s
    .split(/[\n,]/)
    .map((t) => t.trim())
    .filter(Boolean);

const join = (a?: string[]): string => (a || []).join(", ");

export default function BrandPolicies() {
  const [policies, setPolicies] = useState<BrandPolicyOut[]>([]);
  const [effective, setEffective] = useState<EffectivePolicyOut | null>(null);
  const [versions, setVersions] = useState<Record<string, BrandPolicyVersionOut[]>>({});
  const [name, setName] = useState("Brand policy");
  const [banned, setBanned] = useState("");
  const [claims, setClaims] = useState("");
  const [required, setRequired] = useState("");
  const [tone, setTone] = useState("");
  const [maxTitle, setMaxTitle] = useState("");
  const [editing, setEditing] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const [p, e] = await Promise.all([api.listBrandPolicies(), api.getEffectivePolicy()]);
      setPolicies(p);
      setEffective(e);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load policies");
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const rules = (): PolicyRulesIn => ({
    banned_terms: split(banned),
    forbidden_claims: split(claims),
    required_title_terms: split(required),
    tone: tone || null,
    max_title_length: maxTitle ? Number(maxTitle) : null,
  });

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    try {
      if (editing) await api.addBrandPolicyVersion(editing, rules(), "Updated in UI");
      else await api.createBrandPolicy({ name, rules: rules() });
      setEditing(null);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to save policy");
    }
  };

  const edit = (p: BrandPolicyOut) => {
    setEditing(p.id);
    setName(p.name);
    setBanned(join(p.rules.banned_terms));
    setClaims(join(p.rules.forbidden_claims));
    setRequired(join(p.rules.required_title_terms));
    setTone(p.rules.tone || "");
    setMaxTitle(p.rules.max_title_length ? String(p.rules.max_title_length) : "");
  };

  const showVersions = async (id: string) => {
    try {
      setVersions((v) => ({ ...v, [id]: [] }));
      const res = await api.listBrandPolicyVersions(id);
      setVersions((v) => ({ ...v, [id]: res }));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load versions");
    }
  };

  const archive = async (id: string) => {
    try {
      await api.archiveBrandPolicy(id);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to archive");
    }
  };

  return (
    <div className="space-y-5" data-testid="brand-policies">
      {error && (
        <div role="alert" className="p-3 text-xs rounded-lg bg-rose-50 text-rose-700 border border-rose-200">
          {error}
        </div>
      )}
      <div className="p-3 rounded-lg bg-amber-50 border border-amber-200 text-xs text-amber-800 dark:bg-amber-500/10 dark:text-amber-200">
        Precedence: <strong>system safety</strong> &gt; store policy &gt; organization policy. A brand policy can add restrictions
        but can never allow system-banned terms or weaken claim grounding.
        {effective && effective.system_banned_terms.length > 0 && (
          <span> System-banned: {effective.system_banned_terms.join(", ")}.</span>
        )}
      </div>

      <form onSubmit={submit} className="p-4 rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900/60 grid grid-cols-1 md:grid-cols-2 gap-3 text-xs">
        <label className="space-y-1">
          <span className="font-semibold">Policy name</span>
          <input
            aria-label="Policy name"
            className="w-full px-2 py-1 rounded border border-slate-300 dark:border-slate-700 bg-transparent"
            value={name}
            disabled={Boolean(editing)}
            onChange={(e) => setName(e.target.value)}
          />
        </label>
        <label className="space-y-1">
          <span className="font-semibold">Banned terms (comma separated)</span>
          <input
            aria-label="Banned terms"
            className="w-full px-2 py-1 rounded border border-slate-300 dark:border-slate-700 bg-transparent"
            value={banned}
            onChange={(e) => setBanned(e.target.value)}
          />
        </label>
        <label className="space-y-1">
          <span className="font-semibold">Forbidden claims</span>
          <input
            aria-label="Forbidden claims"
            className="w-full px-2 py-1 rounded border border-slate-300 dark:border-slate-700 bg-transparent"
            value={claims}
            onChange={(e) => setClaims(e.target.value)}
          />
        </label>
        <label className="space-y-1">
          <span className="font-semibold">Required title terms</span>
          <input
            aria-label="Required title terms"
            className="w-full px-2 py-1 rounded border border-slate-300 dark:border-slate-700 bg-transparent"
            value={required}
            onChange={(e) => setRequired(e.target.value)}
          />
        </label>
        <label className="space-y-1">
          <span className="font-semibold">Tone</span>
          <select
            aria-label="Tone"
            className="w-full px-2 py-1 rounded border border-slate-300 dark:border-slate-700 bg-transparent"
            value={tone}
            onChange={(e) => setTone(e.target.value)}
          >
            <option value="">(none)</option>
            {["neutral", "professional", "friendly", "luxury", "technical", "playful"].map((t) => (
              <option key={t}>{t}</option>
            ))}
          </select>
        </label>
        <label className="space-y-1">
          <span className="font-semibold">Max title length</span>
          <input
            aria-label="Max title length"
            type="number"
            className="w-full px-2 py-1 rounded border border-slate-300 dark:border-slate-700 bg-transparent"
            value={maxTitle}
            onChange={(e) => setMaxTitle(e.target.value)}
          />
        </label>
        <div className="md:col-span-2 flex gap-2">
          <button className="px-3 py-1 rounded bg-emerald-600 text-white">{editing ? "Save new version" : "Create policy"}</button>
          {editing && (
            <button type="button" className="px-3 py-1 rounded border border-slate-300" onClick={() => setEditing(null)}>
              Cancel edit
            </button>
          )}
        </div>
      </form>

      <section className="space-y-2">
        <h3 className="text-sm font-semibold">Policies</h3>
        {policies.length === 0 && <p className="text-xs text-slate-500">No brand policy yet. AI output is governed by system safety rules only.</p>}
        {policies.map((p) => (
          <div key={p.id} className="p-3 rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900/60 text-xs space-y-1">
            <div className="flex flex-wrap items-center gap-2">
              <strong>{p.name}</strong>
              <span className="px-2 py-0.5 rounded-full bg-slate-100 dark:bg-slate-800">{p.scope}</span>
              <span className="text-slate-500">v{p.current_version}</span>
              <button className="underline" onClick={() => edit(p)}>
                Edit
              </button>
              <button className="underline" onClick={() => showVersions(p.id)}>
                Version history
              </button>
              <button className="underline text-rose-600" onClick={() => archive(p.id)}>
                Archive
              </button>
            </div>
            <div className="text-slate-500">
              Banned: {join(p.rules.banned_terms) || "—"} · Required in title: {join(p.rules.required_title_terms) || "—"} · Tone: {p.rules.tone || "—"}
            </div>
            {versions[p.id] && (
              <ul className="list-disc pl-5">
                {versions[p.id].map((v) => (
                  <li key={v.id}>
                    v{v.version} — {v.change_note || "no note"} ({new Date(v.created_at).toLocaleString()})
                  </li>
                ))}
              </ul>
            )}
          </div>
        ))}
      </section>

      {effective?.effective && (
        <section className="p-3 rounded-xl border border-emerald-200 bg-emerald-50/40 text-xs space-y-1" data-testid="effective-policy">
          <h3 className="text-sm font-semibold">Effective policy (organization level)</h3>
          <div>Banned: {join(effective.effective.banned_terms) || "—"}</div>
          <div>Forbidden claims: {join(effective.effective.forbidden_claims) || "—"}</div>
          <div>Required title terms: {join(effective.effective.required_title_terms) || "—"}</div>
          {effective.effective.ignored_overrides.length > 0 && (
            <div className="text-rose-700">
              Ignored overrides: {effective.effective.ignored_overrides.map((o) => `${o.term} (${o.reason})`).join("; ")}
            </div>
          )}
        </section>
      )}
    </div>
  );
}
