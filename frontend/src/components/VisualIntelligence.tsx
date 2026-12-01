"use client";

import React, { useCallback, useEffect, useState } from "react";
import { api } from "@/lib/api";

export default function VisualIntelligence() {
  const [assets, setAssets] = useState<any[]>([]);
  const [analyses, setAnalyses] = useState<any[]>([]);
  const [dups, setDups] = useState<any[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);

  const load = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const [a, an, d] = await Promise.all([
        api.listVisualAssets(),
        api.listVisualAnalyses(),
        api.listDuplicateImageGroups(),
      ]);
      setAssets(a);
      setAnalyses(an);
      setDups(d);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load visual intelligence");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  return (
    <div className="space-y-5" data-testid="visual-intelligence">
      <div>
        <h2 className="text-lg font-semibold">Visual Intelligence</h2>
        <p className="text-xs text-slate-500">
          Quality, duplicates, OCR evidence, and consistency — no AI image generation or image writeback.
        </p>
      </div>
      {error && (
        <div role="alert" className="p-3 text-xs rounded-lg bg-rose-50 text-rose-700 border border-rose-200">
          {error}
        </div>
      )}
      {loading ? (
        <p className="text-sm text-slate-500">Loading…</p>
      ) : assets.length === 0 && analyses.length === 0 ? (
        <p className="text-sm text-slate-500" data-testid="visual-empty">
          No image assets analyzed yet. Upload a product image to run quality and OCR checks.
        </p>
      ) : (
        <>
          <div className="grid grid-cols-3 gap-3 text-center">
            <div className="p-3 rounded-xl border border-slate-200 dark:border-slate-800">
              <div className="text-[11px] uppercase text-slate-500">Assets</div>
              <div className="text-lg font-bold">{assets.length}</div>
            </div>
            <div className="p-3 rounded-xl border border-slate-200 dark:border-slate-800">
              <div className="text-[11px] uppercase text-slate-500">Analyses</div>
              <div className="text-lg font-bold">{analyses.length}</div>
            </div>
            <div className="p-3 rounded-xl border border-slate-200 dark:border-slate-800">
              <div className="text-[11px] uppercase text-slate-500">Duplicate groups</div>
              <div className="text-lg font-bold">{dups.length}</div>
            </div>
          </div>
          <section>
            <h3 className="text-sm font-semibold mb-2">Recent analyses</h3>
            <table className="w-full text-xs">
              <thead>
                <tr className="text-left text-slate-500">
                  <th>Quality</th>
                  <th>Consistency</th>
                  <th>OCR candidates</th>
                </tr>
              </thead>
              <tbody>
                {analyses.slice(0, 20).map((a) => (
                  <tr key={a.id} className="border-t border-slate-100 dark:border-slate-800">
                    <td>{a.quality_score ?? "—"}</td>
                    <td>{a.consistency_outcome ?? "—"}</td>
                    <td>{Array.isArray(a.ocr_candidates) ? a.ocr_candidates.length : 0}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </section>
        </>
      )}
    </div>
  );
}
