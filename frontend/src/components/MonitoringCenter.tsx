"use client";

import React, { useCallback, useEffect, useState } from "react";
import { api, type MonitoringEventOut, type MonitoringSummary } from "@/lib/api";

const SEV_STYLE: Record<string, string> = {
  CRITICAL: "bg-rose-50 text-rose-700 border-rose-200",
  WARNING: "bg-amber-50 text-amber-700 border-amber-200",
  INFO: "bg-slate-100 text-slate-600 border-slate-200",
};

export default function MonitoringCenter() {
  const [events, setEvents] = useState<MonitoringEventOut[]>([]);
  const [summary, setSummary] = useState<MonitoringSummary | null>(null);
  const [filter, setFilter] = useState<string>("");
  const [notes, setNotes] = useState<Record<string, string>>({});
  const [message, setMessage] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const [e, s] = await Promise.all([api.listMonitoringEvents(filter ? { status: filter } : {}), api.getMonitoringSummary()]);
      setEvents(e.items);
      setSummary(s);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load monitoring");
    }
  }, [filter]);

  useEffect(() => {
    void load();
  }, [load]);

  const scan = async () => {
    setError(null);
    try {
      const r = await api.scanMonitoring();
      setMessage(`Scan complete: ${r.conditions_detected} condition(s) detected, ${r.new_events} new, ${r.auto_resolved} auto-resolved.`);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Scan failed");
    }
  };

  const ack = async (id: string) => {
    try {
      await api.acknowledgeMonitoringEvent(id);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to acknowledge");
    }
  };

  const resolve = async (id: string) => {
    const note = (notes[id] || "").trim();
    if (note.length < 3) {
      setError("A resolution note (at least 3 characters) is required.");
      return;
    }
    setError(null);
    try {
      await api.resolveMonitoringEvent(id, note);
      await load();
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to resolve");
    }
  };

  return (
    <div className="space-y-5" data-testid="monitoring-center">
      {error && (
        <div role="alert" className="p-3 text-xs rounded-lg bg-rose-50 text-rose-700 border border-rose-200">
          {error}
        </div>
      )}
      {message && <div className="p-3 text-xs rounded-lg bg-emerald-50 text-emerald-700 border border-emerald-200">{message}</div>}

      <div className="flex flex-wrap items-center gap-3 text-xs">
        <button onClick={scan} className="px-3 py-1.5 rounded bg-emerald-600 text-white">
          Scan now
        </button>
        <label htmlFor="mon-filter" className="font-semibold">
          Status
        </label>
        <select
          id="mon-filter"
          className="px-2 py-1 rounded border border-slate-300 dark:border-slate-700 bg-transparent"
          value={filter}
          onChange={(e) => setFilter(e.target.value)}
        >
          <option value="">All</option>
          <option value="OPEN">Open</option>
          <option value="ACKNOWLEDGED">Acknowledged</option>
          <option value="RESOLVED">Resolved</option>
        </select>
        {summary && (
          <span className="text-slate-500">
            Unread notifications: {summary.unread_notifications} · Unresolved: critical {summary.unresolved_by_severity.CRITICAL ?? 0}, warning{" "}
            {summary.unresolved_by_severity.WARNING ?? 0}
          </span>
        )}
      </div>
      <p className="text-xs text-slate-500">
        Events come from publish outcomes and on-demand scans of stored data. Repeats are grouped into one event; notifications are in-app only.
      </p>

      {events.length === 0 && <p className="text-sm text-slate-500">No monitoring events.</p>}
      {events.map((e) => (
        <div key={e.id} className="p-3 rounded-xl border border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900/60 text-xs space-y-2">
          <div className="flex flex-wrap items-center gap-2">
            <span className={`px-2 py-0.5 rounded-full border ${SEV_STYLE[e.severity] || ""}`}>{e.severity}</span>
            <strong>{e.title}</strong>
            <span className="text-slate-500">{e.event_type}</span>
            <span className="px-2 py-0.5 rounded-full bg-slate-100 dark:bg-slate-800">{e.status}</span>
            {e.occurrence_count > 1 && <span className="text-slate-500">×{e.occurrence_count}</span>}
          </div>
          {e.detail && <p className="text-slate-600 dark:text-slate-300">{e.detail}</p>}
          {e.status === "RESOLVED" ? (
            <p className="text-slate-500">
              Resolved by {e.resolved_by}: {e.resolution_note}
            </p>
          ) : (
            <div className="flex flex-wrap items-center gap-2">
              {e.status === "OPEN" && (
                <button className="px-2 py-1 rounded border border-slate-300" onClick={() => ack(e.id)}>
                  Acknowledge
                </button>
              )}
              <input
                aria-label={`Resolution note for ${e.id}`}
                placeholder="Resolution note (required)"
                className="flex-1 min-w-[10rem] px-2 py-1 rounded border border-slate-300 dark:border-slate-700 bg-transparent"
                value={notes[e.id] || ""}
                onChange={(ev) => setNotes((n) => ({ ...n, [e.id]: ev.target.value }))}
              />
              <button className="px-2 py-1 rounded bg-emerald-600 text-white" onClick={() => resolve(e.id)}>
                Resolve
              </button>
            </div>
          )}
        </div>
      ))}
    </div>
  );
}
