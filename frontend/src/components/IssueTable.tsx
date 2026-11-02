"use client";

import React, { useState } from "react";
import { 
  Check, 
  X, 
  ShieldAlert, 
  AlertTriangle, 
  PackageOpen,
  Play,
  Search,
  Filter,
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
  const [decisions, setDecisions] = useState<Record<string, "approved" | "rejected" | null>>({});
  const [searchQuery, setSearchQuery] = useState<string>("");
  const [severityFilter, setSeverityFilter] = useState<string>("ALL");

  const displayIssues = issues.length > 0 ? issues : (hasData ? [
    {
      id: "1",
      audit_result_id: "ar-001",
      rule_id: "clarity.vague_wording",
      field_path: "title",
      severity: "WARNING" as const,
      evidence: "Wireless Earbuds 123",
      message: "Title is too generic: add verified color, model and connectivity details.",
      created_at: new Date().toISOString(),
    },
    {
      id: "2",
      audit_result_id: "ar-001",
      rule_id: "completeness.category_critical_attributes",
      field_path: "attributes.battery_life",
      severity: "CRITICAL" as const,
      evidence: "[not provided]",
      message: "Battery life specification is missing; important for customer purchasing decision.",
      created_at: new Date().toISOString(),
    },
    {
      id: "3",
      audit_result_id: "ar-001",
      rule_id: "accuracy.malformed_units",
      field_path: "attributes.dimensions",
      severity: "WARNING" as const,
      evidence: "Found: '12cm'",
      message: "Missing space between number and unit (use '12 cm').",
      created_at: new Date().toISOString(),
    },
    {
      id: "4",
      audit_result_id: "ar-001",
      rule_id: "clarity.vague_wording",
      field_path: "description",
      severity: "WARNING" as const,
      evidence: "“Great sound. Best quality.”",
      message: "Marketing hype with no details; replace with clear product benefits.",
      created_at: new Date().toISOString(),
    },
  ] : []);

  const handleDecision = (id: string, action: "approved" | "rejected") => {
    setDecisions((prev) => ({ ...prev, [id]: action }));
  };

  const filteredIssues = displayIssues.filter((item) => {
    const matchesSearch =
      searchQuery === "" ||
      item.field_path.toLowerCase().includes(searchQuery.toLowerCase()) ||
      item.message.toLowerCase().includes(searchQuery.toLowerCase()) ||
      item.evidence.toLowerCase().includes(searchQuery.toLowerCase());
    const matchesSeverity =
      severityFilter === "ALL" || item.severity === severityFilter;
    return matchesSearch && matchesSeverity;
  });

  return (
    <div className="bg-white dark:bg-slate-900/60 border border-slate-200 dark:border-slate-800 rounded-xl overflow-hidden shadow-sm transition-colors">
      <div className="p-4 border-b border-slate-200 dark:border-slate-800 flex flex-col sm:flex-row sm:items-center justify-between gap-3 bg-slate-50/70 dark:bg-slate-950/30">
        <div>
          <h3 className="font-semibold text-slate-900 dark:text-slate-100 text-sm">
            Detected Catalog Issues
          </h3>
          <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
            {hasData
              ? `${displayIssues.length} items flagged during catalog quality scan`
              : "Awaiting catalog import to scan for issues"}
          </p>
        </div>

        <div className="flex items-center space-x-2">
          {onTriggerAudit && (
            <button
              onClick={onTriggerAudit}
              className="px-3 py-1.5 rounded-lg bg-slate-100 hover:bg-slate-200 dark:bg-slate-800 dark:hover:bg-slate-700 text-emerald-700 dark:text-emerald-400 text-xs font-semibold border border-slate-200 dark:border-slate-700 flex items-center space-x-1.5 transition-all"
            >
              <Play className="w-3.5 h-3.5 fill-emerald-600 dark:fill-emerald-400 text-emerald-600 dark:text-emerald-400" />
              <span>Re-Scan Quality</span>
            </button>
          )}
        </div>
      </div>

      {/* Filter and Search Bar */}
      {hasData && displayIssues.length > 0 && (
        <div className="p-3 border-b border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-950/40 flex flex-col sm:flex-row sm:items-center justify-between gap-2 text-xs">
          <div className="relative flex-1 max-w-sm">
            <Search className="w-3.5 h-3.5 absolute left-3 top-2.5 text-slate-400" />
            <input
              type="text"
              value={searchQuery}
              onChange={(e) => setSearchQuery(e.target.value)}
              placeholder="Search issues by field, detail or rule..."
              className="w-full pl-8 pr-3 py-1.5 rounded-lg bg-slate-50 dark:bg-slate-900 border border-slate-200 dark:border-slate-800 text-xs text-slate-800 dark:text-slate-200 focus:outline-none focus:border-emerald-500"
            />
          </div>

          <div className="flex items-center space-x-1.5">
            <span className="text-slate-400 text-[11px] font-medium mr-1">Severity:</span>
            {["ALL", "CRITICAL", "WARNING"].map((sev) => (
              <button
                key={sev}
                onClick={() => setSeverityFilter(sev)}
                className={`px-2 py-0.5 rounded text-[11px] font-medium transition-all ${
                  severityFilter === sev
                    ? "bg-emerald-500/15 text-emerald-700 dark:text-emerald-400 border border-emerald-500/30 font-semibold"
                    : "bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-400 border border-slate-200 dark:border-slate-700"
                }`}
              >
                {sev === "ALL" ? "All Severities" : sev}
              </button>
            ))}
          </div>
        </div>
      )}

      {!hasData || displayIssues.length === 0 ? (
        /* Clean Production-Grade Empty State */
        <div className="py-14 px-6 flex flex-col items-center justify-center text-center space-y-3">
          <div className="h-12 w-12 rounded-xl bg-slate-100 dark:bg-slate-800/80 border border-slate-200 dark:border-slate-700/60 flex items-center justify-center text-slate-500">
            <PackageOpen className="w-6 h-6" />
          </div>
          <div className="max-w-md space-y-1">
            <h4 className="text-sm font-semibold text-slate-800 dark:text-slate-200">No Catalog Scanned Yet</h4>
            <p className="text-xs text-slate-500 dark:text-slate-400 leading-relaxed">
              Import a product CSV or load sample demo fixtures to scan for missing details, clarity issues, and formatting discrepancies.
            </p>
          </div>

          <div className="pt-2 flex items-center space-x-3">
            {onSeedCatalog && (
              <button
                onClick={onSeedCatalog}
                className="px-4 py-2 rounded-lg bg-slate-100 hover:bg-slate-200 dark:bg-slate-800 dark:hover:bg-slate-700 text-slate-700 dark:text-slate-200 border border-slate-200 dark:border-slate-700 text-xs font-semibold flex items-center space-x-2 transition-all"
              >
                <span>Load Sample Catalog</span>
              </button>
            )}
            {onTriggerAudit && (
              <button
                onClick={onTriggerAudit}
                className="px-4 py-2 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-semibold flex items-center space-x-2 shadow-sm transition-all"
              >
                <Play className="w-4 h-4" />
                <span>Scan Product Quality</span>
              </button>
            )}
          </div>
        </div>
      ) : (
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs">
            <thead className="bg-slate-100 dark:bg-slate-950/60 text-slate-600 dark:text-slate-400 border-b border-slate-200 dark:border-slate-800 text-[11px] uppercase tracking-wider">
              <tr>
                <th className="py-3 px-4 font-semibold">Product Field</th>
                <th className="py-3 px-4 font-semibold">Severity</th>
                <th className="py-3 px-4 font-semibold">Found in Catalog</th>
                <th className="py-3 px-4 font-semibold">Issue & Recommendation</th>
                <th className="py-3 px-4 text-right font-semibold">Status</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-200 dark:divide-slate-800/80">
              {filteredIssues.map((item) => {
                const currentDecision = decisions[item.id];

                return (
                  <tr key={item.id} className="hover:bg-slate-50 dark:hover:bg-slate-800/30 transition-colors">
                    <td className="py-3.5 px-4 font-mono font-semibold text-slate-800 dark:text-slate-200">
                      {item.field_path}
                    </td>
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
                    <td className="py-3.5 px-4 font-mono text-slate-700 dark:text-slate-300">
                      {item.evidence}
                    </td>
                    <td className="py-3.5 px-4 text-slate-700 dark:text-slate-300">
                      {item.message}
                    </td>
                    <td className="py-3.5 px-4 text-right">
                      <div className="flex items-center justify-end space-x-1.5">
                        <button
                          onClick={() => handleDecision(item.id, "approved")}
                          className={`px-2.5 py-1 rounded-md border text-xs flex items-center space-x-1 transition-all ${
                            currentDecision === "approved"
                              ? "bg-emerald-600 text-white border-emerald-600 font-semibold"
                              : "bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300 hover:text-emerald-700 dark:hover:text-emerald-400 border-slate-200 dark:border-slate-700"
                          }`}
                        >
                          <Check className="w-3 h-3" />
                          <span>Acknowledge</span>
                        </button>
                        <button
                          onClick={() => handleDecision(item.id, "rejected")}
                          className={`px-2.5 py-1 rounded-md border text-xs flex items-center space-x-1 transition-all ${
                            currentDecision === "rejected"
                              ? "bg-rose-600 text-white border-rose-600 font-semibold"
                              : "bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300 hover:text-rose-700 dark:hover:text-rose-400 border-slate-200 dark:border-slate-700"
                          }`}
                        >
                          <X className="w-3 h-3" />
                          <span>Dismiss</span>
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
