"use client";

import React, { useCallback, useEffect, useState } from "react";
import { api } from "@/lib/api";

export default function CompetitorIntelligence() {
  const [sources, setSources] = useState<any[]>([]);
  const [matches, setMatches] = useState<any[]>([]);
  const [gaps, setGaps] = useState<any | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [s, m, g] = await Promise.all([
        api.listCompetitorSources(),
        api.listCompetitorMatches(),
        api.getAssortmentGaps(),
      ]);
      setSources(s);
      setMatches(m);
      setGaps(g);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load competitor intelligence");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  return (
    <div className="space-y-5" data-testid="competitor-intelligence">
      <div className="flex items-center justify-between">
        <div>
          <h2 className="text-lg font-semibold">Competitor Intelligence</h2>
          <p className="text-xs text-slate-500">
            Observation-only competitor catalog — never writes merchant products or AI grounding.
          </p>
        </div>
        <button
          type="button"
          onClick={() => void load()}
          className="text-xs px-3 py-1.5 rounded-lg border border-slate-200 dark:border-slate-700"
        >
          Refresh
        </button>
      </div>
      {error && (
        <div role="alert" className="p-3 text-xs rounded-lg bg-rose-50 text-rose-700 border border-rose-200">
          {error}
        </div>
      )}
      {loading ? (
        <p className="text-sm text-slate-500">Loading…</p>
      ) : sources.length === 0 ? (
        <p className="text-sm text-slate-500" data-testid="competitor-empty">
          No competitor sources configured yet. Add a source via API or CSV ingest to begin matching.
        </p>
      ) : (
        <>
          <section>
            <h3 className="text-sm font-semibold mb-2">Sources ({sources.length})</h3>
            <ul className="text-xs space-y-1">
              {sources.map((s) => (
                <li key={s.id} className="flex justify-between border-b border-slate-100 dark:border-slate-800 py-1">
                  <span>
                    {s.name} · {s.website_domain}
                  </span>
                  <span className="text-slate-500">{s.status}</span>
                </li>
              ))}
            </ul>
          </section>
          <section>
            <h3 className="text-sm font-semibold mb-2">Matches ({matches.length})</h3>
            {matches.length === 0 ? (
              <p className="text-xs text-slate-500">No matches yet. Run product matching after ingest.</p>
            ) : (
              <table className="w-full text-xs">
                <thead>
                  <tr className="text-left text-slate-500">
                    <th>Class</th>
                    <th>Score</th>
                    <th>Confidence</th>
                    <th>Method</th>
                  </tr>
                </thead>
                <tbody>
                  {matches.slice(0, 25).map((m) => (
                    <tr key={m.id} className="border-t border-slate-100 dark:border-slate-800">
                      <td>{m.match_class}</td>
                      <td>{m.score}</td>
                      <td>{m.confidence}</td>
                      <td>{m.method}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </section>
          {gaps && (
            <section className="text-xs text-slate-600 dark:text-slate-300">
              Assortment gaps — competitor-only: {gaps.competitor_only_count}; merchant uncovered:{" "}
              {gaps.merchant_uncovered_count}
            </section>
          )}
        </>
      )}
    </div>
  );
}
