"use client";

import React, { useState, useMemo } from "react";
import { 
  Check, 
  X, 
  ShieldAlert, 
  AlertTriangle, 
  PackageOpen,
  Play,
  Search,
  CheckCircle2,
} from "lucide-react";
import { IssueItem } from "@/lib/api";

interface IssueTableProps {
  hasData?: boolean;
  issues?: IssueItem[];
  onTriggerAudit?: () => void;
  onSeedCatalog?: () => void;
}

export default function IssueTable({
  hasData = false,
  issues = [],
  onTriggerAudit,
  onSeedCatalog,
}: IssueTableProps) {
  const [decisions, setDecisions] = useState<Record<string, "acknowledged" | "dismissed">>({});
  const [searchQuery, setSearchQuery] = useState<string>("");
  const [severityFilter, setSeverityFilter] = useState<string>("ALL");

  const displayIssues = issues;

  // Robust unique ID resolver: ensures a guaranteed unique key for every issue row
  const getIssueId = (item: IssueItem, idx: number): string => {
    if (item.id) return String(item.id);
    return `${item.audit_result_id || "ar"}-${item.field_path || "field"}-${item.rule_id || "rule"}-${idx}`;
  };

  const handleDecision = (id: string, action: "acknowledged" | "dismissed") => {
    setDecisions((prev) => {
      const next = { ...prev };
      if (next[id] === action) {
        // Toggle off if already selected
        delete next[id];
      } else {
        next[id] = action;
      }
      return next;
    });
  };

  const filteredIssues = useMemo(() => {
    return displayIssues.filter((item) => {
      const q = searchQuery.toLowerCase().trim();
      const matchesSearch =
        !q ||
        item.field_path.toLowerCase().includes(q) ||
        item.message.toLowerCase().includes(q) ||
        (item.evidence && item.evidence.toLowerCase().includes(q));

      const matchesSeverity =
        severityFilter === "ALL" || item.severity === severityFilter;

      return matchesSearch && matchesSeverity;
    });
  }, [displayIssues, searchQuery, severityFilter]);

  // Clean, merchant-friendly label for field names
  const formatFieldName = (path: string) => {
    if (path === "title") return "Product Title";
    if (path === "description") return "Product Description";
    if (path.startsWith("attributes.")) {
      const attr = path.replace("attributes.", "").replace(/_/g, " ");
      return attr.charAt(0).toUpperCase() + attr.slice(1);
    }
    return path.replace(/_/g, " ");
  };

  const acknowledgedCount = Object.values(decisions).filter((v) => v === "acknowledged").length;
  const dismissedCount = Object.values(decisions).filter((v) => v === "dismissed").length;

  return (
    <div className="bg-white dark:bg-slate-900/60 border border-slate-200 dark:border-slate-800 rounded-xl overflow-hidden shadow-sm transition-colors space-y-3">
      {/* 1. Header Bar */}
      <div className="p-4 sm:p-5 border-b border-slate-200 dark:border-slate-800 flex flex-col sm:flex-row sm:items-center justify-between gap-3 bg-slate-50/80 dark:bg-slate-950/40">
        <div>
          <div className="flex items-center space-x-2 flex-wrap gap-y-1">
            <ShieldAlert className="w-4 h-4 text-rose-600 dark:text-rose-400" />
            <h3 className="font-bold text-slate-900 dark:text-white text-sm sm:text-base tracking-tight">
              Detected Catalog Issues
            </h3>
            {hasData && (
              <span className="text-[11px] px-2 py-0.5 rounded-full bg-rose-50 dark:bg-rose-500/10 text-rose-700 dark:text-rose-400 border border-rose-200 dark:border-rose-500/20 font-semibold">
                {displayIssues.length} Findings
              </span>
            )}
            {acknowledgedCount > 0 && (
              <span className="text-[11px] px-2 py-0.5 rounded-full bg-emerald-50 dark:bg-emerald-500/10 text-emerald-700 dark:text-emerald-400 border border-emerald-200 dark:border-emerald-500/20 font-semibold">
                {acknowledgedCount} Acknowledged ✓
              </span>
            )}
            {dismissedCount > 0 && (
              <span className="text-[11px] px-2 py-0.5 rounded-full bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-400 border border-slate-200 dark:border-slate-700 font-semibold">
                {dismissedCount} Dismissed
              </span>
            )}
          </div>
          <p className="text-xs text-slate-500 dark:text-slate-400 mt-1">
            {hasData
              ? "Review detected quality issues across product titles, descriptions, and missing specifications."
              : "Awaiting product catalog import to scan for quality issues."}
          </p>
        </div>

        <div className="flex items-center space-x-2 self-start sm:self-auto">
          {onTriggerAudit && (
            <button
              onClick={onTriggerAudit}
              className="px-3.5 py-1.5 rounded-lg bg-white hover:bg-slate-50 dark:bg-slate-800 dark:hover:bg-slate-700 text-slate-700 dark:text-slate-200 text-xs font-semibold border border-slate-200 dark:border-slate-700 shadow-sm flex items-center space-x-1.5 transition-all"
            >
              <Play className="w-3.5 h-3.5 fill-emerald-600 dark:fill-emerald-400 text-emerald-600 dark:text-emerald-400" />
              <span>Re-Scan Quality</span>
            </button>
          )}
        </div>
      </div>

      {/* 2. Filter & Search Controls */}
      {hasData && displayIssues.length > 0 && (
        <div className="px-4 sm:px-5 pb-2 flex flex-col sm:flex-row sm:items-center justify-between gap-3 text-xs">
          {/* Search Box */}
          <div className="relative flex-1 max-w-sm">
            <Search className="w-3.5 h-3.5 absolute left-3 top-1/2 -translate-y-1/2 text-slate-400" />
            <input
              type="text"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              placeholder="Search by field or issue message..."
              className="w-full pl-8 pr-3 py-1.5 rounded-lg bg-slate-50 dark:bg-slate-950 border border-slate-200 dark:border-slate-800 text-xs text-slate-900 dark:text-slate-100 focus:outline-none focus:border-emerald-500 transition-colors"
            />
          </div>

          {/* Severity Tabs */}
          <div className="flex items-center space-x-1.5 self-start sm:self-auto">
            <span className="text-slate-400 dark:text-slate-500 text-[11px] font-medium mr-1">Severity:</span>
            {[
              { label: "All Severities", val: "ALL" },
              { label: "Critical", val: "CRITICAL" },
              { label: "Warning", val: "WARNING" },
              { label: "Info", val: "INFO" },
            ].map((sev) => (
              <button
                key={sev.val}
                onClick={() => setSeverityFilter(sev.val)}
                className={`px-2.5 py-1 rounded-md text-[11px] font-medium transition-all ${
                  severityFilter === sev.val
                    ? "bg-emerald-500/15 text-emerald-700 dark:text-emerald-400 border border-emerald-500/30 font-semibold"
                    : "bg-slate-100 dark:bg-slate-800/60 text-slate-600 dark:text-slate-400 border border-slate-200 dark:border-slate-700"
                }`}
              >
                {sev.label}
              </button>
            ))}
          </div>
        </div>
      )}

      {/* 3. Issues Content Area */}
      {!hasData || displayIssues.length === 0 ? (
        /* Empty State */
        <div className="py-14 px-6 flex flex-col items-center justify-center text-center space-y-3">
          <div className="h-14 w-14 rounded-2xl bg-emerald-50 dark:bg-emerald-500/10 border border-emerald-200 dark:border-emerald-500/20 flex items-center justify-center text-emerald-600 dark:text-emerald-400">
            <PackageOpen className="w-7 h-7" />
          </div>
          <div className="max-w-md space-y-1">
            <h4 className="text-sm font-bold text-slate-800 dark:text-slate-200">
              {hasData ? "No Quality Issues Detected" : "No Product Catalog Scanned Yet"}
            </h4>
            <p className="text-xs text-slate-500 dark:text-slate-400 leading-relaxed">
              {hasData
                ? "Your product catalog currently meets all quality checks with no flagged issues."
                : "Import a product CSV or load sample fixtures to scan for missing specifications, vague titles, and formatting discrepancies."}
            </p>
          </div>

          <div className="pt-2 flex items-center space-x-3">
            {onSeedCatalog && (
              <button
                onClick={onSeedCatalog}
                className="px-4 py-2 rounded-xl bg-slate-100 hover:bg-slate-200 dark:bg-slate-800 dark:hover:bg-slate-700 text-slate-700 dark:text-slate-200 border border-slate-200 dark:border-slate-700 text-xs font-semibold flex items-center space-x-2 transition-all"
              >
                <span>Load Sample Catalog</span>
              </button>
            )}
            {onTriggerAudit && (
              <button
                onClick={onTriggerAudit}
                className="px-4 py-2 rounded-xl bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-semibold flex items-center space-x-2 shadow-sm transition-all"
              >
                <Play className="w-4 h-4" />
                <span>Scan Product Quality</span>
              </button>
            )}
          </div>
        </div>
      ) : (
        /* Responsive Table */
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="bg-slate-100 dark:bg-slate-950/60 text-slate-600 dark:text-slate-400 border-b border-slate-200 dark:border-slate-800 text-[11px] uppercase tracking-wider">
              <tr>
                <th className="py-3 px-4 font-semibold">Product Field</th>
                <th className="py-3 px-4 font-semibold">Severity</th>
                <th className="py-3 px-4 font-semibold">Found in Catalog</th>
                <th className="py-3 px-4 font-semibold">Detected Issue & Fix</th>
                <th className="py-3 px-4 text-right font-semibold">Action</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-200 dark:divide-slate-800/80">
              {filteredIssues.map((item, index) => {
                const issueId = getIssueId(item, index);
                const currentDecision = decisions[issueId];

                return (
                  <tr
                    key={issueId}
                    className={`transition-colors ${
                      currentDecision === "acknowledged"
                        ? "bg-emerald-50/50 dark:bg-emerald-950/15"
                        : currentDecision === "dismissed"
                        ? "bg-slate-50/60 dark:bg-slate-900/40 opacity-70"
                        : "hover:bg-slate-50 dark:hover:bg-slate-800/30"
                    }`}
                  >
                    {/* Field Name */}
                    <td className="py-3.5 px-4">
                      <span className="font-semibold text-slate-800 dark:text-slate-200 block">
                        {formatFieldName(item.field_path)}
                      </span>
                      <span className="font-mono text-[10px] text-slate-400 dark:text-slate-500">
                        {item.field_path}
                      </span>
                    </td>

                    {/* Severity Badge */}
                    <td className="py-3.5 px-4">
                      {item.severity === "CRITICAL" ? (
                        <span className="inline-flex items-center space-x-1 text-[10px] font-bold text-rose-700 dark:text-rose-400 bg-rose-50 dark:bg-rose-500/10 border border-rose-200 dark:border-rose-500/20 px-2 py-0.5 rounded-full">
                          <ShieldAlert className="w-3 h-3" />
                          <span>Critical</span>
                        </span>
                      ) : item.severity === "WARNING" ? (
                        <span className="inline-flex items-center space-x-1 text-[10px] font-bold text-amber-700 dark:text-amber-400 bg-amber-50 dark:bg-amber-500/10 border border-amber-200 dark:border-amber-500/20 px-2 py-0.5 rounded-full">
                          <AlertTriangle className="w-3 h-3" />
                          <span>Warning</span>
                        </span>
                      ) : (
                        <span className="inline-flex items-center space-x-1 text-[10px] font-bold text-blue-700 dark:text-blue-400 bg-blue-50 dark:bg-blue-500/10 border border-blue-200 dark:border-blue-500/20 px-2 py-0.5 rounded-full">
                          <span>Info</span>
                        </span>
                      )}
                    </td>

                    {/* Found In Catalog Evidence */}
                    <td className="py-3.5 px-4 font-mono text-slate-700 dark:text-slate-300 max-w-xs truncate">
                      {item.evidence || "—"}
                    </td>

                    {/* Issue Description */}
                    <td className="py-3.5 px-4 text-slate-700 dark:text-slate-300 max-w-md leading-relaxed">
                      {item.message}
                    </td>

                    {/* Action Buttons */}
                    <td className="py-3.5 px-4 text-right">
                      <div className="flex items-center justify-end space-x-1.5">
                        <button
                          type="button"
                          onClick={(e) => {
                            e.preventDefault();
                            e.stopPropagation();
                            handleDecision(issueId, "acknowledged");
                          }}
                          className={`px-3 py-1.5 rounded-lg border text-xs font-semibold flex items-center space-x-1.5 transition-all shadow-sm ${
                            currentDecision === "acknowledged"
                              ? "bg-emerald-600 text-white border-emerald-600 dark:bg-emerald-600 dark:text-white dark:border-emerald-500 shadow-md ring-2 ring-emerald-500/20"
                              : "bg-slate-100 hover:bg-slate-200 dark:bg-slate-800 dark:hover:bg-slate-700 text-slate-700 dark:text-slate-200 hover:text-emerald-700 dark:hover:text-emerald-400 border-slate-200 dark:border-slate-700"
                          }`}
                          title="Acknowledge issue"
                        >
                          <Check className={`w-3.5 h-3.5 ${currentDecision === "acknowledged" ? "stroke-[2.5]" : ""}`} />
                          <span>{currentDecision === "acknowledged" ? "Acknowledged" : "Acknowledge"}</span>
                        </button>

                        <button
                          type="button"
                          onClick={(e) => {
                            e.preventDefault();
                            e.stopPropagation();
                            handleDecision(issueId, "dismissed");
                          }}
                          className={`px-3 py-1.5 rounded-lg border text-xs font-semibold flex items-center space-x-1.5 transition-all shadow-sm ${
                            currentDecision === "dismissed"
                              ? "bg-rose-600 text-white border-rose-600 dark:bg-rose-600 dark:text-white dark:border-rose-500 shadow-md ring-2 ring-rose-500/20"
                              : "bg-slate-100 hover:bg-slate-200 dark:bg-slate-800 dark:hover:bg-slate-700 text-slate-700 dark:text-slate-200 hover:text-rose-700 dark:hover:text-rose-400 border-slate-200 dark:border-slate-700"
                          }`}
                          title="Dismiss notice"
                        >
                          <X className={`w-3.5 h-3.5 ${currentDecision === "dismissed" ? "stroke-[2.5]" : ""}`} />
                          <span>{currentDecision === "dismissed" ? "Dismissed" : "Dismiss"}</span>
                        </button>
                      </div>
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}
    </div>
  );
}
