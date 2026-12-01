"use client";

import React, { useCallback, useEffect, useState } from "react";
import { api, type PostPublishCheckOut, type PublishJobResponse } from "@/lib/api";

export default function PublishingCenter() {
  const [jobs, setJobs] = useState<PublishJobResponse[]>([]);
  const [checks, setChecks] = useState<Record<string, PostPublishCheckOut>>({});
  const [reasons, setReasons] = useState<Record<string, string>>({});
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const [j, c] = await Promise.all([api.fetchPublishJobs(), api.listPostPublishChecks()]);
      setJobs(j);
      setChecks(Object.fromEntries(c.map((x) => [x.publish_job_id, x])));
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load publishing history");
    }
  }, []);

  useEffect(() => {
    void load();
  }, [load]);

  const rollback = async (jobId: string, execute: boolean) => {
    const reason = (reasons[jobId] || "").trim();
    if (reason.length < 3) {
      setError("A rollback reason (at least 3 characters) is required.");
      return;
    }
    setError(null);
    setMessage(null);
    try {
      const r = await api.rollbackPublish(jobId, reason, execute);
      setMessage(
        r.executed
          ? `Rollback ${r.status === "PUBLISHED" ? "published and verified" : `finished as ${r.status}`}.`
          : "Rollback change created and waiting to be published. It was NOT sent to Shopify yet."
      );
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Rollback failed");
    }
  };

  return (
    <div className="space-y-4" data-testid="publishing-center">
      {error && (
        <div role="alert" className="p-3 text-xs rounded-lg bg-rose-50 text-rose-700 border border-rose-200">
          {error}
        </div>
      )}
      {message && <div className="p-3 text-xs rounded-lg bg-emerald-50 text-emerald-700 border border-emerald-200">{message}</div>}
      <p className="text-xs text-slate-500">
        After every successful publish ShelfWise re-fetches the live product, stores it as a new version and re-audits it. Rollback creates a new
        reviewed change that restores the previous values; it never edits Shopify directly.
      </p>
      {jobs.length === 0 && <p className="text-sm text-slate-500">No publish jobs yet.</p>}
      {jobs.map((j) => {
        const c = checks[j.id];
        return (
          <div key={j.id} className="p-3 rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900/60 text-xs space-y-2">
            <div className="flex flex-wrap items-center gap-2">
              <strong>{j.published_fields.join(", ") || "—"}</strong>
              <span className="px-2 py-0.5 rounded-full bg-slate-100 dark:bg-slate-800">{j.status}</span>
              <span className="text-slate-500">{new Date(j.created_at).toLocaleString()}</span>
              {c && <span className="text-slate-500">{c.kind === "ROLLBACK" ? "rollback" : "publish"}</span>}
            </div>
            {j.error_message && <p className="text-rose-700">{j.error_message}</p>}
            {c && (
              <p>
                Re-audit ({c.rule_set_version}): score {c.score_before ?? "—"} → {c.score_after ?? "—"}
                {c.score_delta != null && ` (${c.score_delta >= 0 ? "+" : ""}${c.score_delta})`}, issues {c.issues_before ?? "—"} → {c.issues_after ?? "—"}
                {c.rolled_back_at && " · rolled back"}
              </p>
            )}
            {j.status === "SUCCEEDED" && c && c.kind === "PUBLISH" && !c.rolled_back_at && (
              <div className="flex flex-wrap items-center gap-2">
                <input
                  aria-label={`Rollback reason for ${j.id}`}
                  placeholder="Rollback reason (required)"
                  className="flex-1 min-w-[10rem] px-2 py-1 rounded border border-slate-300 dark:border-slate-700 bg-transparent"
                  value={reasons[j.id] || ""}
                  onChange={(e) => setReasons((r) => ({ ...r, [j.id]: e.target.value }))}
                />
                <button className="px-2 py-1 rounded border border-slate-300" onClick={() => rollback(j.id, false)}>
                  Prepare rollback
                </button>
                <button className="px-2 py-1 rounded bg-rose-600 text-white" onClick={() => rollback(j.id, true)}>
                  Rollback now
                </button>
              </div>
            )}
          </div>
        );
      })}
    </div>
  );
}
