"use client";

import React, { useCallback, useEffect, useRef, useState } from "react";
import {
  api,
  type DiscoveredUrlOut,
  type DiscoverySessionOut,
} from "@/lib/api";

type Kind = "website" | "sitemap" | "collection";

const KIND_HELP: Record<Kind, string> = {
  website: "Seed with a store homepage. Sitemaps are discovered via robots.txt; HTML links are the fallback.",
  sitemap: "Provide a sitemap.xml (or index) URL. Nested sitemaps and .gz are supported within safety limits.",
  collection: "Provide a collection/category URL. Pagination is followed up to a bounded page limit.",
};

const CLASS_ORDER = ["product", "uncertain", "category", "non_product", "duplicate", "excluded"];

function errMsg(e: unknown, fallback: string) {
  return e instanceof Error ? e.message : fallback;
}

export default function WebsiteDiscoveryPanel({ onConfirmed }: { onConfirmed?: () => void }) {
  const [kind, setKind] = useState<Kind>("website");
  const [seedUrl, setSeedUrl] = useState("");
  const [maxUrls, setMaxUrls] = useState(500);
  const [session, setSession] = useState<DiscoverySessionOut | null>(null);
  const [urls, setUrls] = useState<DiscoveredUrlOut[]>([]);
  const [filter, setFilter] = useState<string>("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);

  const loadUrls = useCallback(
    async (id: string, classification?: string) => {
      const data = await api.previewDiscoveryUrls(id, { classification: classification || undefined, limit: 200 });
      setUrls(data.items);
    },
    []
  );

  const poll = useCallback(
    async (id: string) => {
      try {
        const s = await api.getDiscovery(id);
        setSession(s);
        if (["QUEUED", "DISCOVERING"].includes(s.status)) {
          timer.current = setTimeout(() => void poll(id), 2000);
        } else if (s.status === "PREVIEW_READY" || s.status === "CONFIRMED") {
          await loadUrls(id, filter);
        }
      } catch (e) {
        setError(errMsg(e, "Failed to load discovery status"));
      }
    },
    [filter, loadUrls]
  );

  useEffect(
    () => () => {
      if (timer.current) clearTimeout(timer.current);
    },
    []
  );

  const start = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setNotice(null);
    if (!/^https?:\/\//i.test(seedUrl.trim())) {
      setError("Enter a full http(s) URL.");
      return;
    }
    setBusy(true);
    try {
      const s = await api.createDiscovery({ seed_url: seedUrl.trim(), source_kind: kind, max_urls: maxUrls });
      setSession(s);
      setUrls([]);
      void poll(s.id);
    } catch (err) {
      setError(errMsg(err, "Failed to start discovery"));
    } finally {
      setBusy(false);
    }
  };

  const toggle = async (u: DiscoveredUrlOut) => {
    if (!session) return;
    try {
      await api.updateDiscoverySelection(
        session.id,
        u.selected ? { deselect_ids: [u.id] } : { select_ids: [u.id] }
      );
      await loadUrls(session.id, filter);
    } catch (err) {
      setError(errMsg(err, "Selection failed"));
    }
  };

  const confirm = async () => {
    if (!session) return;
    setBusy(true);
    setError(null);
    try {
      const res = await api.confirmDiscovery(session.id, { run_audit: true });
      setNotice(`Import queued for ${String((res as { queued_urls?: number }).queued_urls ?? "selected")} URL(s).`);
      onConfirmed?.();
      await poll(session.id);
    } catch (err) {
      setError(errMsg(err, "Confirm failed"));
    } finally {
      setBusy(false);
    }
  };

  const stats = (session?.stats || {}) as Record<string, unknown>;
  const counts = (stats.counts || {}) as Record<string, number>;

  return (
    <div className="space-y-4" data-testid="website-discovery-panel">
      <form onSubmit={start} className="space-y-3">
        <div className="flex gap-2" role="tablist" aria-label="Discovery source kind">
          {(["website", "sitemap", "collection"] as Kind[]).map((k) => (
            <button
              key={k}
              type="button"
              role="tab"
              aria-selected={kind === k}
              onClick={() => setKind(k)}
              className={`px-3 py-1.5 rounded-lg text-xs font-semibold border ${
                kind === k
                  ? "bg-emerald-50 border-emerald-300 text-emerald-700 dark:bg-emerald-500/10 dark:text-emerald-300"
                  : "border-slate-200 dark:border-slate-700 text-slate-600 dark:text-slate-300"
              }`}
            >
              {k[0].toUpperCase() + k.slice(1)}
            </button>
          ))}
        </div>
        <p className="text-xs text-slate-500 dark:text-slate-400">{KIND_HELP[kind]}</p>
        <input
          value={seedUrl}
          onChange={(e) => setSeedUrl(e.target.value)}
          placeholder={kind === "sitemap" ? "https://store.example/sitemap.xml" : "https://store.example/"}
          className="w-full px-3 py-2 text-sm rounded-lg border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950"
          aria-label="Discovery seed URL"
        />
        <div className="flex items-center gap-3 text-xs text-slate-600 dark:text-slate-300">
          <label>
            Max URLs{" "}
            <input
              type="number"
              min={1}
              max={10000}
              value={maxUrls}
              onChange={(e) => setMaxUrls(Number(e.target.value) || 1)}
              className="w-24 ml-1 px-2 py-1 rounded border border-slate-300 dark:border-slate-700 bg-white dark:bg-slate-950"
            />
          </label>
          <span>Crawl is limited to the seed host (and www variant).</span>
        </div>
        <button
          type="submit"
          disabled={busy}
          className="px-4 py-2 rounded-lg bg-emerald-600 text-white text-sm font-semibold disabled:opacity-50"
        >
          {busy ? "Starting…" : "Discover products"}
        </button>
      </form>

      {error && (
        <div role="alert" className="p-3 text-xs rounded-lg bg-rose-50 text-rose-700 border border-rose-200">
          {error}
        </div>
      )}
      {notice && <div className="p-3 text-xs rounded-lg bg-emerald-50 text-emerald-700 border border-emerald-200">{notice}</div>}

      {session && (
        <div className="space-y-3 p-3 rounded-xl border border-slate-200 dark:border-slate-800">
          <div className="flex flex-wrap items-center gap-2 text-xs">
            <span className="font-semibold">Discovery</span>
            <span className="px-2 py-0.5 rounded bg-slate-100 dark:bg-slate-800 font-mono">{session.status}</span>
            {session.error_code && (
              <span className="text-rose-600">
                {session.error_code}: {session.error_message}
              </span>
            )}
            {stats.truncated ? <span className="text-amber-600">Result truncated at limit — partial preview.</span> : null}
          </div>
          <div className="flex flex-wrap gap-2 text-xs">
            {CLASS_ORDER.filter((c) => counts[c] != null).map((c) => (
              <button
                key={c}
                type="button"
                onClick={async () => {
                  const next = filter === c ? "" : c;
                  setFilter(next);
                  await loadUrls(session.id, next);
                }}
                className={`px-2 py-1 rounded border ${
                  filter === c ? "border-emerald-400 bg-emerald-50 text-emerald-700" : "border-slate-200 dark:border-slate-700"
                }`}
              >
                {c}: {counts[c]}
              </button>
            ))}
          </div>

          {urls.length > 0 && (
            <div className="max-h-72 overflow-y-auto divide-y divide-slate-100 dark:divide-slate-800 text-xs">
              {urls.map((u) => (
                <label key={u.id} className="flex items-start gap-2 py-1.5">
                  <input
                    type="checkbox"
                    checked={u.selected}
                    disabled={!["product", "uncertain"].includes(u.classification) || Boolean(session.confirmed_at)}
                    onChange={() => void toggle(u)}
                  />
                  <span className="flex-1 break-all">{u.url}</span>
                  <span className="px-1.5 rounded bg-slate-100 dark:bg-slate-800">{u.classification}</span>
                </label>
              ))}
            </div>
          )}

          {session.status === "PREVIEW_READY" && !session.confirmed_at && (
            <button
              type="button"
              onClick={confirm}
              disabled={busy || urls.every((u) => !u.selected)}
              className="px-4 py-2 rounded-lg bg-emerald-600 text-white text-sm font-semibold disabled:opacity-50"
            >
              Confirm &amp; import selected
            </button>
          )}
          {session.confirmed_at && <div className="text-xs text-emerald-700">Confirmed — imports are running in the background.</div>}
        </div>
      )}
    </div>
  );
}
