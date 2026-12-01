"use client";

import React, { useCallback, useEffect, useState } from "react";
import { api, DurableJob } from "@/lib/api";

export default function JobCenter() {
  const [jobs, setJobs] = useState<DurableJob[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [filter, setFilter] = useState<string>("");

  const load = useCallback(async () => {
    setError(null);
    try {
      const data = await api.listDurableJobs(
        filter ? { status: filter } : undefined
      );
      setJobs(data);
    } catch (e) {
      setError(e instanceof Error ? e.message : "Failed to load jobs");
    }
  }, [filter]);

  useEffect(() => {
    void load();
    const t = setInterval(() => void load(), 5000);
    return () => clearInterval(t);
  }, [load]);

  const cancel = async (id: string) => {
    try {
      await api.cancelDurableJob(id);
      await load();
    } catch (e) {
      setError(e instanceof Error ? e.message : "Cancel failed");
    }
  };

  return (
    <div className="space-y-4 p-4">
      <div className="flex items-center justify-between gap-2">
        <h2 className="text-xl font-semibold text-slate-900">Job Center</h2>
        <select
          value={filter}
          onChange={(e) => setFilter(e.target.value)}
          className="rounded border border-slate-300 px-2 py-1 text-sm"
        >
          <option value="">All statuses</option>
          <option value="QUEUED">Queued</option>
          <option value="PROCESSING">Processing</option>
          <option value="COMPLETED">Completed</option>
          <option value="FAILED">Failed</option>
          <option value="CANCELLED">Cancelled</option>
        </select>
      </div>
      {error && (
        <div className="rounded border border-red-200 bg-red-50 px-3 py-2 text-sm text-red-800" role="alert">
          {error}
        </div>
      )}
      <div className="overflow-x-auto rounded border border-slate-200 bg-white">
        <table className="min-w-full text-left text-sm">
          <thead className="bg-slate-50 text-slate-600">
            <tr>
              <th className="px-3 py-2">Type</th>
              <th className="px-3 py-2">Status</th>
              <th className="px-3 py-2">Progress</th>
              <th className="px-3 py-2">Created</th>
              <th className="px-3 py-2">Actions</th>
            </tr>
          </thead>
          <tbody>
            {jobs.map((j) => (
              <tr key={j.id} className="border-t">
                <td className="px-3 py-2 font-mono text-xs">{j.job_type}</td>
                <td className="px-3 py-2">{j.status}</td>
                <td className="px-3 py-2">
                  {j.progress_current}/{j.progress_total}
                </td>
                <td className="px-3 py-2 text-xs text-slate-500">
                  {new Date(j.created_at).toLocaleString()}
                </td>
                <td className="px-3 py-2">
                  {["QUEUED", "PROCESSING", "CREATED"].includes(j.status) && (
                    <button
                      type="button"
                      className="text-red-700 text-xs underline"
                      onClick={() => void cancel(j.id)}
                    >
                      Cancel
                    </button>
                  )}
                </td>
              </tr>
            ))}
            {!jobs.length && (
              <tr>
                <td colSpan={5} className="px-3 py-8 text-center text-slate-500">
                  No durable jobs yet.
                </td>
              </tr>
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}
