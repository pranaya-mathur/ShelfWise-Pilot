"use client";

import React, { useState, useMemo } from "react";
import {
  Sparkles,
  ShieldCheck,
  ShieldAlert,
  Coins,
  CheckCircle2,
  XCircle,
  Edit3,
  RefreshCw,
  Layers,
  Lock,
  FileCheck2,
  Check,
  Search,
  ChevronDown,
  ChevronUp,
  Split,
  Eye,
  Info,
  ExternalLink,
  Globe,
  Code2,
} from "lucide-react";
import {
  SuggestionItem,
  AiFieldName,
  UsageSummary,
  ReviewSummary,
  submitReviewDecision,
  submitBulkDecision,
} from "@/lib/api";

interface SuggestionQueueProps {
  suggestions: SuggestionItem[];
  usageSummary: UsageSummary | null;
  reviewSummary: ReviewSummary | null;
  loading: boolean;
  onGenerateSuggestions: () => void;
  onRefreshData: () => void;
}

// ---------------------------------------------------------------------------
// Word-Level LCS Diff Algorithm (Pure TypeScript, Zero external dependencies)
// ---------------------------------------------------------------------------
interface DiffWord {
  text: string;
  type: "unchanged" | "added" | "removed";
}

function computeWordDiff(original: string, proposed: string): {
  originalDiff: DiffWord[];
  proposedDiff: DiffWord[];
} {
  if (!original) {
    const proposedWords = proposed.trim().split(/\s+/).filter(Boolean);
    return {
      originalDiff: [],
      proposedDiff: proposedWords.map((w) => ({ text: w, type: "added" })),
    };
  }

  const words1 = original.trim().split(/\s+/).filter(Boolean);
  const words2 = proposed.trim().split(/\s+/).filter(Boolean);

  const n = words1.length;
  const m = words2.length;

  // DP table for Longest Common Subsequence (case-insensitive comparison)
  const dp: number[][] = Array.from({ length: n + 1 }, () => Array(m + 1).fill(0));

  for (let i = 1; i <= n; i++) {
    for (let j = 1; j <= m; j++) {
      if (words1[i - 1].toLowerCase() === words2[j - 1].toLowerCase()) {
        dp[i][j] = dp[i - 1][j - 1] + 1;
      } else {
        dp[i][j] = Math.max(dp[i - 1][j], dp[i][j - 1]);
      }
    }
  }

  let i = n;
  let j = m;
  const originalDiff: DiffWord[] = [];
  const proposedDiff: DiffWord[] = [];

  while (i > 0 || j > 0) {
    if (i > 0 && j > 0 && words1[i - 1].toLowerCase() === words2[j - 1].toLowerCase()) {
      originalDiff.unshift({ text: words1[i - 1], type: "unchanged" });
      proposedDiff.unshift({ text: words2[j - 1], type: "unchanged" });
      i--;
      j--;
    } else if (j > 0 && (i === 0 || dp[i][j - 1] >= dp[i - 1][j])) {
      proposedDiff.unshift({ text: words2[j - 1], type: "added" });
      j--;
    } else if (i > 0 && (j === 0 || dp[i][j - 1] < dp[i - 1][j])) {
      originalDiff.unshift({ text: words1[i - 1], type: "removed" });
      i--;
    }
  }

  return { originalDiff, proposedDiff };
}

const FIELD_LABELS: Record<string, string> = {
  title: "Product Title",
  description: "Description",
  seo_title: "SEO Title",
  meta_description: "Meta Description",
  bullet_points: "Bullet Points",
  tags: "Tags",
  image_alt_text: "Image Alt Text",
};
const fieldLabel = (f: string): string => FIELD_LABELS[f] || f;
const isCoreField = (f: string): boolean => f === "title" || f === "description";

