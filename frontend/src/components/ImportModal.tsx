"use client";

import React, { useState, useEffect, useRef } from "react";
import {
  X,
  UploadCloud,
  Globe,
  Layers,
  FileSpreadsheet,
  CheckCircle2,
  XCircle,
  AlertTriangle,
  Clock,
  RefreshCw,
  ExternalLink,
  Copy,
  Check,
  Sparkles,
  ShieldCheck,
  ShieldAlert,
  ArrowRight,
  Link2,
} from "lucide-react";
import {
  createUrlImport,
  fetchUrlImportStatus,
  uploadCatalogFile,
  seedBlueprintCatalog,
  URLImportJobStatus,
  URLImportItemStatus,
} from "@/lib/api";

import WebsiteDiscoveryPanel from "./WebsiteDiscoveryPanel";

export type ImportTabMode = "CSV_EXCEL" | "PRODUCT_URL" | "BULK_URL" | "WEBSITE";

interface ImportModalProps {
  isOpen?: boolean;
  onClose?: () => void;
  isEmbedded?: boolean;
  onImportComplete?: () => void;
  onNavigateTab?: (tab: string) => void;
}

// Preset verified live merchant URLs for rapid testing and handover demonstrations
const SAMPLE_SINGLE_URLS = [
  "https://www.sparkfun.com/products/15123",
  "https://www.adafruit.com/product/4333",
  "https://books.toscrape.com/catalogue/a-light-in-the-attic_1000/index.html",
];

const SAMPLE_BULK_URLS = [
  "https://www.sparkfun.com/products/15123",
  "https://www.adafruit.com/product/4333",
  "https://books.toscrape.com/catalogue/a-light-in-the-attic_1000/index.html",
  "https://books.toscrape.com/catalogue/tipping-the-velvet_999/index.html",
  "https://books.toscrape.com/catalogue/soumission_998/index.html",
];

