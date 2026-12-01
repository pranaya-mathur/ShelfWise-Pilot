"use client";

import React, { useCallback, useEffect, useState } from "react";
import { api, type AiFieldCapability, type AiFieldName, type SuggestionItem } from "@/lib/api";

const DEFAULT_FIELDS: AiFieldName[] = ["title", "description"];

export default function AiOptimization() {
  const [caps, setCaps] = useState<AiFieldCapability[]>([]);
  const [note, setNote] = useState("");
  const [selected, setSelected] = useState<AiFieldName[]>(DEFAULT_FIELDS);
  const [suggestions, setSuggestions] = useState<SuggestionItem[]>([]);
  const [result, setResult] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      const [f, s] = await Promise.all([api.listAiFields(), api.fetchSuggestions()]);
      setCaps(f.fields);
      setNote(f.writeback_note);
      setSuggestions(s.slice(0, 20));
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to load AI optimization data");
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const toggle = (name: AiFieldName) =>
    setSelected((cur) => (cur.includes(name) ? cur.filter((f) => f !== name) : [...cur, name]));

  const generate = async () => {
    if (selected.length === 0) {
      setError("Select at least one field.");
      return;
    }
    setBusy(true);
    setError(null);
    setResult(null);
    try {
      const res = (await api.generateSuggestions(true, 25, selected)) as {
        generated_suggestions_count?: number;
        proposals_summary?: Record<string, number>;
      };
      setResult(
        `Generated ${res.generated_suggestions_count ?? 0} suggestion(s): ` +
          Object.entries(res.proposals_summary || {})
            .map(([k, v]) => `${k.replace(/_/g, " ")} ${v}`)
            .join(", ")
      );
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Generation failed");
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-5" data-testid="ai-optimization">
      {error && (
        <div role="alert" className="p-3 text-xs rounded-lg bg-rose-50 text-rose-700 border border-rose-200">
          {error}
        </div>
      )}
      <section className="p-4 rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900/60 space-y-3">
        <h3 className="text-sm font-semibold">Fields to optimize</h3>
        <p className="text-xs text-slate-500">
          Every proposal is checked against your verified product facts, evidence and brand policy, then waits for human review.
          {note ? ` ${note}` : ""}
        </p>
        <div className="grid grid-cols-1 md:grid-cols-2 gap-2">
          {caps.map((c) => (
            <label key={c.name} className="flex items-start gap-2 text-xs p-2 rounded border border-slate-200 dark:border-slate-800">
              <input type="checkbox" checked={selected.includes(c.name)} onChange={() => toggle(c.name)} aria-label={c.label} />
              <span>
                <span className="font-medium">{c.label}</span>
                <span
                  className={`ml-2 px-1.5 py-0.5 rounded-full border ${
                    c.shopify_writable ? "bg-emerald-50 text-emerald-700 border-emerald-200" : "bg-amber-50 text-amber-700 border-amber-200"
                  }`}
                >
                  {c.shopify_writable ? "Publishes to Shopify" : "Review / export only"}
                </span>
                {c.note && <span className="block text-slate-500">{c.note}</span>}
              </span>
            </label>
          ))}
        </div>
        <button disabled={busy} onClick={generate} className="px-3 py-1.5 text-xs rounded bg-emerald-600 text-white disabled:opacity-50">
          {busy ? "Generating…" : "Generate grounded suggestions"}
        </button>
        {result && <div className="text-xs text-emerald-700">{result}</div>}
      </section>

      <section className="space-y-2">
        <h3 className="text-sm font-semibold">Recent suggestions</h3>
        {suggestions.length === 0 && <p className="text-xs text-slate-500">No suggestions yet.</p>}
        {suggestions.map((s) => (
          <div key={s.id} className="p-3 rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900/60 text-xs flex flex-wrap items-center gap-2">
            <strong>{s.sku}</strong>
            <span className="px-2 py-0.5 rounded-full bg-slate-100 dark:bg-slate-800">{s.status}</span>
            <span className="text-slate-500">
              {(s.proposed_patch?.proposals || []).map((p) => p.field).join(", ") || "no proposals"}
            </span>
            {s.prompt_version && <span className="text-slate-400">prompt {s.prompt_version}</span>}
          </div>
        ))}
      </section>
    </div>
  );
}
