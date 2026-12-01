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
  ExternalLink,
  PackageCheck,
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

function openShopifyAuthorization(url: string) {
  if (!url) return;
  const opened = window.open(url, "_blank", "noopener,noreferrer");
  if (!opened) {
    // Popup blocked — fall back to same-tab navigation
    window.location.assign(url);
  }
}

interface ShopifyConnectCardProps {
  onSyncComplete?: () => void;
}

export default function ShopifyConnectCard({ onSyncComplete }: ShopifyConnectCardProps) {
  const [status, setStatus] = useState<ShopifyStoreStatusResponse | null>(null);
  const [shopDomainInput, setShopDomainInput] = useState<string>("");
  const [adminTokenInput, setAdminTokenInput] = useState<string>("");
  const [connecting, setConnecting] = useState<boolean>(false);
  const [syncing, setSyncing] = useState<boolean>(false);
  const [syncResult, setSyncResult] = useState<ShopifySyncResponse | null>(null);
  const [approvedChangesets, setApprovedChangesets] = useState<ApprovedChangesetItem[]>([]);
  const [publishJobs, setPublishJobs] = useState<PublishJobResponse[]>([]);
  const [publishingId, setPublishingId] = useState<string | null>(null);
  const [lastConflictError, setLastConflictError] = useState<string | null>(null);
  const [oauthHint, setOauthHint] = useState<string | null>(null);
  const [loadError, setLoadError] = useState<string | null>(null);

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
      } else {
        setStatus(null);
      }
      setApprovedChangesets(cs || []);
      setPublishJobs(jobs || []);
      setLoadError(null);
    } catch (e: any) {
      // 404 = not connected is an honest empty state after SW-009
      const msg = e?.message || "Failed to load Shopify connection status";
      if (String(msg).toLowerCase().includes("no shopify store")) {
        setStatus(null);
        setLoadError(null);
      } else {
        setLoadError(msg);
      }
    }
  };

  useEffect(() => {
    loadData();
  }, []);

  const handleConnect = async () => {
    if (!shopDomainInput.trim()) return;
    setConnecting(true);
    setLastConflictError(null);
    setOauthHint(null);
    try {
      const token = adminTokenInput.trim() || undefined;
      const res = await connectShopifyStore(shopDomainInput.trim(), token);
      await loadData();
      if (res.is_connected) {
        setAdminTokenInput("");
        setOauthHint(res.mock_mode ? "Connected in local sandbox (mock Shopify)." : "Store connected.");
      } else if (res.authorization_url) {
        setOauthHint("Opening Shopify to authorize ShelfWise. Complete consent, then return here and refresh.");
        openShopifyAuthorization(res.authorization_url);
      }
    } catch (err: any) {
      alert(`Store connection failed: ${err.message}`);
    } finally {
      setConnecting(false);
    }
  };

  const handleSync = async () => {
    if (!status?.store_id) {
      alert("Connect a Shopify store first, then sync.");
      return;
    }
    setSyncing(true);
    setSyncResult(null);
    setLastConflictError(null);
    try {
      // Must pass ShelfWise store UUID — never the myshopify.com domain
      const res = await syncShopifyCatalog(status.store_id, 50);
      setSyncResult(res);
      await loadData();
      if (onSyncComplete) onSyncComplete();
    } catch (err: any) {
      alert(`Catalog sync failed: ${err.message}`);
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
        setLastConflictError(
          job.error_message ||
            "Safety check notice: This product was modified in Shopify since the last scan. Run 'Sync Store Catalog' to get the latest version before publishing."
        );
      }
      await loadData();
    } catch (err: any) {
      setLastConflictError(err.message || "Publishing to Shopify failed");
    } finally {
      setPublishingId(null);
    }
  };

  const isConnected = Boolean(status?.is_connected);

  return (
    <div className="bg-white dark:bg-slate-900/60 border border-slate-200 dark:border-slate-800 rounded-xl p-4 sm:p-6 shadow-sm space-y-6 transition-colors">
      {loadError && (
        <div className="p-3 rounded-lg bg-rose-50 dark:bg-rose-500/10 border border-rose-200 dark:border-rose-500/20 text-xs text-rose-700 dark:text-rose-300">
          {loadError}
        </div>
      )}
      {/* 1. Header Banner & Store Connection Controls */}
      <div className="flex flex-col lg:flex-row lg:items-center justify-between gap-4 border-b border-slate-200 dark:border-slate-800 pb-5">
        <div className="flex items-center space-x-3">
          <div className="p-3 rounded-xl bg-emerald-50 dark:bg-emerald-500/10 border border-emerald-200 dark:border-emerald-500/20 text-emerald-600 dark:text-emerald-400 shrink-0">
            <Store className="w-6 h-6" />
          </div>
          <div>
            <div className="flex items-center space-x-2">
              <h2 className="text-base sm:text-lg font-bold text-slate-900 dark:text-white tracking-tight">
                Shopify Store Sync Hub
              </h2>
              <span
                className={`text-[11px] px-2.5 py-0.5 rounded-full font-semibold border ${
                  isConnected
                    ? "bg-emerald-50 dark:bg-emerald-500/10 text-emerald-700 dark:text-emerald-400 border-emerald-200 dark:border-emerald-500/20"
                    : "bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-400 border-slate-200 dark:border-slate-700"
                }`}
              >
                {isConnected ? "Connected & Active" : "Disconnected"}
              </span>
            </div>
            <p className="text-xs text-slate-500 dark:text-slate-400 mt-1 max-w-xl leading-relaxed">
              Synchronize your Shopify catalog listings and publish approved enhancements with automated store safety verification.
            </p>
          </div>
        </div>

        {/* Store Domain Connection Form */}
        <div className="flex flex-col items-stretch sm:items-end gap-2 self-start lg:self-auto w-full sm:w-auto">
          <div className="flex items-center space-x-2">
            <input
              type="text"
              value={shopDomainInput}
              onChange={(e) => setShopDomainInput(e.target.value)}
              placeholder="store.myshopify.com"
              className="text-xs text-slate-900 dark:text-slate-200 bg-slate-50 dark:bg-slate-950 px-3 py-2 rounded-lg border border-slate-300 dark:border-slate-800 focus:outline-none focus:border-emerald-500 font-mono w-56 sm:w-64"
            />
            <button
              onClick={handleConnect}
              disabled={connecting}
              className="px-3.5 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-500 disabled:opacity-50 text-white text-xs font-semibold shadow-sm transition-all flex items-center space-x-1.5"
            >
              {connecting ? (
                <RefreshCw className="w-3.5 h-3.5 animate-spin" />
              ) : (
                <Store className="w-3.5 h-3.5" />
              )}
              <span>{connecting ? "Connecting..." : "Connect"}</span>
            </button>
          </div>
          <input
            type="password"
            value={adminTokenInput}
            onChange={(e) => setAdminTokenInput(e.target.value)}
            placeholder="Optional Admin API token (shpat_…)"
            className="text-xs text-slate-900 dark:text-slate-200 bg-slate-50 dark:bg-slate-950 px-3 py-2 rounded-lg border border-slate-300 dark:border-slate-800 focus:outline-none focus:border-emerald-500 font-mono w-full sm:w-[22rem]"
            autoComplete="off"
          />
          {oauthHint && (
            <p className="text-[11px] text-emerald-700 dark:text-emerald-400 max-w-sm text-right flex items-start gap-1">
              <ExternalLink className="w-3 h-3 mt-0.5 shrink-0" />
              <span>{oauthHint}</span>
            </p>
          )}
        </div>
      </div>

      {/* 2. Three-Step Lifecycle Stepper */}
      <div className="grid grid-cols-1 md:grid-cols-3 gap-3">
        {/* Step 1: Connect Store */}
        <div className="p-4 rounded-xl bg-slate-50/80 dark:bg-slate-950/60 border border-slate-200 dark:border-slate-800 space-y-1.5">
          <div className="flex items-center justify-between">
            <span className="text-[10px] font-bold uppercase tracking-wider text-emerald-600 dark:text-emerald-400">
              Step 1: Connect
            </span>
            <CheckCircle2 className="w-4 h-4 text-emerald-600 dark:text-emerald-400" />
          </div>
          <div className="text-sm font-semibold text-slate-800 dark:text-slate-200">
            Store Linked
          </div>
          <p className="text-[11px] text-slate-500 dark:text-slate-400 truncate">
            {status?.external_store_id || "demo-acme-pilot.myshopify.com"}
          </p>
        </div>

        {/* Step 2: Catalog Sync */}
        <div className="p-4 rounded-xl bg-slate-50/80 dark:bg-slate-950/60 border border-slate-200 dark:border-slate-800 space-y-1.5">
          <div className="flex items-center justify-between">
            <span className="text-[10px] font-bold uppercase tracking-wider text-emerald-600 dark:text-emerald-400">
              Step 2: Sync Products
            </span>
            <PackageCheck className="w-4 h-4 text-emerald-600 dark:text-emerald-400" />
          </div>
          <div className="text-sm font-semibold text-slate-800 dark:text-slate-200">
            {status?.total_products ?? 0} Products Synced
          </div>
          <p className="text-[11px] text-slate-500 dark:text-slate-400">
            Catalog is scanned and ready for AI optimization
          </p>
        </div>

        {/* Step 3: Publish Updates */}
        <div className="p-4 rounded-xl bg-slate-50/80 dark:bg-slate-950/60 border border-slate-200 dark:border-slate-800 space-y-1.5">
          <div className="flex items-center justify-between">
            <span className="text-[10px] font-bold uppercase tracking-wider text-emerald-600 dark:text-emerald-400">
              Step 3: Publish
            </span>
            <Send className="w-4 h-4 text-emerald-600 dark:text-emerald-400" />
          </div>
          <div className="text-sm font-semibold text-slate-800 dark:text-slate-200">
            {approvedChangesets.length} Approved Updates
          </div>
          <p className="text-[11px] text-slate-500 dark:text-slate-400">
            Ready to push verified improvements to store
          </p>
        </div>
      </div>

      {/* 3. Catalog Sync Trigger Bar */}
      <div className="p-4 rounded-xl bg-slate-50 dark:bg-slate-950 border border-slate-200 dark:border-slate-800 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
        <div>
          <span className="text-xs font-semibold text-slate-800 dark:text-slate-200 block">
            Sync Products from Shopify
          </span>
          <p className="text-[11px] text-slate-500 dark:text-slate-400">
            Fetches current listings, titles, specifications, and images directly from your store.
          </p>
        </div>

        <button
          onClick={handleSync}
          disabled={syncing}
          className="px-4 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-500 disabled:opacity-50 text-white text-xs font-semibold flex items-center justify-center space-x-1.5 shadow-sm transition-all shrink-0"
        >
          <RefreshCw className={`w-3.5 h-3.5 ${syncing ? "animate-spin" : ""}`} />
          <span>{syncing ? "Syncing Store Products..." : "Sync Store Catalog"}</span>
        </button>
      </div>

      {/* Sync Result Feedback Toast */}
      {syncResult && (
        <div className="p-3.5 rounded-xl bg-emerald-50 dark:bg-emerald-500/10 border border-emerald-200 dark:border-emerald-500/20 text-xs text-emerald-900 dark:text-emerald-300 flex flex-col sm:flex-row sm:items-center justify-between gap-2 animate-in fade-in duration-200">
          <div className="flex items-center space-x-2">
            <CheckCircle2 className="w-4 h-4 text-emerald-600 dark:text-emerald-400 shrink-0" />
            <span className="font-semibold">{syncResult.message}</span>
          </div>
          <div className="flex flex-wrap items-center gap-2 text-[11px] font-medium self-end sm:self-auto">
            <span className="px-2 py-0.5 rounded bg-emerald-100 dark:bg-emerald-500/20 text-emerald-800 dark:text-emerald-300 font-mono">
              +{syncResult.new_products ?? 0} New
            </span>
            <span className="px-2 py-0.5 rounded bg-blue-100 dark:bg-blue-500/20 text-blue-800 dark:text-blue-300 font-mono">
              ~{syncResult.updated_products ?? 0} Updated
            </span>
            <span className="px-2 py-0.5 rounded bg-slate-200 dark:bg-slate-800 text-slate-700 dark:text-slate-300 font-mono">
              ={syncResult.skipped_unchanged ?? 0} Unchanged
            </span>
            {(syncResult.skipped_quota ?? 0) > 0 && (
              <span className="px-2 py-0.5 rounded bg-amber-100 dark:bg-amber-500/20 text-amber-800 dark:text-amber-300 font-mono">
                !{syncResult.skipped_quota} Quota skipped
              </span>
            )}
          </div>
        </div>
      )}

      {/* Conflict Error Notice */}
      {lastConflictError && (
        <div className="p-4 rounded-xl bg-rose-50 dark:bg-rose-500/10 border border-rose-200 dark:border-rose-500/30 text-xs text-rose-900 dark:text-rose-300 space-y-1.5 animate-in fade-in duration-200">
          <div className="flex items-center space-x-2 font-bold text-rose-800 dark:text-rose-200">
            <AlertTriangle className="w-4 h-4 text-rose-600 dark:text-rose-400 shrink-0" />
            <span>Store Modification Detected</span>
          </div>
          <p className="text-[11px] text-rose-700 dark:text-rose-300 leading-relaxed pl-6">
            {lastConflictError}
          </p>
        </div>
      )}

      {/* 4. Ready to Publish Section */}
      <div className="space-y-3 pt-2 border-t border-slate-200 dark:border-slate-800">
        <div className="flex items-center justify-between">
          <div>
            <h3 className="text-xs font-bold uppercase tracking-wider text-slate-800 dark:text-slate-300 flex items-center space-x-1.5">
              <ShieldCheck className="w-4 h-4 text-emerald-600 dark:text-emerald-400" />
              <span>Ready to Publish (Approved Updates)</span>
            </h3>
            <p className="text-[11px] text-slate-500 dark:text-slate-400 mt-0.5">
              Only updates you personally approved will be pushed. Live product versions are verified before writing.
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
          <div className="p-6 rounded-xl bg-slate-50/70 dark:bg-slate-950/40 border border-slate-200 dark:border-slate-800 text-center text-xs text-slate-500 dark:text-slate-400 space-y-1">
            <p className="font-semibold text-slate-700 dark:text-slate-300">
              No approved updates currently waiting to publish
            </p>
            <p className="text-[11px]">
              Go to &apos;Review & Approve&apos; to sign off on AI improvements.
            </p>
          </div>
        ) : (
          <div className="space-y-2.5">
            {approvedChangesets.map((cs) => {
              const patchKeys = Object.keys(cs.applied_patch || {});
              const isPublishing = publishingId === cs.id;

              return (
                <div
                  key={cs.id}
                  className="p-4 rounded-xl bg-slate-50/90 dark:bg-slate-950/70 border border-slate-200 dark:border-slate-800 flex flex-col sm:flex-row sm:items-center justify-between gap-3 hover:border-slate-300 dark:hover:border-slate-700 transition-all"
                >
                  <div className="space-y-1.5">
                    <div className="flex items-center space-x-2">
                      <span className="text-xs font-mono font-bold px-2 py-0.5 rounded bg-slate-100 dark:bg-slate-800 text-slate-900 dark:text-white border border-slate-200 dark:border-slate-700">
                        {cs.sku}
                      </span>
                      <span className="text-[10px] px-2 py-0.5 rounded-full font-semibold bg-emerald-50 dark:bg-emerald-500/10 text-emerald-700 dark:text-emerald-400 border border-emerald-200 dark:border-emerald-500/20">
                        Ready to Publish
                      </span>
                    </div>

                    <div className="text-xs text-slate-700 dark:text-slate-300">
                      Approved Fields:{" "}
                      <span className="font-semibold text-emerald-700 dark:text-emerald-400">
                        {patchKeys.join(", ") || "None"}
                      </span>
                    </div>

                    {typeof cs.applied_patch?.title === "string" && (
                      <div className="text-[11px] text-slate-500 dark:text-slate-400 truncate max-w-lg">
                        Suggested Title: &ldquo;{cs.applied_patch.title}&rdquo;
                      </div>
                    )}
                  </div>

                  <button
                    onClick={() => handlePublish(cs.id)}
                    disabled={isPublishing}
                    className="px-4 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-500 disabled:opacity-50 text-white text-xs font-semibold flex items-center justify-center space-x-1.5 shadow-sm transition-all shrink-0 self-end sm:self-auto"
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

      {/* 5. Live Publish Activity Log */}
      <div className="space-y-3 pt-2 border-t border-slate-200 dark:border-slate-800">
        <h3 className="text-xs font-bold uppercase tracking-wider text-slate-800 dark:text-slate-300 flex items-center space-x-1.5">
          <History className="w-4 h-4 text-emerald-600 dark:text-emerald-400" />
          <span>Publishing History & Store Verification</span>
        </h3>

        {publishJobs.length === 0 ? (
          <div className="p-4 text-center text-xs text-slate-500 dark:text-slate-400 bg-slate-50/50 dark:bg-slate-950/30 rounded-xl border border-slate-200 dark:border-slate-800">
            No updates published to Shopify yet.
          </div>
        ) : (
          <div className="overflow-x-auto rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-50/50 dark:bg-slate-950/40">
            <table className="w-full text-left text-xs">
              <thead className="bg-slate-100 dark:bg-slate-900/60 text-slate-600 dark:text-slate-400 text-[11px] uppercase tracking-wider border-b border-slate-200 dark:border-slate-800">
                <tr>
                  <th className="p-3">Update ID</th>
                  <th className="p-3">Status</th>
                  <th className="p-3">Store Safety Check</th>
                  <th className="p-3">Live Verified</th>
                  <th className="p-3">Updated Fields</th>
                  <th className="p-3">Completed At</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-200 dark:divide-slate-800/60 text-[11px]">
                {publishJobs.map((job) => {
                  const isSuccess = job.status === "SUCCEEDED";
                  const isFailed = job.status === "FAILED";

                  return (
                    <tr key={job.id} className="hover:bg-slate-100/50 dark:hover:bg-slate-900/40">
                      <td className="p-3 font-mono text-slate-600 dark:text-slate-300 font-semibold">
                        {job.id.substring(0, 8)}...
                      </td>
                      <td className="p-3">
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
                      <td className="p-3">
                        {job.preflight_passed ? (
                          <span className="text-emerald-600 dark:text-emerald-400 font-medium flex items-center space-x-1">
                            <Check className="w-3 h-3" />
                            <span>Passed ✓</span>
                          </span>
                        ) : (
                          <span className="text-rose-600 dark:text-rose-400 font-medium flex items-center space-x-1">
                            <XCircle className="w-3 h-3" />
                            <span>Failed</span>
                          </span>
                        )}
                      </td>
                      <td className="p-3">
                        {job.verified_live ? (
                          <span className="text-emerald-600 dark:text-emerald-400 font-medium flex items-center space-x-1">
                            <CheckCircle2 className="w-3 h-3" />
                            <span>Verified on Store</span>
                          </span>
                        ) : (
                          <span className="text-slate-400">Pending Check</span>
                        )}
                      </td>
                      <td className="p-3 text-slate-700 dark:text-slate-300 font-medium">
                        {job.published_fields?.join(", ") || "-"}
                      </td>
                      <td className="p-3 text-slate-500 dark:text-slate-400">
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