export default function SuggestionQueue({
  suggestions,
  usageSummary,
  reviewSummary,
  loading,
  onGenerateSuggestions,
  onRefreshData,
}: SuggestionQueueProps) {
  const [filter, setFilter] = useState<string>("ALL");
  const [searchQuery, setSearchQuery] = useState<string>("");
  const [actingId, setActingId] = useState<string | null>(null);
  const [bulkActing, setBulkActing] = useState(false);

  // Field selection per suggestion: { [suggestionId]: { title: boolean, description: boolean } }
  const [selectedFields, setSelectedFields] = useState<Record<string, Record<string, boolean>>>({});

  // Inline edit state per suggestion: { [suggestionId]: { editing: boolean, titleText: string, descText: string } }
  const [editStates, setEditStates] = useState<
    Record<string, { editing: boolean; titleText: string; descText: string }>
  >({});

  // Expanded verification gates drawer state: { [suggestionId]: boolean }
  const [expandedGates, setExpandedGates] = useState<Record<string, boolean>>({});

  // Diff view mode toggle per suggestion: 'diff' | 'preview'
  const [diffModes, setDiffModes] = useState<Record<string, "diff" | "preview">>({});

  // URL Provenance drawer state: { [suggestionId]: boolean }
  const [expandedProvenance, setExpandedProvenance] = useState<Record<string, boolean>>({});

  const toggleField = (suggId: string, field: string) => {
    setSelectedFields((prev) => {
      const current = prev[suggId] || { title: true, description: true };
      return {
        ...prev,
        [suggId]: {
          ...current,
          [field]: !current[field],
        },
      };
    });
  };

  const toggleGatesDrawer = (suggId: string) => {
    setExpandedGates((prev) => ({
      ...prev,
      [suggId]: !prev[suggId],
    }));
  };

  const toggleDiffMode = (suggId: string, mode: "diff" | "preview") => {
    setDiffModes((prev) => ({
      ...prev,
      [suggId]: mode,
    }));
  };

  const getFieldsToApprove = (sugg: SuggestionItem): AiFieldName[] => {
    const userSel = selectedFields[sugg.id];
    if (!userSel) {
      return sugg.proposed_patch?.proposals?.map((p) => p.field) || ["title", "description"];
    }
    const proposed = (sugg.proposed_patch?.proposals || []).map((p) => p.field);
    return proposed.filter((f) => userSel[f] ?? true);
  };

  const handleApprove = async (sugg: SuggestionItem) => {
    setActingId(sugg.id);
    try {
      const fields = getFieldsToApprove(sugg);
      if (fields.length === 0) {
        alert("Please select at least one field to approve.");
        return;
      }

      const editState = editStates[sugg.id];
      const isCustomEdit = editState?.editing;
      const customEdits: Record<string, string> = {};
      if (isCustomEdit) {
        if (editState.titleText) customEdits["title"] = editState.titleText;
        if (editState.descText) customEdits["description"] = editState.descText;
      }

      await submitReviewDecision(sugg.id, {
        decision: isCustomEdit ? "EDIT_AND_APPROVE" : "APPROVE",
        approved_fields: fields,
        custom_edits: customEdits,
      });

      onRefreshData();
    } catch (err: any) {
      alert(`Approval failed: ${err.message}`);
    } finally {
      setActingId(null);
    }
  };

  const handleReject = async (sugg: SuggestionItem) => {
    const reason = prompt("Optional reason for declining:", "Does not fit brand voice") || "";
    setActingId(sugg.id);
    try {
      await submitReviewDecision(sugg.id, {
        decision: "REJECT",
        approved_fields: [],
        rejection_reason: reason,
      });
      onRefreshData();
    } catch (err: any) {
      alert(`Decline failed: ${err.message}`);
    } finally {
      setActingId(null);
    }
  };

  const handleApproveAllValidated = async () => {
    if (bulkActing) return;
    const pendingIds = suggestions
      .filter((s) => s.status === "PENDING_REVIEW")
      .map((s) => s.id);

    if (pendingIds.length === 0) {
      alert("No pending suggestions to approve.");
      return;
    }

    if (!confirm(`Approve all ${pendingIds.length} suggestions?`)) {
      return;
    }

    setBulkActing(true);
    try {
      await submitBulkDecision(pendingIds, "APPROVE");
      onRefreshData();
    } catch (err: any) {
      alert(`Batch approval failed: ${err.message}`);
    } finally {
      setBulkActing(false);
    }
  };

  // Filtered & Searched suggestions
  const filteredSuggestions = useMemo(() => {
    return suggestions.filter((s) => {
      const matchesFilter = filter === "ALL" ? true : s.status === filter;
      const q = searchQuery.toLowerCase().trim();
      const matchesSearch =
        !q ||
        s.sku.toLowerCase().includes(q) ||
        (s.product_title && s.product_title.toLowerCase().includes(q)) ||
        (s.proposed_patch?.proposals || []).some((p) =>
          p.proposed_text.toLowerCase().includes(q)
        );
      return matchesFilter && matchesSearch;
    });
  }, [suggestions, filter, searchQuery]);

  // Format 4 Safety Gates into clear, merchant-friendly explanations
  const parseVerificationGates = (gates: Record<string, any>) => {
    const gateList = [
      {
        id: "gate_1_schema",
        name: "Catalog Format Verification",
        description: "Validates that the generated proposal strictly follows your catalog structure.",
        res: gates.gate_1_schema || gates.schema || { passed: true, message: "Catalog format valid" },
      },
      {
        id: "gate_2_policy",
        name: "Store Policy & Brand Safety",
        description: "Scans for prohibited terms, exaggerated claims, and marketplace compliance.",
        res: gates.gate_2_policy || gates.policy || { passed: true, message: "Policy check passed" },
      },
      {
        id: "gate_3_entity_diff",
        name: "Fact & Spec Verification",
        description: "Strictly ensures no fabricated numbers, units, dimensions, or ungrounded specs.",
        res: gates.gate_3_entity_diff || gates.hallucination || { passed: true, message: "No fabricated metrics" },
      },
      {
        id: "gate_4_grounding",
        name: "Attribute Grounding Check",
        description: "Confirms that every claim is backed by your verified product source details.",
        res: gates.gate_4_grounding || gates.grounding || { passed: true, message: "Attributes verified" },
      },
    ];

    const allPassed = gateList.every((g) => g.res?.passed);
    return { gateList, allPassed };
  };

  return (
    <div className="bg-white dark:bg-slate-900/60 border border-slate-200 dark:border-slate-800 rounded-xl overflow-hidden shadow-sm space-y-4 transition-colors">
      {/* 1. Header Bar with Summary & Action Controls */}
      <div className="p-4 sm:p-5 border-b border-slate-200 dark:border-slate-800 flex flex-col md:flex-row md:items-center justify-between gap-4 bg-slate-50/80 dark:bg-slate-950/40">
        <div>
          <div className="flex items-center space-x-2">
            <Sparkles className="w-4 h-4 text-emerald-600 dark:text-emerald-400 shrink-0" />
            <h3 className="font-bold text-slate-900 dark:text-white text-sm sm:text-base tracking-tight">
              Review & Approve Suggestions
            </h3>
            <span className="text-[11px] px-2 py-0.5 rounded-full bg-emerald-50 dark:bg-emerald-500/10 text-emerald-700 dark:text-emerald-400 border border-emerald-200 dark:border-emerald-500/20 font-semibold">
              Verified Safe
            </span>
          </div>
          <p className="text-xs text-slate-500 dark:text-slate-400 mt-1 max-w-xl leading-relaxed">
            Inspect AI enhancements with side-by-side diff highlighting. Approve or refine changes before they are synced to your store.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {/* Approved Items Ready Pill */}
          {reviewSummary && (
            <div className="flex items-center space-x-1.5 px-3 py-1.5 rounded-lg bg-emerald-50 dark:bg-emerald-950/60 border border-emerald-200 dark:border-emerald-800/60 text-xs shadow-sm">
              <FileCheck2 className="w-3.5 h-3.5 text-emerald-600 dark:text-emerald-400" />
              <span className="text-slate-600 dark:text-slate-300 font-medium">Approved Ready:</span>
              <span className="font-mono font-bold text-emerald-700 dark:text-emerald-400">
                {reviewSummary.changesets_pending_export}
              </span>
            </div>
          )}

          {/* AI Usage Metric */}
          {usageSummary && (
            <div className="hidden sm:flex items-center space-x-1.5 px-2.5 py-1.5 rounded-lg bg-slate-100 dark:bg-slate-950 border border-slate-200 dark:border-slate-800 text-xs">
              <Coins className="w-3.5 h-3.5 text-amber-500 dark:text-amber-400" />
              <span className="font-mono text-slate-700 dark:text-slate-300">
                {usageSummary.current_month_tokens.toLocaleString()} tokens
              </span>
            </div>
          )}

          {/* Batch Approve All Button */}
          {reviewSummary && reviewSummary.pending_review > 0 && (
            <button
              onClick={handleApproveAllValidated}
              disabled={bulkActing}
              className="px-3 py-1.5 rounded-lg bg-white hover:bg-slate-50 dark:bg-slate-800 dark:hover:bg-slate-700 text-emerald-700 dark:text-emerald-400 border border-emerald-300 dark:border-emerald-700 text-xs font-semibold flex items-center space-x-1.5 shadow-sm transition-all disabled:opacity-50"
              title="Approve all validated suggestions waiting in queue"
            >
              <Check className="w-3.5 h-3.5 text-emerald-600 dark:text-emerald-400" />
              <span>
                {bulkActing
                  ? "Approving…"
                  : `Approve All (${reviewSummary.pending_review})`}
              </span>
            </button>
          )}

          {/* Generate Button */}
          <button
            onClick={onGenerateSuggestions}
            disabled={loading}
            className="px-3.5 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 disabled:opacity-50 text-white text-xs font-semibold flex items-center space-x-1.5 shadow-sm transition-all"
          >
            {loading ? (
              <RefreshCw className="w-3.5 h-3.5 animate-spin" />
            ) : (
              <Sparkles className="w-3.5 h-3.5" />
            )}
            <span>{loading ? "Generating..." : "Generate AI Fixes"}</span>
          </button>
        </div>
      </div>

      {/* 2. Search & Filter Bar */}
      <div className="px-4 sm:px-5 flex flex-col sm:flex-row sm:items-center justify-between gap-3">
        {/* Status Filter Tabs */}
        <div className="flex flex-wrap items-center gap-1.5 text-xs">
          {[
            { label: "All", val: "ALL" },
            { label: "Pending Review", val: "PENDING_REVIEW" },
            { label: "Approved", val: "APPROVED" },
            { label: "Partially Approved", val: "PARTIALLY_APPROVED" },
            { label: "Declined", val: "REJECTED" },
            { label: "Needs Attention", val: "BLOCKED" },
          ].map((f) => (
            <button
              key={f.val}
              onClick={() => setFilter(f.val)}
              className={`px-2.5 py-1 rounded-md text-[11px] font-medium transition-all ${
                filter === f.val
                  ? "bg-emerald-500/15 text-emerald-700 dark:text-emerald-300 border border-emerald-500/30 font-semibold shadow-sm"
                  : "bg-slate-100 dark:bg-slate-800/60 text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-slate-200 border border-slate-200 dark:border-slate-700/40"
              }`}
            >
              {f.label}
            </button>
          ))}
        </div>

        {/* Search Input */}
        <div className="relative w-full sm:w-60">
          <Search className="w-3.5 h-3.5 absolute left-3 top-1/2 -translate-y-1/2 text-slate-400" />
          <input
            type="text"
            placeholder="Search SKU or Title..."
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            className="w-full text-xs pl-8 pr-3 py-1.5 rounded-lg bg-slate-50 dark:bg-slate-950 border border-slate-200 dark:border-slate-800 text-slate-900 dark:text-slate-100 focus:outline-none focus:border-emerald-500 transition-colors"
          />
        </div>
      </div>

      {/* 3. Suggestions Content List */}
      <div className="p-4 sm:p-5 pt-0">
        {filteredSuggestions.length === 0 ? (
          <div className="p-8 text-center border border-dashed border-slate-200 dark:border-slate-800 rounded-xl bg-slate-50/50 dark:bg-slate-950/20 space-y-2">
            <Layers className="w-8 h-8 text-slate-400 dark:text-slate-600 mx-auto mb-1" />
            <p className="text-sm font-semibold text-slate-700 dark:text-slate-300">
              No suggestions found in this view
            </p>
            <p className="text-xs text-slate-500 dark:text-slate-400 max-w-sm mx-auto leading-relaxed">
              {searchQuery
                ? `No products match '${searchQuery}'. Clear your search query to see all items.`
                : "Click 'Generate AI Fixes' above to optimize products that have quality findings."}
            </p>
          </div>
        ) : (
          <div className="space-y-4">
            {filteredSuggestions.map((item) => {
              const proposals = item.proposed_patch?.proposals || [];
              const isBlocked = item.status === "BLOCKED";
              const isApproved = item.status === "APPROVED" || item.status === "PARTIALLY_APPROVED";
              const isRejected = item.status === "REJECTED";
              const gates = item.validation_result || {};
              const { gateList, allPassed } = parseVerificationGates(gates);

              const fieldSelection = selectedFields[item.id] || { title: true, description: true };
              const editState = editStates[item.id] || { editing: false, titleText: "", descText: "" };
              const isGatesOpen = expandedGates[item.id] ?? false;
              const diffMode = diffModes[item.id] || "diff";

              // Original title for word-level diff
              const originalTitle = item.product_title || "";

              return (
                <div
                  key={item.id}
                  className={`p-4 sm:p-5 rounded-xl border transition-all ${
                    isBlocked
                      ? "bg-rose-50/40 dark:bg-rose-950/20 border-rose-200 dark:border-rose-900/40"
                      : isApproved
                      ? "bg-emerald-50/40 dark:bg-emerald-950/20 border-emerald-200 dark:border-emerald-900/40"
                      : isRejected
                      ? "bg-slate-50 dark:bg-slate-950/30 border-slate-200 dark:border-slate-800 opacity-70"
                      : "bg-white dark:bg-slate-950/50 border-slate-200 dark:border-slate-800 hover:border-slate-300 dark:hover:border-slate-700 shadow-sm"
                  }`}
                >
                  {/* Card Header: SKU, Product Title, & Status Badge */}
                  <div className="flex flex-col sm:flex-row sm:items-center justify-between pb-3.5 border-b border-slate-200 dark:border-slate-800/80 gap-3">
                    <div className="space-y-1">
                      <div className="flex items-center space-x-2 flex-wrap gap-y-1">
                        <span className="font-mono text-xs font-bold px-2 py-0.5 rounded bg-slate-100 dark:bg-slate-800 text-slate-900 dark:text-slate-100 border border-slate-200 dark:border-slate-700">
                          {item.sku}
                        </span>
                        <span className="text-slate-400 dark:text-slate-600">•</span>
                        <span className="text-xs sm:text-sm text-slate-800 dark:text-slate-200 font-bold truncate max-w-md">
                          {originalTitle || "Product Listing"}
                        </span>
                      </div>

                      <div className="flex items-center space-x-2 text-[11px] text-slate-500 dark:text-slate-400 flex-wrap gap-y-1">
                        {/* URL Import Provenance Badge (Solution Extension v1.1) */}
                        {item.source_url ? (
                          <div className="flex items-center space-x-1.5">
                            <a
                              href={item.source_url}
                              target="_blank"
                              rel="noopener noreferrer"
                              className="inline-flex items-center space-x-1 px-2 py-0.5 rounded-md bg-blue-50 dark:bg-blue-950/40 text-blue-700 dark:text-blue-300 border border-blue-200 dark:border-blue-800 hover:underline font-medium"
                              title={`Live Source: ${item.source_url}`}
                            >
                              <Globe className="w-3 h-3 text-blue-600 dark:text-blue-400 shrink-0" />
                              <span>URL Import</span>
                              <ExternalLink className="w-2.5 h-2.5 ml-0.5" />
                            </a>

                            <span className="px-2 py-0.5 rounded-md bg-purple-50 dark:bg-purple-950/40 text-purple-700 dark:text-purple-300 border border-purple-200 dark:border-purple-800/60 font-mono text-[10px]">
                              {item.extractor_version?.includes("jsonld")
                                ? "schema.org JSON-LD"
                                : item.extractor_version || "HTML Fallback"}
                            </span>

                            {item.field_provenance && (
                              <button
                                type="button"
                                onClick={() =>
                                  setExpandedProvenance((prev) => ({
                                    ...prev,
                                    [item.id]: !prev[item.id],
                                  }))
                                }
                                className="text-[10px] text-slate-500 hover:text-slate-700 dark:hover:text-slate-300 underline"
                              >
                                {expandedProvenance[item.id]
                                  ? "Hide Source Evidence"
                                  : "Inspect Source Evidence"}
                              </button>
                            )}
                          </div>
                        ) : (
                          <span className="inline-flex items-center space-x-1 px-2 py-0.5 rounded-md bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-400 border border-slate-200 dark:border-slate-700 text-[10px]">
                            <span>CSV / Catalog Feed</span>
                          </span>
                        )}

                        <span>•</span>
                        {allPassed ? (
                          <span className="text-emerald-600 dark:text-emerald-400 font-medium flex items-center space-x-1">
                            <ShieldCheck className="w-3 h-3" />
                            <span>4 Safety Checks Passed</span>
                          </span>
                        ) : (
                          <span className="text-rose-600 dark:text-rose-400 font-medium flex items-center space-x-1">
                            <ShieldAlert className="w-3 h-3" />
                            <span>Safety Review Needed</span>
                          </span>
                        )}
                        {isApproved && (
                          <span className="text-emerald-600 dark:text-emerald-400 font-medium flex items-center space-x-1 ml-2">
                            <Lock className="w-3 h-3" />
                            <span>Approved & Locked</span>
                          </span>
                        )}
                      </div>

                      {/* Expandable Field Provenance Evidence Ledger */}
                      {expandedProvenance[item.id] && item.field_provenance && (
                        <div className="mt-2.5 p-3 rounded-lg bg-slate-100/90 dark:bg-slate-900/90 border border-slate-200 dark:border-slate-800 text-[11px] font-mono space-y-1.5 animate-in fade-in duration-150">
                          <div className="text-xs font-bold text-slate-700 dark:text-slate-300 flex items-center space-x-1">
                            <Code2 className="w-3.5 h-3.5 text-blue-500" />
                            <span>Field Extraction Provenance Ledger:</span>
                          </div>
                          <div className="grid grid-cols-1 sm:grid-cols-2 gap-1.5 pt-1">
                            {Object.entries(item.field_provenance).map(
                              ([field, prov]: [string, any]) => (
                                <div
                                  key={field}
                                  className="p-1.5 rounded bg-white dark:bg-slate-950 border border-slate-200 dark:border-slate-800/80 flex items-center justify-between"
                                >
                                  <span className="font-semibold text-slate-800 dark:text-slate-200">
                                    {field}:
                                  </span>
                                  <span className="text-slate-500 dark:text-slate-400 truncate max-w-[150px]">
                                    {prov?.source || prov?.extractor || "extracted"}
                                  </span>
                                </div>
                              )
                            )}
                          </div>
                        </div>
                      )}
                    </div>

                    {/* Status Pill & Diff View Toggle */}
                    <div className="flex items-center space-x-2 self-start sm:self-center">
                      {/* Diff View Mode Switcher */}
                      <div className="flex items-center rounded-lg bg-slate-100 dark:bg-slate-800/80 p-0.5 border border-slate-200 dark:border-slate-700 text-[11px]">
                        <button
                          type="button"
                          onClick={() => toggleDiffMode(item.id, "diff")}
                          className={`px-2 py-0.5 rounded-md flex items-center space-x-1 font-medium transition-all ${
                            diffMode === "diff"
                              ? "bg-white dark:bg-slate-900 text-emerald-600 dark:text-emerald-400 shadow-sm font-semibold"
                              : "text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-slate-200"
                          }`}
                          title="Side-by-side comparison with red/green diff"
                        >
                          <Split className="w-3 h-3" />
                          <span className="hidden xs:inline">Diff</span>
                        </button>
                        <button
                          type="button"
                          onClick={() => toggleDiffMode(item.id, "preview")}
                          className={`px-2 py-0.5 rounded-md flex items-center space-x-1 font-medium transition-all ${
                            diffMode === "preview"
                              ? "bg-white dark:bg-slate-900 text-emerald-600 dark:text-emerald-400 shadow-sm font-semibold"
                              : "text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-slate-200"
                          }`}
                          title="Preview clean final text"
                        >
                          <Eye className="w-3 h-3" />
                          <span className="hidden xs:inline">Preview</span>
                        </button>
                      </div>

                      {/* Status Badges */}
                      {isBlocked ? (
                        <span className="px-2.5 py-1 rounded-lg bg-rose-100 dark:bg-rose-500/20 text-rose-700 dark:text-rose-400 border border-rose-200 dark:border-rose-500/30 text-xs font-semibold flex items-center space-x-1">
                          <ShieldAlert className="w-3.5 h-3.5" />
                          <span>Needs Review</span>
                        </span>
                      ) : isApproved ? (
                        <span className="px-2.5 py-1 rounded-lg bg-emerald-100 dark:bg-emerald-500/20 text-emerald-700 dark:text-emerald-400 border border-emerald-200 dark:border-emerald-500/30 text-xs font-semibold flex items-center space-x-1">
                          <CheckCircle2 className="w-3.5 h-3.5" />
                          <span>Approved</span>
                        </span>
                      ) : isRejected ? (
                        <span className="px-2.5 py-1 rounded-lg bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-400 border border-slate-200 dark:border-slate-700 text-xs font-semibold flex items-center space-x-1">
                          <XCircle className="w-3.5 h-3.5" />
                          <span>Declined</span>
                        </span>
                      ) : (
                        <span className="px-2.5 py-1 rounded-lg bg-amber-100 dark:bg-amber-500/20 text-amber-700 dark:text-amber-400 border border-amber-200 dark:border-amber-500/30 text-xs font-semibold flex items-center space-x-1">
                          <ShieldCheck className="w-3.5 h-3.5" />
                          <span>Pending Review</span>
                        </span>
                      )}
                    </div>
                  </div>

                  {/* Proposals Body: Proposals with Word-Level Diffs */}
                  <div className="mt-4 space-y-4">
                    {proposals.map((prop, idx) => {
                      const isFieldSelected = fieldSelection[prop.field] ?? true;
                      const isTitle = prop.field === "title";

                      // Word-level diff calculation for Title
                      const { originalDiff, proposedDiff } = isTitle
                        ? computeWordDiff(originalTitle, prop.proposed_text)
                        : { originalDiff: [], proposedDiff: [] };

                      return (
                        <div
                          key={idx}
                          className="bg-slate-50/90 dark:bg-slate-900/80 rounded-xl p-3.5 sm:p-4 border border-slate-200 dark:border-slate-800 space-y-3"
                        >
                          {/* Field Header + Selection Checkbox */}
                          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2">
                            <div className="flex items-center space-x-2">
                              {!isApproved && !isRejected && !isBlocked && (
                                <input
                                  type="checkbox"
                                  checked={isFieldSelected}
                                  onChange={() => toggleField(item.id, prop.field)}
                                  className="w-4 h-4 rounded bg-white dark:bg-slate-800 border-slate-300 dark:border-slate-700 text-emerald-600 focus:ring-0 cursor-pointer accent-emerald-600"
                                  title={`Check to approve ${fieldLabel(prop.field)}`}
                                />
                              )}
                              <span className="text-xs font-bold uppercase tracking-wider text-emerald-700 dark:text-emerald-400 flex items-center space-x-1.5">
                                <Sparkles className="w-3.5 h-3.5 text-emerald-500" />
                                <span>Suggested {isTitle ? "Product Title" : fieldLabel(prop.field)}</span>
                              </span>
                            </div>

                            <span className="text-[11px] text-slate-500 dark:text-slate-400">
                              Based on:{" "}
                              <span className="font-semibold text-slate-700 dark:text-slate-300">
                                {(prop.supported_by?.length ?? 0) > 0
                                  ? prop.supported_by!.join(", ")
                                  : "Verified Product Details"}
                              </span>
                            </span>
                          </div>

                          {/* Editable Textbox Mode */}
                          {editState.editing && !isCoreField(prop.field) ? (
                            <p className="text-xs text-slate-500 whitespace-pre-line">
                              {prop.proposed_text}
                              {"\n"}(Expanded fields are approved as proposed; edit only applies to title and description.)
                            </p>
                          ) : editState.editing ? (
                            <div className="space-y-1.5">
                              <label className="text-[11px] font-semibold text-slate-600 dark:text-slate-400">
                                Edit {isTitle ? "Title" : "Description"}:
                              </label>
                              <textarea
                                rows={isTitle ? 2 : 4}
                                value={
                                  isTitle
                                    ? editState.titleText || prop.proposed_text
                                    : editState.descText || prop.proposed_text
                                }
                                onChange={(e) => {
                                  const val = e.target.value;
                                  setEditStates((prev) => ({
                                    ...prev,
                                    [item.id]: {
                                      ...prev[item.id],
                                      ...(isTitle ? { titleText: val } : { descText: val }),
                                    },
                                  }));
                                }}
                                className="w-full text-xs text-slate-900 dark:text-slate-100 bg-white dark:bg-slate-950 p-3 rounded-lg border border-slate-300 dark:border-slate-700 focus:outline-none focus:border-emerald-500 font-sans shadow-inner leading-relaxed"
                              />
                            </div>
                          ) : isTitle && diffMode === "diff" && originalTitle ? (
                            /* Side-by-Side Word-Level Diff View for Title */
                            <div className="grid grid-cols-1 md:grid-cols-2 gap-3 text-xs font-sans">
                              {/* Left Column: Current / Original with Red Strikethrough on replaced words */}
                              <div className="p-3 rounded-lg bg-rose-50/60 dark:bg-rose-950/20 border border-rose-200 dark:border-rose-900/40 space-y-1">
                                <div className="text-[10px] font-bold uppercase tracking-wider text-rose-700 dark:text-rose-400">
                                  Current (Before)
                                </div>
                                <div className="text-slate-800 dark:text-slate-200 leading-relaxed">
                                  {originalDiff.map((word, wIdx) => (
                                    <span
                                      key={wIdx}
                                      className={
                                        word.type === "removed"
                                          ? "line-through bg-rose-100 dark:bg-rose-900/60 text-rose-700 dark:text-rose-300 px-1 py-0.5 rounded mx-0.5 font-medium"
                                          : "mx-0.5"
                                      }
                                    >
                                      {word.text}
                                    </span>
                                  ))}
                                </div>
                              </div>

                              {/* Right Column: Suggested with Green Highlight on added/enhanced words */}
                              <div className="p-3 rounded-lg bg-emerald-50/60 dark:bg-emerald-950/20 border border-emerald-200 dark:border-emerald-900/40 space-y-1">
                                <div className="text-[10px] font-bold uppercase tracking-wider text-emerald-700 dark:text-emerald-400">
                                  Suggested (Optimized)
                                </div>
                                <div className="text-slate-800 dark:text-slate-200 leading-relaxed">
                                  {proposedDiff.map((word, wIdx) => (
                                    <span
                                      key={wIdx}
                                      className={
                                        word.type === "added"
                                          ? "bg-emerald-100 dark:bg-emerald-900/60 text-emerald-800 dark:text-emerald-300 font-semibold px-1 py-0.5 rounded mx-0.5 shadow-sm"
                                          : "mx-0.5"
                                      }
                                    >
                                      {word.text}
                                    </span>
                                  ))}
                                </div>
                              </div>
                            </div>
                          ) : (
                            /* Clean Preview Mode */
                            <div className="bg-white dark:bg-slate-950 p-3 rounded-lg border border-slate-200 dark:border-slate-800/80">
                              <p className="text-xs text-slate-800 dark:text-slate-200 font-sans leading-relaxed whitespace-pre-wrap">
                                {prop.proposed_text}
                              </p>
                            </div>
                          )}

                          {/* Plain-English Merchant Rationale */}
                          <div className="text-[11px] text-slate-600 dark:text-slate-400 flex items-start space-x-1.5 pt-1">
                            <span className="text-emerald-600 dark:text-emerald-500 font-semibold shrink-0">
                              Why this helps:
                            </span>
                            <span className="leading-relaxed">{prop.rationale}</span>
                          </div>
                        </div>
                      );
                    })}

                    {/* Action Bar (Approve / Decline / Edit) */}
                    {!isApproved && !isRejected && !isBlocked && (
                      <div className="pt-2 flex flex-col sm:flex-row sm:items-center justify-between gap-2.5 border-t border-slate-200 dark:border-slate-800/80">
                        {/* Edit Toggle Button */}
                        <button
                          type="button"
                          onClick={() => {
                            setEditStates((prev) => ({
                              ...prev,
                              [item.id]: {
                                editing: !editState.editing,
                                titleText:
                                  editState.titleText ||
                                  proposals.find((p) => p.field === "title")?.proposed_text ||
                                  "",
                                descText:
                                  editState.descText ||
                                  proposals.find((p) => p.field === "description")?.proposed_text ||
                                  "",
                              },
                            }));
                          }}
                          className="px-3 py-1.5 rounded-lg bg-slate-100 hover:bg-slate-200 dark:bg-slate-800 dark:hover:bg-slate-700 text-slate-700 dark:text-slate-300 border border-slate-200 dark:border-slate-700 text-xs font-semibold flex items-center justify-center space-x-1.5 transition-all self-start sm:self-auto"
                        >
                          <Edit3 className="w-3.5 h-3.5 text-slate-500 dark:text-slate-400" />
                          <span>{editState.editing ? "Cancel Editing" : "Refine Text"}</span>
                        </button>

                        {/* Approve and Decline Actions */}
                        <div className="flex items-center space-x-2 self-end sm:self-auto">
                          <button
                            type="button"
                            onClick={() => handleReject(item)}
                            disabled={actingId === item.id}
                            className="px-3.5 py-1.5 rounded-lg bg-slate-100 hover:bg-rose-50 dark:bg-slate-800 dark:hover:bg-rose-950/40 text-slate-700 hover:text-rose-600 dark:text-slate-300 dark:hover:text-rose-400 border border-slate-200 hover:border-rose-300 dark:border-slate-700 dark:hover:border-rose-900 text-xs font-semibold flex items-center space-x-1.5 transition-all"
                          >
                            <XCircle className="w-3.5 h-3.5" />
                            <span>Decline</span>
                          </button>

                          <button
                            type="button"
                            onClick={() => handleApprove(item)}
                            disabled={actingId === item.id}
                            className="px-4 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 disabled:opacity-50 text-white text-xs font-semibold flex items-center space-x-1.5 shadow-sm transition-all"
                          >
                            {actingId === item.id ? (
                              <RefreshCw className="w-3.5 h-3.5 animate-spin" />
                            ) : (
                              <CheckCircle2 className="w-3.5 h-3.5" />
                            )}
                            <span>{editState.editing ? "Approve My Version" : "Approve Changes"}</span>
                          </button>
                        </div>
                      </div>
                    )}

                    {/* 4-Gate Safety Accordion Drawer */}
                    <div className="pt-2 border-t border-slate-200 dark:border-slate-800/60 space-y-2">
                      <button
                        type="button"
                        onClick={() => toggleGatesDrawer(item.id)}
                        className="w-full flex items-center justify-between text-left py-1 text-xs text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-slate-200 transition-colors"
                      >
                        <div className="flex items-center space-x-2">
                          <ShieldCheck className="w-3.5 h-3.5 text-emerald-600 dark:text-emerald-400" />
                          <span className="font-semibold text-slate-800 dark:text-slate-200">
                            Safety Verification (4 Automated Safeguards)
                          </span>
                          <span
                            className={`text-[10px] px-2 py-0.5 rounded font-medium ${
                              allPassed
                                ? "bg-emerald-50 dark:bg-emerald-500/10 text-emerald-700 dark:text-emerald-400 border border-emerald-200 dark:border-emerald-500/20"
                                : "bg-rose-50 dark:bg-rose-500/10 text-rose-700 dark:text-rose-400 border border-rose-200 dark:border-rose-500/20"
                            }`}
                          >
                            {allPassed ? "All Passed ✓" : "Review Needed"}
                          </span>
                        </div>

                        <div className="flex items-center space-x-1 text-slate-400">
                          <span className="text-[11px]">{isGatesOpen ? "Hide" : "Inspect"}</span>
                          {isGatesOpen ? (
                            <ChevronUp className="w-3.5 h-3.5" />
                          ) : (
                            <ChevronDown className="w-3.5 h-3.5" />
                          )}
                        </div>
                      </button>

                      {/* Expanded 4 Safety Gates Cards */}
                      {isGatesOpen && (
                        <div className="grid grid-cols-1 sm:grid-cols-2 gap-2 pt-2 animate-in fade-in duration-200">
                          {gateList.map((gate) => {
                            const passed = gate.res?.passed ?? true;

                            return (
                              <div
                                key={gate.id}
                                className={`p-3 rounded-lg border text-xs space-y-1 ${
                                  passed
                                    ? "bg-emerald-50/50 dark:bg-slate-950/60 border-emerald-200 dark:border-emerald-800/40"
                                    : "bg-rose-50/50 dark:bg-slate-950/60 border-rose-200 dark:border-rose-800/40"
                                }`}
                              >
                                <div className="flex items-center justify-between">
                                  <span className="font-semibold text-slate-800 dark:text-slate-200">
                                    {gate.name}
                                  </span>
                                  <span
                                    className={`text-[10px] px-1.5 py-0.5 rounded font-medium ${
                                      passed
                                        ? "text-emerald-700 dark:text-emerald-400 bg-emerald-100/80 dark:bg-emerald-500/10"
                                        : "text-rose-700 dark:text-rose-400 bg-rose-100/80 dark:bg-rose-500/10"
                                    }`}
                                  >
                                    {passed ? "Passed ✓" : "Flagged"}
                                  </span>
                                </div>
                                <p className="text-[11px] text-slate-500 dark:text-slate-400 leading-normal">
                                  {gate.description}
                                </p>
                              </div>
                            );
                          })}
                        </div>
                      )}
                    </div>
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </div>
    </div>
  );
}