export default function ImportModal({
  isOpen = true,
  onClose,
  isEmbedded = false,
  onImportComplete,
  onNavigateTab,
}: ImportModalProps) {
  const [activeTab, setActiveTab] = useState<ImportTabMode>("PRODUCT_URL");

  // Single URL form state
  const [singleUrl, setSingleUrl] = useState<string>("");
  const [singleUrlError, setSingleUrlError] = useState<string | null>(null);

  // Bulk URLs form state
  const [bulkText, setBulkText] = useState<string>("");
  const [parsedBulkUrls, setParsedBulkUrls] = useState<string[]>([]);
  const [bulkError, setBulkError] = useState<string | null>(null);

  // CSV file state
  const fileInputRef = useRef<HTMLInputElement>(null);
  const [csvFile, setCsvFile] = useState<File | null>(null);
  const [csvUploadStatus, setCsvUploadStatus] = useState<string | null>(null);

  // Common options
  const [runAuditAfterImport, setRunAuditAfterImport] = useState<boolean>(true);
  const [isSubmitting, setIsSubmitting] = useState<boolean>(false);

  // Active Job & Live Progress Ledger state
  const [pollError, setPollError] = useState<string | null>(null);
  const [activeJobId, setActiveJobId] = useState<string | null>(null);
  const [jobStatus, setJobStatus] = useState<URLImportJobStatus | null>(null);
  const [copiedUrl, setCopiedUrl] = useState<string | null>(null);
  const [selectedErrorItem, setSelectedErrorItem] = useState<URLImportItemStatus | null>(null);

  // Validate Single URL on change
  useEffect(() => {
    if (!singleUrl.trim()) {
      setSingleUrlError(null);
      return;
    }
    const val = singleUrl.trim();
    if (!val.startsWith("http://") && !val.startsWith("https://")) {
      setSingleUrlError("URL must begin with http:// or https://");
      return;
    }
    try {
      const parsed = new URL(val);
      const host = parsed.hostname.toLowerCase();
      if (
        host === "localhost" ||
        host === "127.0.0.1" ||
        host === "169.254.169.254" ||
        host.startsWith("10.") ||
        host.startsWith("192.168.")
      ) {
        setSingleUrlError("SSRF Guard: Private, internal or metadata addresses are rejected.");
        return;
      }
      setSingleUrlError(null);
    } catch {
      setSingleUrlError("Invalid URL format");
    }
  }, [singleUrl]);

  // Parse Bulk URLs textarea
  useEffect(() => {
    const lines = bulkText
      .split("\n")
      .map((l) => l.trim())
      .filter((l) => l.length > 0);

    const validUrls = lines.filter(
      (l) => l.startsWith("http://") || l.startsWith("https://")
    );
    setParsedBulkUrls(validUrls);

    if (lines.length > 20) {
      setBulkError("Maximum 20 URLs allowed per batch. Please trim your list.");
    } else if (lines.length > 0 && validUrls.length < lines.length) {
      const diff = lines.length - validUrls.length;
      setBulkError(`${diff} line(s) ignored because they do not start with http:// or https://`);
    } else {
      setBulkError(null);
    }
  }, [bulkText]);

  // Polling mechanism for Live Batch Progress Ledger
  useEffect(() => {
    if (!activeJobId) return;

    let isMounted = true;
    let inFlight = false; // stale-response / overlap guard
    const interval = setInterval(async () => {
      if (inFlight) return;
      inFlight = true;
      try {
        const status = await fetchUrlImportStatus(activeJobId);
        if (!isMounted) return;
        setPollError(null);
        setJobStatus(status);

        // Check terminal state
        if (
          status.status === "COMPLETED" ||
          status.status === "PARTIAL_SUCCESS" ||
          status.status === "FAILED"
        ) {
          clearInterval(interval);
          setIsSubmitting(false);
          if (onImportComplete) {
            onImportComplete();
          }
        }
      } catch (err: any) {
        clearInterval(interval);
        if (!isMounted) return;
        setIsSubmitting(false);
        setPollError(err?.message || "Lost connection while tracking import progress");
      } finally {
        inFlight = false;
      }
    }, 1500);

    return () => {
      isMounted = false;
      clearInterval(interval);
    };
  }, [activeJobId, onImportComplete]);

  // Handle Single URL Submit
  const handleSingleUrlSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!singleUrl.trim() || singleUrlError) return;

    setIsSubmitting(true);
    setSelectedErrorItem(null);
    try {
      const job = await createUrlImport(
        [singleUrl.trim()],
        runAuditAfterImport,
        "single-product-url"
      );
      // SW-004: Backend BackgroundTasks is the sole execution path; poll for status.
      setActiveJobId(job.url_import_id);
    } catch (err: any) {
      setSingleUrlError(err.message || "Failed to start URL extraction job");
      setIsSubmitting(false);
    }
  };

  // Handle Bulk URLs Submit
  const handleBulkSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (parsedBulkUrls.length === 0 || bulkError) return;

    setIsSubmitting(true);
    setSelectedErrorItem(null);
    try {
      const job = await createUrlImport(
        parsedBulkUrls.slice(0, 20),
        runAuditAfterImport,
        "bulk-url-batch"
      );
      // SW-004: Poll-only; do not dual-trigger /process alongside BackgroundTasks.
      setActiveJobId(job.url_import_id);
    } catch (err: any) {
      setBulkError(err.message || "Failed to start bulk URL batch job");
      setIsSubmitting(false);
    }
  };

  // Handle CSV File Selection & Upload
  const handleCsvFileChange = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;

    setCsvFile(file);
    setIsSubmitting(true);
    setCsvUploadStatus(`Importing '${file.name}'...`);
    try {
      const res = await uploadCatalogFile(file);
      setCsvUploadStatus(`Successfully imported ${res.processed_rows} products.`);
      if (onImportComplete) onImportComplete();
    } catch (err: any) {
      setCsvUploadStatus(`Upload failed: ${err.message}`);
    } finally {
      setIsSubmitting(false);
      if (fileInputRef.current) fileInputRef.current.value = "";
    }
  };

  const handleLoadDemoCatalog = async () => {
    setIsSubmitting(true);
    setCsvUploadStatus("Loading sample blueprint catalog fixtures...");
    try {
      await seedBlueprintCatalog();
      setCsvUploadStatus("Sample demo catalog loaded successfully.");
      if (onImportComplete) onImportComplete();
    } catch (err: any) {
      setCsvUploadStatus(`Demo load failed: ${err.message}`);
    } finally {
      setIsSubmitting(false);
    }
  };

  const copyToClipboard = (text: string) => {
    navigator.clipboard
      .writeText(text)
      .then(() => {
        setCopiedUrl(text);
        setTimeout(() => setCopiedUrl(null), 2000);
      })
      .catch(() => {
        setPollError("Could not copy to clipboard. Copy the URL manually.");
      });
  };

  const handleResetToNewImport = () => {
    setActiveJobId(null);
    setJobStatus(null);
    setPollError(null);
    setSelectedErrorItem(null);
    setSingleUrl("");
    setBulkText("");
  };

  if (!isEmbedded && !isOpen) return null;

  const content = (
    <div className="flex flex-col h-full space-y-5">
      {/* 1. Header (when not embedded or modal top) */}
      {!isEmbedded && (
        <div className="flex items-center justify-between pb-4 border-b border-slate-200 dark:border-slate-800">
          <div className="flex items-center space-x-3">
            <div className="h-10 w-10 rounded-xl bg-gradient-to-tr from-emerald-600 to-teal-400 flex items-center justify-center shadow-md shadow-emerald-500/20 text-white shrink-0">
              <UploadCloud className="w-5 h-5" />
            </div>
            <div>
              <h2 className="text-base font-bold text-slate-900 dark:text-white">
                Import Catalog Products
              </h2>
              <p className="text-xs text-slate-500 dark:text-slate-400">
                Choose an ingestion mode to import and automatically audit product data.
              </p>
            </div>
          </div>
          {onClose && (
            <button
              onClick={onClose}
              className="p-1.5 rounded-lg text-slate-400 hover:text-slate-600 dark:hover:text-slate-200 hover:bg-slate-100 dark:hover:bg-slate-800 transition-colors"
            >
              <X className="w-5 h-5" />
            </button>
          )}
        </div>
      )}

      {/* 2. Three-Mode Import Tabs Switcher */}
      {!jobStatus && (
        <div className="flex items-center p-1 bg-slate-100 dark:bg-slate-950 rounded-xl border border-slate-200 dark:border-slate-800">
          <button
            type="button"
            onClick={() => setActiveTab("PRODUCT_URL")}
            className={`flex-1 py-2 px-3 rounded-lg text-xs font-semibold flex items-center justify-center space-x-2 transition-all ${
              activeTab === "PRODUCT_URL"
                ? "bg-white dark:bg-slate-900 text-emerald-600 dark:text-emerald-400 shadow-sm border border-slate-200 dark:border-slate-700"
                : "text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-slate-200"
            }`}
          >
            <Globe className="w-3.5 h-3.5" />
            <span>Product URL</span>
            <span className="px-1.5 py-0.2 rounded text-[10px] bg-emerald-100 dark:bg-emerald-500/20 text-emerald-700 dark:text-emerald-300 font-mono">
              Single
            </span>
          </button>

          <button
            type="button"
            onClick={() => setActiveTab("BULK_URL")}
            className={`flex-1 py-2 px-3 rounded-lg text-xs font-semibold flex items-center justify-center space-x-2 transition-all ${
              activeTab === "BULK_URL"
                ? "bg-white dark:bg-slate-900 text-emerald-600 dark:text-emerald-400 shadow-sm border border-slate-200 dark:border-slate-700"
                : "text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-slate-200"
            }`}
          >
            <Layers className="w-3.5 h-3.5" />
            <span>Bulk URLs</span>
            <span className="px-1.5 py-0.2 rounded text-[10px] bg-blue-100 dark:bg-blue-500/20 text-blue-700 dark:text-blue-300 font-mono">
              Batch (≤20)
            </span>
          </button>

          <button
            type="button"
            onClick={() => setActiveTab("WEBSITE")}
            className={`flex-1 py-2 px-3 rounded-lg text-xs font-semibold flex items-center justify-center space-x-2 transition-all ${
              activeTab === "WEBSITE"
                ? "bg-white dark:bg-slate-900 text-emerald-600 dark:text-emerald-400 shadow-sm border border-slate-200 dark:border-slate-700"
                : "text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-slate-200"
            }`}
          >
            <Globe className="w-3.5 h-3.5" />
            <span>Website</span>
            <span className="px-1.5 py-0.2 rounded text-[10px] bg-violet-100 dark:bg-violet-500/20 text-violet-700 dark:text-violet-300 font-mono">
              Discover
            </span>
          </button>

          <button
            type="button"
            onClick={() => setActiveTab("CSV_EXCEL")}
            className={`flex-1 py-2 px-3 rounded-lg text-xs font-semibold flex items-center justify-center space-x-2 transition-all ${
              activeTab === "CSV_EXCEL"
                ? "bg-white dark:bg-slate-900 text-emerald-600 dark:text-emerald-400 shadow-sm border border-slate-200 dark:border-slate-700"
                : "text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-slate-200"
            }`}
          >
            <FileSpreadsheet className="w-3.5 h-3.5" />
            <span>CSV / Excel</span>
            <span className="px-1.5 py-0.2 rounded text-[10px] bg-slate-200 dark:bg-slate-800 text-slate-700 dark:text-slate-300 font-mono">
              Feed
            </span>
          </button>
        </div>
      )}

      {pollError && (
        <div
          role="alert"
          className="p-3 rounded-lg bg-rose-50 dark:bg-rose-500/10 border border-rose-200 dark:border-rose-500/20 text-xs text-rose-700 dark:text-rose-300"
        >
          {pollError}
        </div>
      )}

      {/* 3. Main Body */}
      {jobStatus ? (
        /* =========================================================================
           LIVE BATCH PROGRESS LEDGER VIEW
           ========================================================================= */
        <div className="space-y-4">
          {/* Progress Ledger Banner */}
          <div className="p-4 rounded-xl bg-slate-50 dark:bg-slate-950/70 border border-slate-200 dark:border-slate-800 space-y-3">
            <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
              <div className="flex items-center space-x-2.5">
                {jobStatus.status === "COMPLETED" && (
                  <div className="p-1.5 rounded-lg bg-emerald-100 dark:bg-emerald-500/20 text-emerald-600 dark:text-emerald-400">
                    <CheckCircle2 className="w-5 h-5" />
                  </div>
                )}
                {jobStatus.status === "PARTIAL_SUCCESS" && (
                  <div className="p-1.5 rounded-lg bg-amber-100 dark:bg-amber-500/20 text-amber-600 dark:text-amber-400">
                    <AlertTriangle className="w-5 h-5" />
                  </div>
                )}
                {jobStatus.status === "FAILED" && (
                  <div className="p-1.5 rounded-lg bg-rose-100 dark:bg-rose-500/20 text-rose-600 dark:text-rose-400">
                    <XCircle className="w-5 h-5" />
                  </div>
                )}
                {(jobStatus.status === "PROCESSING" || jobStatus.status === "QUEUED") && (
                  <div className="p-1.5 rounded-lg bg-blue-100 dark:bg-blue-500/20 text-blue-600 dark:text-blue-400">
                    <RefreshCw className="w-5 h-5 animate-spin" />
                  </div>
                )}

                <div>
                  <div className="flex items-center space-x-2">
                    <h3 className="text-sm font-bold text-slate-900 dark:text-white">
                      {jobStatus.source_type === "PRODUCT_URL"
                        ? "Product URL Ingestion"
                        : "Bulk URL Batch Ingestion"}
                    </h3>
                    <span
                      className={`text-[10px] font-bold px-2 py-0.5 rounded-full ${
                        jobStatus.status === "COMPLETED"
                          ? "bg-emerald-100 dark:bg-emerald-500/20 text-emerald-700 dark:text-emerald-300 border border-emerald-500/30"
                          : jobStatus.status === "PARTIAL_SUCCESS"
                          ? "bg-amber-100 dark:bg-amber-500/20 text-amber-700 dark:text-amber-300 border border-amber-500/30"
                          : jobStatus.status === "FAILED"
                          ? "bg-rose-100 dark:bg-rose-500/20 text-rose-700 dark:text-rose-300 border border-rose-500/30"
                          : "bg-blue-100 dark:bg-blue-500/20 text-blue-700 dark:text-blue-300 border border-blue-500/30"
                      }`}
                    >
                      {jobStatus.status}
                    </span>
                  </div>
                  <p className="text-xs text-slate-500 dark:text-slate-400">
                    Job ID: <span className="font-mono text-slate-700 dark:text-slate-300">{jobStatus.import_id.slice(0, 13)}...</span>
                  </p>
                </div>
              </div>

              {/* Progress Count Counters */}
              <div className="flex items-center space-x-3 text-xs">
                <span className="px-2.5 py-1 rounded-md bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 text-slate-600 dark:text-slate-300">
                  Total: <b className="text-slate-900 dark:text-white">{jobStatus.total_items}</b>
                </span>
                <span className="px-2.5 py-1 rounded-md bg-emerald-50 dark:bg-emerald-950/60 border border-emerald-200 dark:border-emerald-800 text-emerald-700 dark:text-emerald-400">
                  Success: <b>{jobStatus.processed_items}</b>
                </span>
                {jobStatus.failed_items > 0 && (
                  <span className="px-2.5 py-1 rounded-md bg-rose-50 dark:bg-rose-950/60 border border-rose-200 dark:border-rose-800 text-rose-700 dark:text-rose-400">
                    Failed: <b>{jobStatus.failed_items}</b>
                  </span>
                )}
              </div>
            </div>

            {/* Progress Bar */}
            <div className="w-full bg-slate-200 dark:bg-slate-800 rounded-full h-2 overflow-hidden">
              <div
                className={`h-2 rounded-full transition-all duration-500 ${
                  jobStatus.status === "COMPLETED"
                    ? "bg-emerald-500"
                    : jobStatus.status === "PARTIAL_SUCCESS"
                    ? "bg-amber-500"
                    : jobStatus.status === "FAILED"
                    ? "bg-rose-500"
                    : "bg-blue-500"
                }`}
                style={{
                  width: `${
                    jobStatus.total_items > 0
                      ? Math.min(
                          100,
                          Math.round(
                            ((jobStatus.processed_items + jobStatus.failed_items) /
                              jobStatus.total_items) *
                              100
                          )
                        )
                      : 0
                  }%`,
                }}
              />
            </div>
          </div>

          {/* Per-Item Ledger Table */}
          <div className="border border-slate-200 dark:border-slate-800 rounded-xl overflow-hidden bg-white dark:bg-slate-900/60 shadow-sm">
            <div className="px-4 py-3 bg-slate-50 dark:bg-slate-950/70 border-b border-slate-200 dark:border-slate-800 flex items-center justify-between text-xs font-semibold text-slate-700 dark:text-slate-300">
              <span>Extracted Product Ledger ({jobStatus.items.length} URLs)</span>
              <span className="text-[11px] text-slate-500">Live Status & Provenance</span>
            </div>

            <div className="divide-y divide-slate-200 dark:divide-slate-800 max-h-72 overflow-y-auto">
              {jobStatus.items.map((item, idx) => {
                const isItemAudited = item.item_status === "AUDITED" || item.item_status === "NORMALIZED";
                const isItemFailed = item.item_status === "FAILED";
                const isItemPending = item.item_status === "QUEUED" || item.item_status === "FETCHING" || item.item_status === "PARSING";

                return (
                  <div
                    key={item.id || idx}
                    className="p-3.5 flex flex-col sm:flex-row sm:items-center justify-between gap-3 text-xs hover:bg-slate-50/60 dark:hover:bg-slate-950/40 transition-colors"
                  >
                    <div className="space-y-1 max-w-xl">
                      {/* Product Title or SKU */}
                      <div className="flex items-center space-x-2 flex-wrap">
                        {item.sku && (
                          <span className="font-mono text-[11px] px-1.5 py-0.5 rounded bg-slate-100 dark:bg-slate-800 text-slate-800 dark:text-slate-200 border border-slate-200 dark:border-slate-700">
                            {item.sku}
                          </span>
                        )}
                        <span className="font-semibold text-slate-900 dark:text-white truncate">
                          {item.product_title || "Pending Extraction..."}
                        </span>
                      </div>

                      {/* Source URL with External Link & Copy */}
                      <div className="flex items-center space-x-1.5 text-slate-500 dark:text-slate-400">
                        <Link2 className="w-3 h-3 text-slate-400 shrink-0" />
                        <a
                          href={item.source_url}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="hover:text-emerald-600 dark:hover:text-emerald-400 truncate max-w-xs sm:max-w-md font-mono text-[11px] flex items-center space-x-1"
                        >
                          <span className="truncate">{item.source_url}</span>
                          <ExternalLink className="w-2.5 h-2.5 shrink-0" />
                        </a>
                        <button
                          type="button"
                          onClick={() => copyToClipboard(item.source_url)}
                          title="Copy source URL"
                          className="p-0.5 hover:text-slate-700 dark:hover:text-slate-200"
                        >
                          {copiedUrl === item.source_url ? (
                            <Check className="w-3 h-3 text-emerald-500" />
                          ) : (
                            <Copy className="w-3 h-3" />
                          )}
                        </button>
                      </div>

                      {/* Error or Warnings banner */}
                      {item.error_message && (
                        <div className="flex items-center space-x-1.5 text-[11px] text-rose-600 dark:text-rose-400 bg-rose-50 dark:bg-rose-950/30 px-2 py-0.5 rounded border border-rose-200 dark:border-rose-900/40">
                          <ShieldAlert className="w-3 h-3 shrink-0" />
                          <span>
                            {item.error_code ? `[${item.error_code}] ` : ""}
                            {item.error_message}
                          </span>
                        </div>
                      )}
                    </div>

                    {/* Status Pill & Action */}
                    <div className="flex items-center space-x-2 shrink-0 self-start sm:self-center">
                      {item.extractor_tier && (
                        <span className="px-2 py-0.5 rounded bg-slate-100 dark:bg-slate-800 text-slate-700 dark:text-slate-300 text-[10px] border border-slate-200 dark:border-slate-700">
                          {item.extractor_tier}
                        </span>
                      )}

                      {isItemAudited && (
                        <span className="px-2 py-0.5 rounded-full bg-emerald-100 dark:bg-emerald-500/20 text-emerald-700 dark:text-emerald-300 font-semibold text-[11px] flex items-center space-x-1">
                          <CheckCircle2 className="w-3 h-3" />
                          <span>Audited</span>
                        </span>
                      )}

                      {isItemFailed && (
                        <span className="px-2 py-0.5 rounded-full bg-rose-100 dark:bg-rose-500/20 text-rose-700 dark:text-rose-300 font-semibold text-[11px] flex items-center space-x-1">
                          <XCircle className="w-3 h-3" />
                          <span>Failed</span>
                        </span>
                      )}

                      {isItemPending && (
                        <span className="px-2 py-0.5 rounded-full bg-blue-100 dark:bg-blue-500/20 text-blue-700 dark:text-blue-300 font-semibold text-[11px] flex items-center space-x-1">
                          <RefreshCw className="w-3 h-3 animate-spin" />
                          <span>{item.item_status}</span>
                        </span>
                      )}
                    </div>
                  </div>
                );
              })}
            </div>
          </div>

          {/* Bottom Action Footer for Ledger */}
          <div className="flex flex-col sm:flex-row items-center justify-between gap-3 pt-2">
            <button
              type="button"
              onClick={handleResetToNewImport}
              className="w-full sm:w-auto px-4 py-2 rounded-xl bg-slate-100 hover:bg-slate-200 dark:bg-slate-800 dark:hover:bg-slate-700 text-slate-700 dark:text-slate-200 text-xs font-semibold border border-slate-200 dark:border-slate-700 transition-colors"
            >
              + Import More URLs
            </button>

            <div className="flex items-center space-x-2 w-full sm:w-auto">
              {onNavigateTab && (
                <>
                  <button
                    type="button"
                    onClick={() => {
                      if (onClose) onClose();
                      onNavigateTab("audit");
                    }}
                    className="flex-1 sm:flex-none px-4 py-2 rounded-xl bg-white hover:bg-slate-50 dark:bg-slate-800 dark:hover:bg-slate-700 border border-slate-200 dark:border-slate-700 text-slate-800 dark:text-slate-200 text-xs font-semibold transition-colors flex items-center justify-center space-x-1.5"
                  >
                    <span>View Catalog Issues</span>
                  </button>

                  <button
                    type="button"
                    onClick={() => {
                      if (onClose) onClose();
                      onNavigateTab("review");
                    }}
                    className="flex-1 sm:flex-none px-4 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-semibold shadow-sm transition-colors flex items-center justify-center space-x-1.5"
                  >
                    <Sparkles className="w-3.5 h-3.5" />
                    <span>Open Review Queue</span>
                    <ArrowRight className="w-3.5 h-3.5 ml-0.5" />
                  </button>
                </>
              )}
            </div>
          </div>
        </div>
      ) : (
        /* =========================================================================
           INPUT FORMS VIEW (PRODUCT URL / BULK URL / CSV)
           ========================================================================= */
        <div>
          {/* TAB 1: PRODUCT URL (SINGLE SKU) */}
          {activeTab === "PRODUCT_URL" && (
            <form onSubmit={handleSingleUrlSubmit} className="space-y-4">
              <div className="space-y-2">
                <label className="block text-xs font-bold text-slate-800 dark:text-slate-200">
                  Product Page URL
                </label>
                <div className="relative">
                  <div className="absolute inset-y-0 left-0 pl-3 flex items-center pointer-events-none text-slate-400">
                    <Globe className="w-4 h-4" />
                  </div>
                  <input
                    type="text"
                    value={singleUrl}
                    onChange={(e) => setSingleUrl(e.target.value)}
                    placeholder="https://merchant.example/products/wireless-earbuds"
                    className={`w-full pl-9 pr-3 py-2.5 rounded-xl text-xs bg-slate-50 dark:bg-slate-950 border ${
                      singleUrlError
                        ? "border-rose-500 focus:border-rose-500"
                        : "border-slate-200 dark:border-slate-800 focus:border-emerald-500"
                    } text-slate-900 dark:text-white placeholder-slate-400 focus:outline-none transition-colors font-mono`}
                    disabled={isSubmitting}
                  />
                </div>

                {singleUrlError && (
                  <p className="text-[11px] text-rose-600 dark:text-rose-400 flex items-center space-x-1">
                    <ShieldAlert className="w-3 h-3 shrink-0" />
                    <span>{singleUrlError}</span>
                  </p>
                )}
              </div>

              {/* Sample Preset URL Suggestions */}
              <div className="space-y-1.5">
                <div className="text-[11px] font-semibold text-slate-500 dark:text-slate-400">
                  Try Sample Merchant URLs:
                </div>
                <div className="flex flex-wrap gap-1.5">
                  {SAMPLE_SINGLE_URLS.map((url, i) => (
                    <button
                      key={i}
                      type="button"
                      onClick={() => setSingleUrl(url)}
                      className="text-[11px] px-2.5 py-1 rounded-md bg-slate-100 dark:bg-slate-800 text-slate-700 dark:text-slate-300 hover:bg-emerald-50 dark:hover:bg-emerald-950/40 hover:text-emerald-700 dark:hover:text-emerald-300 border border-slate-200 dark:border-slate-700 transition-colors truncate max-w-xs"
                    >
                      {url.split("/products/")[1] || url}
                    </button>
                  ))}
                </div>
              </div>

              {/* Options */}
              <div className="pt-2 flex items-center justify-between border-t border-slate-200 dark:border-slate-800">
                <label className="flex items-center space-x-2 cursor-pointer text-xs text-slate-600 dark:text-slate-300">
                  <input
                    type="checkbox"
                    checked={runAuditAfterImport}
                    onChange={(e) => setRunAuditAfterImport(e.target.checked)}
                    className="rounded border-slate-300 text-emerald-600 focus:ring-emerald-500 h-4 w-4"
                  />
                  <span>Run 5-Dimension Catalog Audit automatically after extraction</span>
                </label>
              </div>

              {/* Stepper Preview */}
              <div className="p-3 rounded-xl bg-slate-50 dark:bg-slate-950/60 border border-slate-200 dark:border-slate-800 space-y-2">
                <div className="text-[11px] font-semibold text-slate-500 dark:text-slate-400">
                  Pipeline Contract:
                </div>
                <div className="grid grid-cols-4 gap-2 text-center text-[10px]">
                  <div className="p-1.5 rounded-lg bg-emerald-50 dark:bg-emerald-950/40 text-emerald-700 dark:text-emerald-300 border border-emerald-200 dark:border-emerald-800/60 font-semibold">
                    1. SSRF Validate
                  </div>
                  <div className="p-1.5 rounded-lg bg-slate-100 dark:bg-slate-800 text-slate-700 dark:text-slate-300 border border-slate-200 dark:border-slate-700">
                    2. Safe Fetch
                  </div>
                  <div className="p-1.5 rounded-lg bg-slate-100 dark:bg-slate-800 text-slate-700 dark:text-slate-300 border border-slate-200 dark:border-slate-700">
                    3. JSON-LD / HTML
                  </div>
                  <div className="p-1.5 rounded-lg bg-slate-100 dark:bg-slate-800 text-slate-700 dark:text-slate-300 border border-slate-200 dark:border-slate-700">
                    4. Audit Score
                  </div>
                </div>
              </div>

              {/* Submit Button */}
              <button
                type="submit"
                disabled={isSubmitting || !singleUrl.trim() || !!singleUrlError}
                className="w-full py-2.5 px-4 rounded-xl bg-emerald-600 hover:bg-emerald-500 disabled:opacity-50 text-white font-semibold text-xs flex items-center justify-center space-x-2 shadow-sm transition-all"
              >
                {isSubmitting ? (
                  <>
                    <RefreshCw className="w-4 h-4 animate-spin" />
                    <span>Extracting & Analyzing...</span>
                  </>
                ) : (
                  <>
                    <Sparkles className="w-4 h-4" />
                    <span>Extract & Analyze Product</span>
                  </>
                )}
              </button>
            </form>
          )}

          {/* TAB 2: BULK URLS (BATCH SKUS) */}
          {activeTab === "BULK_URL" && (
            <form onSubmit={handleBulkSubmit} className="space-y-4">
              <div className="space-y-2">
                <div className="flex items-center justify-between">
                  <label className="block text-xs font-bold text-slate-800 dark:text-slate-200">
                    Product Page URLs (One per line, Max 20)
                  </label>
                  <span
                    className={`text-[11px] font-mono px-2 py-0.5 rounded ${
                      parsedBulkUrls.length > 20
                        ? "bg-rose-100 text-rose-700 dark:bg-rose-950/60 dark:text-rose-300"
                        : "bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300"
                    }`}
                  >
                    {parsedBulkUrls.length} valid URL(s)
                  </span>
                </div>

                <textarea
                  rows={5}
                  value={bulkText}
                  onChange={(e) => setBulkText(e.target.value)}
                  placeholder="https://merchant.example/products/item-1&#10;https://merchant.example/products/item-2&#10;https://merchant.example/products/item-3"
                  className={`w-full p-3 rounded-xl text-xs bg-slate-50 dark:bg-slate-950 border ${
                    bulkError
                      ? "border-amber-500 focus:border-amber-500"
                      : "border-slate-200 dark:border-slate-800 focus:border-emerald-500"
                  } text-slate-900 dark:text-white placeholder-slate-400 focus:outline-none transition-colors font-mono`}
                  disabled={isSubmitting}
                />

                {bulkError && (
                  <p className="text-[11px] text-amber-600 dark:text-amber-400 flex items-center space-x-1">
                    <AlertTriangle className="w-3 h-3 shrink-0" />
                    <span>{bulkError}</span>
                  </p>
                )}
              </div>

              {/* Sample Preset Button */}
              <div className="flex items-center justify-between">
                <button
                  type="button"
                  onClick={() => setBulkText(SAMPLE_BULK_URLS.join("\n"))}
                  className="text-[11px] px-2.5 py-1 rounded-md bg-slate-100 dark:bg-slate-800 hover:bg-slate-200 dark:hover:bg-slate-700 text-slate-700 dark:text-slate-300 font-medium transition-colors"
                >
                  Paste 3 Sample Store URLs
                </button>

                <label className="flex items-center space-x-2 cursor-pointer text-xs text-slate-600 dark:text-slate-300">
                  <input
                    type="checkbox"
                    checked={runAuditAfterImport}
                    onChange={(e) => setRunAuditAfterImport(e.target.checked)}
                    className="rounded border-slate-300 text-emerald-600 focus:ring-emerald-500 h-4 w-4"
                  />
                  <span>Run Audit automatically</span>
                </label>
              </div>

              {/* Submit Button */}
              <button
                type="submit"
                disabled={isSubmitting || parsedBulkUrls.length === 0 || parsedBulkUrls.length > 20}
                className="w-full py-2.5 px-4 rounded-xl bg-emerald-600 hover:bg-emerald-500 disabled:opacity-50 text-white font-semibold text-xs flex items-center justify-center space-x-2 shadow-sm transition-all"
              >
                {isSubmitting ? (
                  <>
                    <RefreshCw className="w-4 h-4 animate-spin" />
                    <span>Processing Batch...</span>
                  </>
                ) : (
                  <>
                    <Layers className="w-4 h-4" />
                    <span>Run Batch Import ({parsedBulkUrls.length} URLs)</span>
                  </>
                )}
              </button>
            </form>
          )}

          {/* TAB 4: WEBSITE / SITEMAP / COLLECTION DISCOVERY */}
          {activeTab === "WEBSITE" && <WebsiteDiscoveryPanel onConfirmed={onImportComplete} />}

          {/* TAB 3: CSV / EXCEL UPLOAD */}
          {activeTab === "CSV_EXCEL" && (
            <div className="space-y-4">
              <input
                type="file"
                ref={fileInputRef}
                onChange={handleCsvFileChange}
                accept=".csv,.xlsx"
                className="hidden"
              />

              <div
                onClick={() => fileInputRef.current?.click()}
                className="p-8 border-2 border-dashed border-slate-200 dark:border-slate-800 hover:border-emerald-500 dark:hover:border-emerald-500 rounded-2xl bg-slate-50/50 dark:bg-slate-950/30 flex flex-col items-center justify-center space-y-3 cursor-pointer transition-all"
              >
                <div className="h-12 w-12 rounded-xl bg-emerald-50 dark:bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 flex items-center justify-center">
                  <FileSpreadsheet className="w-6 h-6" />
                </div>
                <div className="text-center space-y-1">
                  <div className="text-xs font-bold text-slate-800 dark:text-slate-200">
                    Click to browse or drop CSV/Excel catalog feed
                  </div>
                  <div className="text-[11px] text-slate-500 dark:text-slate-400">
                    Supports columns: sku, title, description, category, brand, attributes
                  </div>
                </div>
              </div>

              {csvUploadStatus && (
                <div className="p-3 rounded-lg bg-emerald-50 dark:bg-emerald-500/10 border border-emerald-200 dark:border-emerald-500/20 text-xs font-medium text-emerald-800 dark:text-emerald-300">
                  {csvUploadStatus}
                </div>
              )}

              <div className="pt-2 flex items-center justify-between border-t border-slate-200 dark:border-slate-800">
                <span className="text-xs text-slate-500 dark:text-slate-400">
                  Want to test without a file?
                </span>
                <button
                  type="button"
                  onClick={handleLoadDemoCatalog}
                  disabled={isSubmitting}
                  className="px-3 py-1.5 rounded-lg bg-slate-100 hover:bg-slate-200 dark:bg-slate-800 dark:hover:bg-slate-700 text-slate-800 dark:text-slate-200 text-xs font-semibold border border-slate-200 dark:border-slate-700 transition-colors flex items-center space-x-1.5"
                >
                  <Sparkles className="w-3.5 h-3.5 text-emerald-600 dark:text-emerald-400" />
                  <span>Load Demo Blueprint Catalog</span>
                </button>
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );

  // Return embedded component or full modal dialog
  if (isEmbedded) {
    return (
      <div className="bg-white dark:bg-slate-900/60 border border-slate-200 dark:border-slate-800 rounded-2xl p-6 shadow-sm transition-colors">
        {content}
      </div>
    );
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm p-3 sm:p-4 animate-in fade-in duration-200">
      <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-2xl max-w-2xl w-full max-h-[90vh] shadow-2xl overflow-y-auto p-5 sm:p-6 transition-colors">
        {content}
      </div>
    </div>
  );
}

