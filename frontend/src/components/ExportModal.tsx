"use client";

import React, { useState, useEffect } from "react";
import {
  X,
  FileSpreadsheet,
  FileText,
  Download,
  CheckCircle2,
  Clock,
  RefreshCw,
  ShieldCheck,
  Package,
} from "lucide-react";
import {
  ExportJobItem,
  triggerExport,
  fetchExports,
  downloadExportFile,
  ReviewSummary,
} from "@/lib/api";

interface ExportModalProps {
  isOpen: boolean;
  onClose: () => void;
  reviewSummary: ReviewSummary | null;
  latestAuditId?: string;
}

export default function ExportModal({
  isOpen,
  onClose,
  reviewSummary,
  latestAuditId,
}: ExportModalProps) {
  const [activeTab, setActiveTab] = useState<"CSV" | "PDF" | "HISTORY">("CSV");
  const [exporting, setExporting] = useState<boolean>(false);
  const [exportHistory, setExportHistory] = useState<ExportJobItem[]>([]);
  const [historyError, setHistoryError] = useState<string | null>(null);

  const loadHistory = async () => {
    try {
      const list = await fetchExports();
      setExportHistory(list || []);
      setHistoryError(null);
    } catch (e: any) {
      setHistoryError(e?.message || "Failed to load export history");
    }
  };

  useEffect(() => {
    if (isOpen) {
      loadHistory();
    }
  }, [isOpen]);

  if (!isOpen) return null;

  const handleExecuteExport = async (type: "CSV" | "PDF") => {
    if (exporting) return;
    setExporting(true);
    try {
      const job = await triggerExport(type, latestAuditId);
      await loadHistory();
      await downloadExportFile(job.id);
    } catch (err: any) {
      alert(`Export failed: ${err.message}`);
    } finally {
      setExporting(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm p-3 sm:p-4 animate-in fade-in duration-200">
      <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-2xl max-w-2xl w-full max-h-[90vh] shadow-2xl overflow-hidden flex flex-col transition-colors">
        {/* Header */}
        <div className="p-4 sm:p-5 border-b border-slate-200 dark:border-slate-800 flex items-center justify-between bg-slate-50/80 dark:bg-slate-950/60">
          <div className="flex items-center space-x-3">
            <div className="p-2.5 rounded-xl bg-emerald-50 dark:bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 border border-emerald-200 dark:border-emerald-500/20">
              <Download className="w-5 h-5" />
            </div>
            <div>
              <h3 className="font-bold text-slate-900 dark:text-white text-sm sm:text-base tracking-tight">
                Export Catalog Feed & Reports
              </h3>
              <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
                Download your updated product listings or executive quality summary report.
              </p>
            </div>
          </div>
          <button
            onClick={onClose}
            className="p-2 rounded-lg text-slate-400 hover:text-slate-700 dark:hover:text-slate-200 hover:bg-slate-100 dark:hover:bg-slate-800 transition-all"
            aria-label="Close export modal"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        {/* Navigation Tabs */}
        <div className="flex border-b border-slate-200 dark:border-slate-800 bg-slate-50/40 dark:bg-slate-950/30 px-4 text-xs overflow-x-auto">
          <button
            onClick={() => setActiveTab("CSV")}
            className={`py-3 px-3.5 border-b-2 font-medium flex items-center space-x-2 transition-all whitespace-nowrap ${
              activeTab === "CSV"
                ? "border-emerald-600 dark:border-emerald-400 text-emerald-700 dark:text-emerald-400 font-semibold"
                : "border-transparent text-slate-500 hover:text-slate-800 dark:text-slate-400 dark:hover:text-slate-200"
            }`}
          >
            <FileSpreadsheet className="w-4 h-4" />
            <span>Updated Catalog (CSV)</span>
          </button>

          <button
            onClick={() => setActiveTab("PDF")}
            className={`py-3 px-3.5 border-b-2 font-medium flex items-center space-x-2 transition-all whitespace-nowrap ${
              activeTab === "PDF"
                ? "border-emerald-600 dark:border-emerald-400 text-emerald-700 dark:text-emerald-400 font-semibold"
                : "border-transparent text-slate-500 hover:text-slate-800 dark:text-slate-400 dark:hover:text-slate-200"
            }`}
          >
            <FileText className="w-4 h-4" />
            <span>Quality Report (PDF)</span>
          </button>

          <button
            onClick={() => setActiveTab("HISTORY")}
            className={`py-3 px-3.5 border-b-2 font-medium flex items-center space-x-2 transition-all whitespace-nowrap ${
              activeTab === "HISTORY"
                ? "border-emerald-600 dark:border-emerald-400 text-emerald-700 dark:text-emerald-400 font-semibold"
                : "border-transparent text-slate-500 hover:text-slate-800 dark:text-slate-400 dark:hover:text-slate-200"
            }`}
          >
            <Clock className="w-4 h-4" />
            <span>Past Downloads ({exportHistory.length})</span>
          </button>
        </div>

        {/* Tab Body */}
        <div className="p-5 sm:p-6 overflow-y-auto space-y-4">
          {activeTab === "CSV" && (
            <div className="space-y-4">
              <div className="p-4 sm:p-5 rounded-xl bg-slate-50/80 dark:bg-slate-950/60 border border-slate-200 dark:border-slate-800 space-y-3">
                <div className="flex items-center space-x-2 text-xs font-semibold text-slate-800 dark:text-slate-200">
                  <CheckCircle2 className="w-4 h-4 text-emerald-600 dark:text-emerald-400 shrink-0" />
                  <span>Download Store-Ready Catalog Feed</span>
                </div>
                <p className="text-xs text-slate-600 dark:text-slate-400 leading-relaxed">
                  Generates a ready-to-import CSV spreadsheet where all your approved title and description improvements have been cleanly merged into your catalog listings.
                </p>

                <div className="pt-2 grid grid-cols-1 sm:grid-cols-2 gap-2 text-xs">
                  <div className="p-3 rounded-lg bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800">
                    <span className="text-[11px] text-slate-500 dark:text-slate-400 block font-medium">
                      Approved Updates Ready:
                    </span>
                    <p className="font-bold text-emerald-700 dark:text-emerald-400 text-sm mt-0.5">
                      {reviewSummary?.changesets_pending_export ?? 0} Products
                    </p>
                  </div>
                  <div className="p-3 rounded-lg bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800">
                    <span className="text-[11px] text-slate-500 dark:text-slate-400 block font-medium">
                      Safety Protection:
                    </span>
                    <p className="text-slate-700 dark:text-slate-300 font-medium text-xs mt-0.5">
                      Unedited fields remain 100% untouched
                    </p>
                  </div>
                </div>
              </div>

              <div className="flex justify-end pt-2">
                <button
                  onClick={() => handleExecuteExport("CSV")}
                  disabled={exporting}
                  className="px-5 py-2.5 rounded-xl bg-emerald-600 hover:bg-emerald-500 disabled:opacity-50 text-white text-xs font-semibold flex items-center space-x-2 shadow-sm transition-all"
                >
                  {exporting ? (
                    <RefreshCw className="w-4 h-4 animate-spin" />
                  ) : (
                    <Download className="w-4 h-4" />
                  )}
                  <span>{exporting ? "Preparing Feed..." : "Download Updated CSV Feed"}</span>
                </button>
              </div>
            </div>
          )}

          {activeTab === "PDF" && (
            <div className="space-y-4">
              <div className="p-4 sm:p-5 rounded-xl bg-slate-50/80 dark:bg-slate-950/60 border border-slate-200 dark:border-slate-800 space-y-3">
                <div className="flex items-center space-x-2 text-xs font-semibold text-slate-800 dark:text-slate-200">
                  <FileText className="w-4 h-4 text-blue-600 dark:text-blue-400 shrink-0" />
                  <span>Executive Catalog Quality Summary</span>
                </div>
                <p className="text-xs text-slate-600 dark:text-slate-400 leading-relaxed">
                  A comprehensive executive PDF report summarizing your overall catalog quality score, 5-dimension health breakdown, detected issues, and approved improvements.
                </p>

                <div className="p-3 rounded-lg bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 text-[11px] text-slate-600 dark:text-slate-400 space-y-1">
                  <span className="font-semibold text-slate-800 dark:text-slate-200 block">
                    Merchant Transparency Notice:
                  </span>
                  <p className="leading-relaxed">
                    This document clearly documents the original catalog findings, suggested optimizations, and human review decisions for your store records.
                  </p>
                </div>
              </div>

              <div className="flex justify-end pt-2">
                <button
                  onClick={() => handleExecuteExport("PDF")}
                  disabled={exporting}
                  className="px-5 py-2.5 rounded-xl bg-emerald-600 hover:bg-emerald-500 disabled:opacity-50 text-white text-xs font-semibold flex items-center space-x-2 shadow-sm transition-all"
                >
                  {exporting ? (
                    <RefreshCw className="w-4 h-4 animate-spin" />
                  ) : (
                    <Download className="w-4 h-4" />
                  )}
                  <span>{exporting ? "Generating PDF..." : "Download PDF Quality Report"}</span>
                </button>
              </div>
            </div>
          )}

          {activeTab === "HISTORY" && (
            <div className="space-y-2.5 max-h-72 overflow-y-auto">
              {historyError && (
                <div className="p-3 rounded-lg bg-rose-50 dark:bg-rose-500/10 border border-rose-200 dark:border-rose-500/20 text-xs text-rose-700 dark:text-rose-300">
                  {historyError}
                </div>
              )}
              {exportHistory.length === 0 && !historyError ? (
                <div className="p-8 text-center text-xs text-slate-500 dark:text-slate-400 border border-dashed border-slate-200 dark:border-slate-800 rounded-xl space-y-1">
                  <Package className="w-6 h-6 mx-auto text-slate-400 mb-1" />
                  <p className="font-semibold text-slate-700 dark:text-slate-300">
                    No past downloads yet
                  </p>
                  <p>Generated CSV and PDF files will be listed here for quick re-download.</p>
                </div>
              ) : (
                exportHistory.map((item) => (
                  <div
                    key={item.id}
                    className="p-3 sm:p-3.5 rounded-xl bg-slate-50/80 dark:bg-slate-950/80 border border-slate-200 dark:border-slate-800 flex items-center justify-between text-xs hover:border-slate-300 dark:hover:border-slate-700 transition-all"
                  >
                    <div className="space-y-0.5">
                      <div className="flex items-center space-x-2">
                        <span className="font-bold text-emerald-700 dark:text-emerald-400">
                          {item.export_type === "CSV" ? "Catalog Feed (CSV)" : "Quality Report (PDF)"}
                        </span>
                        <span className="text-slate-400">•</span>
                        <span className="text-slate-600 dark:text-slate-300 font-mono text-[11px]">
                          {item.record_count} Items ({Math.round(item.file_size_bytes / 1024)} KB)
                        </span>
                      </div>
                      <p className="text-[10px] text-slate-500 dark:text-slate-400">
                        Generated {new Date(item.created_at).toLocaleString()}
                      </p>
                    </div>

                    <button
                      type="button"
                      onClick={() =>
                        downloadExportFile(item.id).catch((err: any) =>
                          alert(err?.message || "Download failed")
                        )
                      }
                      className="px-3 py-1.5 rounded-lg bg-white dark:bg-slate-800 hover:bg-slate-100 dark:hover:bg-slate-700 text-slate-700 dark:text-slate-200 border border-slate-200 dark:border-slate-700 flex items-center space-x-1.5 text-xs font-semibold transition-all shadow-sm shrink-0"
                    >
                      <Download className="w-3.5 h-3.5 text-emerald-600 dark:text-emerald-400" />
                      <span>Download</span>
                    </button>
                  </div>
                ))
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
