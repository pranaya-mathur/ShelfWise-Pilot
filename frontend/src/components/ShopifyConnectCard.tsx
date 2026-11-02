"use client";

import React, { useState, useEffect } from "react";
import {
  Store,
  RefreshCw,
  CheckCircle2,
  AlertTriangle,
  ShieldCheck,
  Send,
  History,
  Check,
  XCircle,
} from "lucide-react";
import {
  ShopifyStoreStatusResponse,
  ShopifySyncResponse,
  PublishJobResponse,
  ApprovedChangesetItem,
  fetchShopifyStatus,
  connectShopifyStore,
  syncShopifyCatalog,
  publishChangesetToShopify,
  fetchPublishJobs,
  fetchChangesets,
} from "@/lib/api";

interface ShopifyConnectCardProps {
  onSyncComplete?: () => void;
}

export default function ShopifyConnectCard({ onSyncComplete }: ShopifyConnectCardProps) {
  const [status, setStatus] = useState<ShopifyStoreStatusResponse | null>(null);
  const [shopDomainInput, setShopDomainInput] = useState<string>("demo-acme-pilot.myshopify.com");
  const [connecting, setConnecting] = useState<boolean>(false);
  const [syncing, setSyncing] = useState<boolean>(false);
  const [syncResult, setSyncResult] = useState<ShopifySyncResponse | null>(null);
  const [approvedChangesets, setApprovedChangesets] = useState<ApprovedChangesetItem[]>([]);
  const [publishJobs, setPublishJobs] = useState<PublishJobResponse[]>([]);
  const [publishingId, setPublishingId] = useState<string | null>(null);
  const [lastConflictError, setLastConflictError] = useState<string | null>(null);

  const loadData = async () => {
    try {
      const [s, cs, jobs] = await Promise.all([
        fetchShopifyStatus(),
        fetchChangesets("PENDING_EXPORT"),
        fetchPublishJobs(),
      ]);
      if (s) {
        setStatus(s);
        if (s.external_store_id) {
          setShopDomainInput(s.external_store_id);
        }
      }
      setApprovedChangesets(cs || []);
      setPublishJobs(jobs || []);
    } catch (e) {
      // offline / api error handle
    }
  };

  useEffect(() => {
    loadData();
  }, []);

  const handleConnect = async () => {
    if (!shopDomainInput.trim()) return;
    setConnecting(true);
    setLastConflictError(null);
    try {
      await connectShopifyStore(shopDomainInput.trim());
      await loadData();
    } catch (err: any) {
      alert(`Connection failed: ${err.message}`);
    } finally {
      setConnecting(false);
    }
  };

  const handleSync = async () => {
    setSyncing(true);
    setSyncResult(null);
    setLastConflictError(null);
    try {
      const res = await syncShopifyCatalog(status?.external_store_id, 50);
      setSyncResult(res);
      await loadData();
      if (onSyncComplete) onSyncComplete();
    } catch (err: any) {
      alert(`Sync failed: ${err.message}`);
    } finally {
      setSyncing(false);
    }
  };

  const handlePublish = async (csId: string) => {
    setPublishingId(csId);
    setLastConflictError(null);
    try {
      const job = await publishChangesetToShopify(csId, status?.store_id);
      if (job.status === "FAILED") {
        setLastConflictError(job.error_message || "Preflight check failed: store product was modified.");
      }
      await loadData();
    } catch (err: any) {
      setLastConflictError(err.message || "Publishing failed");
    } finally {
      setPublishingId(null);
    }
  };

  return (
    <div className="bg-white dark:bg-slate-900/60 border border-slate-200 dark:border-slate-800 rounded-xl p-5 shadow-sm space-y-6 transition-colors">
      {/* Top Banner: Connection & Store Status */}
      <div className="flex flex-col md:flex-row md:items-center justify-between gap-4 border-b border-slate-200 dark:border-slate-800 pb-4">
        <div className="flex items-center space-x-3">
          <div className="p-2.5 rounded-lg bg-emerald-50 dark:bg-emerald-500/10 border border-emerald-200 dark:border-emerald-500/20 text-emerald-600 dark:text-emerald-400">
            <Store className="w-5 h-5" />
          </div>
          <div>
            <div className="flex items-center space-x-2">
              <h2 className="text-sm font-bold text-slate-900 dark:text-white">Shopify Store Integration</h2>
              <span className="text-[10px] px-2 py-0.5 rounded font-medium bg-emerald-50 dark:bg-emerald-500/10 text-emerald-700 dark:text-emerald-400 border border-emerald-200 dark:border-emerald-500/20">
                Connected
              </span>
            </div>
            <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
              Sync products from your Shopify catalog and publish approved improvements with safe version verification.
            </p>
          </div>
        </div>

        {/* Store Domain & Reconnect */}
        <div className="flex items-center space-x-2">
          <input
            type="text"
            value={shopDomainInput}
            onChange={(e) => setShopDomainInput(e.target.value)}
            placeholder="store.myshopify.com"
            className="text-xs text-slate-900 dark:text-slate-200 bg-slate-50 dark:bg-slate-950 px-3 py-1.5 rounded-lg border border-slate-300 dark:border-slate-800 focus:outline-none focus:border-emerald-500 font-mono w-56"
          />
          <button
            onClick={handleConnect}
            disabled={connecting}
            className="px-3 py-1.5 rounded-lg bg-slate-100 hover:bg-slate-200 dark:bg-slate-800 dark:hover:bg-slate-700 text-slate-700 dark:text-slate-200 text-xs font-semibold border border-slate-200 dark:border-slate-700 transition-all flex items-center space-x-1"
          >
            {connecting ? <RefreshCw className="w-3.5 h-3.5 animate-spin" /> : <span>Connect</span>}
          </button>
        </div>
      </div>

      {/* Metric Cards Row */}
      <div className="grid grid-cols-1 sm:grid-cols-3 gap-4">
        {/* Status Pill */}
        <div className="p-3.5 rounded-xl bg-slate-50 dark:bg-slate-950 border border-slate-200 dark:border-slate-800 space-y-1">
          <div className="text-[11px] uppercase tracking-wider text-slate-500 dark:text-slate-400 font-semibold">
            Store Status
          </div>
          <div className="flex items-center space-x-2 pt-0.5">
            <span className="w-2 h-2 rounded-full bg-emerald-500 animate-pulse" />
            <span className="text-xs font-semibold text-emerald-700 dark:text-emerald-300">
              {status?.is_connected ? "Connected & Active" : "Disconnected"}
            </span>
          </div>
          <div className="text-[10px] text-slate-500 dark:text-slate-400 truncate">
            Store: {status?.external_store_id || "None"}
          </div>
        </div>

        {/* Total Synced */}
        <div className="p-3.5 rounded-xl bg-slate-50 dark:bg-slate-950 border border-slate-200 dark:border-slate-800 space-y-1">
          <div className="text-[11px] uppercase tracking-wider text-slate-500 dark:text-slate-400 font-semibold">
            Products Synced
          </div>
          <div className="text-xl font-bold font-mono text-slate-900 dark:text-white pt-0.5">
            {status?.total_products ?? 0}
          </div>
          <div className="text-[10px] text-slate-500 dark:text-slate-400 truncate">
            Last sync status: <span className="font-medium text-emerald-600 dark:text-emerald-400">Up to date</span>
          </div>
        </div>

        {/* Sync Trigger Card */}
        <div className="p-3.5 rounded-xl bg-slate-50 dark:bg-slate-950 border border-slate-200 dark:border-slate-800 flex flex-col justify-between">
          <div className="text-[11px] uppercase tracking-wider text-slate-500 dark:text-slate-400 font-semibold">
            Catalog Sync
          </div>
          <button
            onClick={handleSync}
            disabled={syncing}
            className="mt-2 w-full py-1.5 px-3 rounded-lg bg-emerald-600 hover:bg-emerald-500 disabled:opacity-50 text-white text-xs font-semibold flex items-center justify-center space-x-1.5 shadow-sm transition-all"
          >
            {syncing ? <RefreshCw className="w-3.5 h-3.5 animate-spin" /> : <RefreshCw className="w-3.5 h-3.5" />}
            <span>{syncing ? "Syncing Store Products..." : "Sync Store Catalog"}</span>
          </button>
        </div>
      </div>

      {/* Sync Result Feedback Toast */}
      {syncResult && (
        <div className="p-3 rounded-xl bg-emerald-50 dark:bg-emerald-500/10 border border-emerald-200 dark:border-emerald-500/20 text-xs text-emerald-800 dark:text-emerald-300 flex items-center justify-between">
          <div className="flex items-center space-x-2">
            <CheckCircle2 className="w-4 h-4 text-emerald-600 dark:text-emerald-400 shrink-0" />
            <span>{syncResult.message}</span>
          </div>
          <div className="flex items-center space-x-3 text-[11px] text-emerald-700 dark:text-emerald-400 font-medium">
            <span>+{syncResult.new_products} new</span>
            <span>~{syncResult.updated_products} updated</span>
            <span>={syncResult.skipped_unchanged} unchanged</span>
          </div>
        </div>
      )}

      {/* Conflict Error Banner */}
      {lastConflictError && (
        <div className="p-3.5 rounded-xl bg-rose-50 dark:bg-rose-500/10 border border-rose-200 dark:border-rose-500/30 text-xs text-rose-800 dark:text-rose-300 space-y-1">
          <div className="flex items-center space-x-2 font-semibold">
            <AlertTriangle className="w-4 h-4 text-rose-600 dark:text-rose-400 shrink-0" />
            <span>Product Modified Externally</span>
          </div>
          <p className="text-[11px] text-rose-700 dark:text-rose-200 leading-relaxed pl-6">
            {lastConflictError}
          </p>
        </div>
      )}

      {/* Ready to Publish Section */}
      <div className="space-y-3 pt-2 border-t border-slate-200 dark:border-slate-800">
        <div className="flex items-center justify-between">
          <div>
            <h3 className="text-xs font-bold uppercase tracking-wider text-slate-800 dark:text-slate-300 flex items-center space-x-1.5">
              <ShieldCheck className="w-4 h-4 text-emerald-600 dark:text-emerald-400" />
              <span>Ready to Publish (Approved Updates)</span>
            </h3>
            <p className="text-[11px] text-slate-500 dark:text-slate-400 mt-0.5">
              Only publishes fields you personally reviewed and approved. Product changes are verified before writing.
            </p>
          </div>
          <button
            onClick={loadData}
            className="text-xs text-slate-500 hover:text-slate-900 dark:text-slate-400 dark:hover:text-slate-200 flex items-center space-x-1"
          >
            <RefreshCw className="w-3 h-3" />
            <span>Refresh</span>
          </button>
        </div>

        {approvedChangesets.length === 0 ? (
          <div className="p-4 rounded-xl bg-slate-50 dark:bg-slate-950 border border-slate-200 dark:border-slate-800/80 text-center text-xs text-slate-500 dark:text-slate-400">
            No approved updates currently waiting to publish. Go to &apos;Review & Approve&apos; to sign off on suggestions.
          </div>
        ) : (
          <div className="space-y-2">
            {approvedChangesets.slice(0, 5).map((cs) => {
              const patchKeys = Object.keys(cs.applied_patch || {});
              const isPublishing = publishingId === cs.id;

              return (
                <div
                  key={cs.id}
                  className="p-3.5 rounded-xl bg-slate-50 dark:bg-slate-950 border border-slate-200 dark:border-slate-800 flex flex-col sm:flex-row sm:items-center justify-between gap-3"
                >
                  <div className="space-y-1">
                    <div className="flex items-center space-x-2">
                      <span className="text-xs font-mono font-bold text-slate-900 dark:text-white">
                        SKU: {cs.sku}
                      </span>
                      <span className="text-[10px] px-2 py-0.5 rounded font-medium bg-emerald-50 dark:bg-emerald-500/10 text-emerald-700 dark:text-emerald-400 border border-emerald-200 dark:border-emerald-500/20">
                        Ready to Push
                      </span>
                    </div>

                    <div className="text-xs text-slate-700 dark:text-slate-300">
                      Approved Fields:{" "}
                      <span className="font-medium text-emerald-700 dark:text-emerald-400">
                        {patchKeys.join(", ") || "None"}
                      </span>
                    </div>

                    {cs.applied_patch?.title && (
                      <div className="text-[11px] text-slate-500 dark:text-slate-400 truncate max-w-md">
                        Title: &ldquo;{cs.applied_patch.title}&rdquo;
                      </div>
                    )}
                  </div>

                  <button
                    onClick={() => handlePublish(cs.id)}
                    disabled={isPublishing}
                    className="px-3.5 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 disabled:opacity-50 text-white text-xs font-semibold flex items-center space-x-1.5 shadow-sm transition-all shrink-0"
                  >
                    {isPublishing ? (
                      <RefreshCw className="w-3.5 h-3.5 animate-spin" />
                    ) : (
                      <Send className="w-3.5 h-3.5" />
                    )}
                    <span>{isPublishing ? "Publishing..." : "Publish to Shopify"}</span>
                  </button>
                </div>
              );
            })}
          </div>
        )}
      </div>

      {/* Publish Activity Table */}
      <div className="space-y-3 pt-2 border-t border-slate-200 dark:border-slate-800">
        <h3 className="text-xs font-bold uppercase tracking-wider text-slate-800 dark:text-slate-300 flex items-center space-x-1.5">
          <History className="w-4 h-4 text-emerald-600 dark:text-emerald-400" />
          <span>Recent Publishing Activity</span>
        </h3>

        {publishJobs.length === 0 ? (
          <div className="p-3 text-center text-xs text-slate-500 dark:text-slate-400 bg-slate-50 dark:bg-slate-950 rounded-xl border border-slate-200 dark:border-slate-800">
            No updates published to Shopify yet.
          </div>
        ) : (
          <div className="overflow-x-auto rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-950">
            <table className="w-full text-left text-xs">
              <thead className="bg-slate-100 dark:bg-slate-900/60 text-slate-600 dark:text-slate-400 text-[11px] uppercase tracking-wider border-b border-slate-200 dark:border-slate-800">
                <tr>
                  <th className="p-2.5">Update ID</th>
                  <th className="p-2.5">Status</th>
                  <th className="p-2.5">Store Check</th>
                  <th className="p-2.5">Verified on Store</th>
                  <th className="p-2.5">Updated Fields</th>
                  <th className="p-2.5">Completed</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-200 dark:divide-slate-800/60 text-[11px]">
                {publishJobs.slice(0, 5).map((job) => {
                  const isSuccess = job.status === "SUCCEEDED";
                  const isFailed = job.status === "FAILED";

                  return (
                    <tr key={job.id} className="hover:bg-slate-100/50 dark:hover:bg-slate-900/40">
                      <td className="p-2.5 font-mono text-slate-600 dark:text-slate-300">{job.id.substring(0, 8)}...</td>
                      <td className="p-2.5">
                        <span
                          className={`px-2 py-0.5 rounded font-semibold text-[10px] ${
                            isSuccess
                              ? "bg-emerald-50 dark:bg-emerald-500/20 text-emerald-700 dark:text-emerald-400 border border-emerald-200 dark:border-emerald-500/30"
                              : isFailed
                              ? "bg-rose-50 dark:bg-rose-500/20 text-rose-700 dark:text-rose-400 border border-rose-200 dark:border-rose-500/30"
                              : "bg-amber-50 dark:bg-amber-500/20 text-amber-700 dark:text-amber-400 border border-amber-200 dark:border-amber-500/30"
                          }`}
                        >
                          {job.status}
                        </span>
                      </td>
                      <td className="p-2.5">
                        {job.preflight_passed ? (
                          <span className="text-emerald-600 dark:text-emerald-400 font-medium flex items-center space-x-1">
                            <Check className="w-3 h-3" />
                            <span>Passed</span>
                          </span>
                        ) : (
                          <span className="text-rose-600 dark:text-rose-400 font-medium flex items-center space-x-1">
                            <XCircle className="w-3 h-3" />
                            <span>Failed</span>
                          </span>
                        )}
                      </td>
                      <td className="p-2.5">
                        {job.verified_live ? (
                          <span className="text-emerald-600 dark:text-emerald-400 font-medium">Verified</span>
                        ) : (
                          <span className="text-slate-400">Pending</span>
                        )}
                      </td>
                      <td className="p-2.5 text-slate-700 dark:text-slate-300">
                        {job.published_fields?.join(", ") || "-"}
                      </td>
                      <td className="p-2.5 text-slate-500 dark:text-slate-400">
                        {job.completed_at
                          ? new Date(job.completed_at).toLocaleTimeString()
                          : "-"}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}
