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
} from "lucide-react";
import {
  ExportJobItem,
  triggerExport,
  fetchExports,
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
  const [lastDownloaded, setLastDownloaded] = useState<string | null>(null);

  const loadHistory = async () => {
    const list = await fetchExports();
    setExportHistory(list);
  };

  useEffect(() => {
    if (isOpen) {
      loadHistory();
    }
  }, [isOpen]);

  if (!isOpen) return null;

  const handleExecuteExport = async (type: "CSV" | "PDF") => {
    setExporting(true);
    try {
      const job = await triggerExport(type, latestAuditId);
      setLastDownloaded(type);
      await loadHistory();

      // Trigger browser file download directly
      const downloadUrl = `http://127.0.0.1:8000/v1/exports/${job.id}/download`;
      window.open(downloadUrl, "_blank");
    } catch (err: any) {
      alert(`Export failed: ${err.message}`);
    } finally {
      setExporting(false);
    }
  };

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/60 backdrop-blur-sm p-4">
      <div className="bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 rounded-2xl max-w-2xl w-full shadow-2xl overflow-hidden flex flex-col transition-colors">
        {/* Header */}
        <div className="p-4 border-b border-slate-200 dark:border-slate-800 flex items-center justify-between bg-slate-50/70 dark:bg-slate-950/60">
          <div className="flex items-center space-x-2.5">
            <div className="p-2 rounded-lg bg-emerald-50 dark:bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 border border-emerald-200 dark:border-emerald-500/20">
              <Download className="w-4 h-4" />
            </div>
            <div>
              <h3 className="font-semibold text-slate-900 dark:text-slate-100 text-sm">
                Export Catalog & Reports
              </h3>
              <p className="text-[11px] text-slate-500 dark:text-slate-400">
                Download your updated product catalog or a shareable quality report
              </p>
            </div>
          </div>
          <button
            onClick={onClose}
            className="p-1.5 rounded-lg text-slate-400 hover:text-slate-700 dark:hover:text-slate-200 hover:bg-slate-100 dark:hover:bg-slate-800 transition-all"
          >
            <X className="w-4 h-4" />
          </button>
        </div>

        {/* Navigation Tabs */}
        <div className="flex border-b border-slate-200 dark:border-slate-800 bg-slate-50/40 dark:bg-slate-950/30 px-4 text-xs">
          <button
            onClick={() => setActiveTab("CSV")}
            className={`py-3 px-3 border-b-2 font-medium flex items-center space-x-1.5 transition-all ${
              activeTab === "CSV"
                ? "border-emerald-600 dark:border-emerald-400 text-emerald-700 dark:text-emerald-400 font-semibold"
                : "border-transparent text-slate-500 hover:text-slate-800 dark:text-slate-400 dark:hover:text-slate-200"
            }`}
          >
            <FileSpreadsheet className="w-3.5 h-3.5" />
            <span>Updated Catalog (CSV)</span>
          </button>

          <button
            onClick={() => setActiveTab("PDF")}
            className={`py-3 px-3 border-b-2 font-medium flex items-center space-x-1.5 transition-all ${
              activeTab === "PDF"
                ? "border-emerald-600 dark:border-emerald-400 text-emerald-700 dark:text-emerald-400 font-semibold"
                : "border-transparent text-slate-500 hover:text-slate-800 dark:text-slate-400 dark:hover:text-slate-200"
            }`}
          >
            <FileText className="w-3.5 h-3.5" />
            <span>Quality Report (PDF)</span>
          </button>

          <button
            onClick={() => setActiveTab("HISTORY")}
            className={`py-3 px-3 border-b-2 font-medium flex items-center space-x-1.5 transition-all ${
              activeTab === "HISTORY"
                ? "border-emerald-600 dark:border-emerald-400 text-emerald-700 dark:text-emerald-400 font-semibold"
                : "border-transparent text-slate-500 hover:text-slate-800 dark:text-slate-400 dark:hover:text-slate-200"
            }`}
          >
            <Clock className="w-3.5 h-3.5" />
            <span>Past Downloads ({exportHistory.length})</span>
          </button>
        </div>

        {/* Tab Content */}
        <div className="p-6 space-y-4">
          {activeTab === "CSV" && (
            <div className="space-y-4">
              <div className="p-4 rounded-xl bg-slate-50 dark:bg-slate-950/60 border border-slate-200 dark:border-slate-800 space-y-2">
                <h4 className="text-xs font-semibold text-slate-800 dark:text-slate-200 flex items-center space-x-1.5">
                  <CheckCircle2 className="w-4 h-4 text-emerald-600 dark:text-emerald-400" />
                  <span>Download Optimized Catalog Feed</span>
                </h4>
                <p className="text-xs text-slate-600 dark:text-slate-400 leading-relaxed">
                  Downloads a ready-to-import CSV where your approved titles and descriptions have been cleanly applied, while keeping all unmodified fields exactly as originally imported.
                </p>

                <div className="pt-2 grid grid-cols-2 gap-2 text-[11px]">
                  <div className="p-2.5 rounded-lg bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800">
                    <span className="text-slate-500 dark:text-slate-400">Approved Updates:</span>
                    <p className="font-bold text-emerald-700 dark:text-emerald-400 mt-0.5">
                      {reviewSummary?.changesets_pending_export ?? 0} ready to merge
                    </p>
                  </div>
                  <div className="p-2.5 rounded-lg bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800">
                    <span className="text-slate-500 dark:text-slate-400">Safety Guarantee:</span>
                    <p className="text-slate-700 dark:text-slate-300 mt-0.5 font-medium">
                      Unapproved fields remain untouched
                    </p>
                  </div>
                </div>
              </div>

              <div className="flex justify-end pt-2">
                <button
                  onClick={() => handleExecuteExport("CSV")}
                  disabled={exporting}
                  className="px-4 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-500 disabled:opacity-50 text-white text-xs font-semibold flex items-center space-x-1.5 shadow-sm transition-all"
                >
                  {exporting ? (
                    <RefreshCw className="w-4 h-4 animate-spin" />
                  ) : (
                    <Download className="w-4 h-4" />
                  )}
                  <span>{exporting ? "Preparing CSV..." : "Download Updated CSV"}</span>
                </button>
              </div>
            </div>
          )}

          {activeTab === "PDF" && (
            <div className="space-y-4">
              <div className="p-4 rounded-xl bg-slate-50 dark:bg-slate-950/60 border border-slate-200 dark:border-slate-800 space-y-2">
                <h4 className="text-xs font-semibold text-slate-800 dark:text-slate-200 flex items-center space-x-1.5">
                  <FileText className="w-4 h-4 text-emerald-600 dark:text-emerald-400" />
                  <span>Executive Quality Audit Report</span>
                </h4>
                <p className="text-xs text-slate-600 dark:text-slate-400 leading-relaxed">
                  A polished PDF report summarizing catalog quality scores, key quality dimensions, top issues detected, and approved improvements for your team or stakeholders.
                </p>
              </div>

              {/* Attribution / Quality Notice */}
              <div className="p-3 rounded-lg bg-slate-50 dark:bg-slate-950 border border-slate-200 dark:border-slate-800 text-[11px] text-slate-500 dark:text-slate-400 space-y-1">
                <span className="font-semibold text-slate-700 dark:text-slate-300">
                  Catalog Quality Verification:
                </span>
                <p className="italic text-slate-600 dark:text-slate-400">
                  This report clearly distinguishes detected issues, AI-suggested optimizations, and your approved changes, ensuring 100% merchant transparency.
                </p>
              </div>

              <div className="flex justify-end pt-2">
                <button
                  onClick={() => handleExecuteExport("PDF")}
                  disabled={exporting}
                  className="px-4 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-500 disabled:opacity-50 text-white text-xs font-semibold flex items-center space-x-1.5 shadow-sm transition-all"
                >
                  {exporting ? (
                    <RefreshCw className="w-4 h-4 animate-spin" />
                  ) : (
                    <Download className="w-4 h-4" />
                  )}
                  <span>{exporting ? "Creating PDF..." : "Download PDF Report"}</span>
                </button>
              </div>
            </div>
          )}

          {activeTab === "HISTORY" && (
            <div className="space-y-3 max-h-72 overflow-y-auto">
              {exportHistory.length === 0 ? (
                <div className="p-6 text-center text-xs text-slate-500 dark:text-slate-400 border border-dashed border-slate-200 dark:border-slate-800 rounded-xl">
                  No previous downloads found.
                </div>
              ) : (
                exportHistory.map((item) => (
                  <div
                    key={item.id}
                    className="p-3 rounded-xl bg-slate-50 dark:bg-slate-950/80 border border-slate-200 dark:border-slate-800 flex items-center justify-between text-xs"
                  >
                    <div>
                      <div className="flex items-center space-x-2">
                        <span className="font-bold text-emerald-700 dark:text-emerald-400">
                          {item.export_type === "CSV" ? "Catalog Feed (CSV)" : "Quality Report (PDF)"}
                        </span>
                        <span className="text-slate-400">•</span>
                        <span className="text-slate-600 dark:text-slate-300 font-mono text-[11px]">
                          {item.record_count} items ({Math.round(item.file_size_bytes / 1024)} KB)
                        </span>
                      </div>
                      <p className="text-[10px] text-slate-500 dark:text-slate-400 mt-0.5">
                        Generated {new Date(item.created_at).toLocaleString()}
                      </p>
                    </div>

                    <a
                      href={`http://127.0.0.1:8000/v1/exports/${item.id}/download`}
                      target="_blank"
                      rel="noreferrer"
                      className="px-3 py-1.5 rounded-lg bg-white dark:bg-slate-800 hover:bg-slate-100 dark:hover:bg-slate-700 text-slate-700 dark:text-slate-200 border border-slate-200 dark:border-slate-700 flex items-center space-x-1.5 text-xs font-medium transition-all shadow-sm"
                    >
                      <Download className="w-3.5 h-3.5 text-emerald-600 dark:text-emerald-400" />
                      <span>Download</span>
                    </a>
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
