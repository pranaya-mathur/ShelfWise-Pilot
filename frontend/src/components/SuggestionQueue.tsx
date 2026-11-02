"use client";

import React, { useState } from "react";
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
} from "lucide-react";
import {
  SuggestionItem,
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

export default function SuggestionQueue({
  suggestions,
  usageSummary,
  reviewSummary,
  loading,
  onGenerateSuggestions,
  onRefreshData,
}: SuggestionQueueProps) {
  const [filter, setFilter] = useState<string>("ALL");
  const [actingId, setActingId] = useState<string | null>(null);

  // Field selection per suggestion: { [suggestionId]: { title: boolean, description: boolean } }
  const [selectedFields, setSelectedFields] = useState<Record<string, Record<string, boolean>>>({});

  // Inline edit mode per suggestion: { [suggestionId]: { editing: boolean, titleText: string, descText: string } }
  const [editStates, setEditStates] = useState<
    Record<string, { editing: boolean; titleText: string; descText: string }>
  >({});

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

  const getFieldsToApprove = (sugg: SuggestionItem): ("title" | "description")[] => {
    const userSel = selectedFields[sugg.id];
    if (!userSel) {
      return sugg.proposed_patch?.proposals.map((p) => p.field) || ["title", "description"];
    }
    const toApprove: ("title" | "description")[] = [];
    if (userSel.title) toApprove.push("title");
    if (userSel.description) toApprove.push("description");
    return toApprove;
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

    try {
      await submitBulkDecision(pendingIds, "APPROVE");
      onRefreshData();
    } catch (err: any) {
      alert(`Batch approval failed: ${err.message}`);
    }
  };

  const filteredSuggestions = suggestions.filter((s) => {
    if (filter === "ALL") return true;
    return s.status === filter;
  });

  return (
    <div className="bg-white dark:bg-slate-900/60 border border-slate-200 dark:border-slate-800 rounded-xl overflow-hidden shadow-sm space-y-4 transition-colors">
      {/* 1. Header Bar with Summary & Controls */}
      <div className="p-4 border-b border-slate-200 dark:border-slate-800 flex flex-col md:flex-row md:items-center justify-between gap-4 bg-slate-50/70 dark:bg-slate-950/40">
        <div>
          <div className="flex items-center space-x-2">
            <Sparkles className="w-4 h-4 text-emerald-600 dark:text-emerald-400" />
            <h3 className="font-semibold text-slate-900 dark:text-slate-100 text-sm">
              Smart AI Suggestions & Review
            </h3>
            <span className="text-[10px] px-2 py-0.5 rounded bg-emerald-50 dark:bg-emerald-500/10 text-emerald-700 dark:text-emerald-400 border border-emerald-200 dark:border-emerald-500/20 font-medium">
              Verified Safe
            </span>
          </div>
          <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
            Review and approve suggested improvements before publishing to your store or exporting.
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {/* Approved Count Pill */}
          {reviewSummary && (
            <div className="flex items-center space-x-1.5 px-2.5 py-1.5 rounded-lg bg-emerald-50 dark:bg-emerald-950/60 border border-emerald-200 dark:border-emerald-800/60 text-xs">
              <FileCheck2 className="w-3.5 h-3.5 text-emerald-600 dark:text-emerald-400" />
              <span className="text-slate-600 dark:text-slate-300 font-medium">Approved Ready:</span>
              <span className="font-mono font-bold text-emerald-700 dark:text-emerald-400">
                {reviewSummary.changesets_pending_export}
              </span>
            </div>
          )}

          {/* AI Usage Indicator */}
          {usageSummary && (
            <div className="flex items-center space-x-1.5 px-2.5 py-1.5 rounded-lg bg-slate-100 dark:bg-slate-950 border border-slate-200 dark:border-slate-800 text-xs">
              <Coins className="w-3.5 h-3.5 text-amber-500 dark:text-amber-400" />
              <span className="font-mono text-slate-700 dark:text-slate-300">
                {usageSummary.current_month_tokens.toLocaleString()} tokens
              </span>
              <span className="text-emerald-600 dark:text-emerald-400 font-mono text-[11px]">
                (${usageSummary.approximate_cost_usd.toFixed(4)})
              </span>
            </div>
          )}

          {/* Batch Approve All Button */}
          {reviewSummary && reviewSummary.pending_review > 0 && (
            <button
              onClick={handleApproveAllValidated}
              className="px-3 py-1.5 rounded-lg bg-slate-100 hover:bg-slate-200 dark:bg-slate-800 dark:hover:bg-slate-700 text-emerald-700 dark:text-emerald-400 border border-slate-200 dark:border-slate-700 text-xs font-semibold flex items-center space-x-1 transition-all"
            >
              <Check className="w-3.5 h-3.5" />
              <span>Approve All ({reviewSummary.pending_review})</span>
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
            <span>{loading ? "Generating..." : "Generate AI Suggestions"}</span>
          </button>
        </div>
      </div>

      {/* 2. Filter Pills */}
      <div className="px-4 flex flex-wrap items-center gap-1.5 text-xs">
        <span className="text-slate-400 dark:text-slate-500 text-[11px] font-medium mr-1">Filter:</span>
        {[
          { label: "All", val: "ALL" },
          { label: "Pending Review", val: "PENDING_REVIEW" },
          { label: "Approved", val: "APPROVED" },
          { label: "Partially Approved", val: "PARTIALLY_APPROVED" },
          { label: "Declined", val: "REJECTED" },
          { label: "Attention Needed", val: "BLOCKED" },
        ].map((f) => (
          <button
            key={f.val}
            onClick={() => setFilter(f.val)}
            className={`px-2.5 py-1 rounded-md text-[11px] font-medium transition-all ${
              filter === f.val
                ? "bg-emerald-500/15 text-emerald-700 dark:text-emerald-300 border border-emerald-500/30 font-semibold"
                : "bg-slate-100 dark:bg-slate-800/60 text-slate-600 dark:text-slate-400 hover:text-slate-900 dark:hover:text-slate-200 border border-slate-200 dark:border-slate-700/40"
            }`}
          >
            {f.label}
          </button>
        ))}
      </div>

      {/* 3. Suggestions Content List */}
      <div className="p-4 pt-0">
        {filteredSuggestions.length === 0 ? (
          <div className="p-8 text-center border border-dashed border-slate-200 dark:border-slate-800 rounded-lg">
            <Layers className="w-8 h-8 text-slate-400 dark:text-slate-600 mx-auto mb-2" />
            <p className="text-sm font-medium text-slate-700 dark:text-slate-300">No suggestions in this view</p>
            <p className="text-xs text-slate-500 dark:text-slate-400 mt-1">
              Click &apos;Generate AI Suggestions&apos; to optimize listings that have quality findings.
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

              const fieldSelection = selectedFields[item.id] || { title: true, description: true };
              const editState = editStates[item.id] || { editing: false, titleText: "", descText: "" };

              return (
                <div
                  key={item.id}
                  className={`p-4 rounded-xl border transition-all ${
                    isBlocked
                      ? "bg-rose-50/50 dark:bg-rose-950/20 border-rose-200 dark:border-rose-900/40"
                      : isApproved
                      ? "bg-emerald-50/50 dark:bg-emerald-950/20 border-emerald-200 dark:border-emerald-900/40"
                      : isRejected
                      ? "bg-slate-50 dark:bg-slate-950/30 border-slate-200 dark:border-slate-800 opacity-70"
                      : "bg-white dark:bg-slate-950/50 border-slate-200 dark:border-slate-800 hover:border-slate-300 dark:hover:border-slate-700"
                  }`}
                >
                  {/* Card Title & Status Badges */}
                  <div className="flex flex-col sm:flex-row sm:items-center justify-between pb-3 border-b border-slate-200 dark:border-slate-800/80 gap-2">
                    <div>
                      <div className="flex items-center space-x-2">
                        <span className="font-mono text-xs font-bold text-slate-900 dark:text-slate-200">
                          {item.sku}
                        </span>
                        <span className="text-slate-400 dark:text-slate-500">•</span>
                        <span className="text-xs text-slate-700 dark:text-slate-300 font-semibold truncate max-w-md">
                          {item.product_title || "Product Listing"}
                        </span>
                      </div>
                      <div className="flex items-center space-x-2 mt-0.5">
                        <span className="text-[10px] text-slate-500 dark:text-slate-400">
                          Model: {item.model_id}
                        </span>
                        {isApproved && (
                          <span className="text-[10px] text-emerald-600 dark:text-emerald-400 font-medium flex items-center space-x-0.5">
                            <Lock className="w-2.5 h-2.5" />
                            <span>Approved & Locked</span>
                          </span>
                        )}
                      </div>
                    </div>

                    <div className="flex items-center space-x-2">
                      {isBlocked ? (
                        <span className="px-2.5 py-1 rounded bg-rose-100 dark:bg-rose-500/20 text-rose-700 dark:text-rose-400 border border-rose-200 dark:border-rose-500/30 text-xs font-semibold flex items-center space-x-1">
                          <ShieldAlert className="w-3.5 h-3.5" />
                          <span>Needs Review</span>
                        </span>
                      ) : isApproved ? (
                        <span className="px-2.5 py-1 rounded bg-emerald-100 dark:bg-emerald-500/20 text-emerald-700 dark:text-emerald-400 border border-emerald-200 dark:border-emerald-500/30 text-xs font-semibold flex items-center space-x-1">
                          <CheckCircle2 className="w-3.5 h-3.5" />
                          <span>Approved</span>
                        </span>
                      ) : isRejected ? (
                        <span className="px-2.5 py-1 rounded bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-400 border border-slate-200 dark:border-slate-700 text-xs font-semibold flex items-center space-x-1">
                          <XCircle className="w-3.5 h-3.5" />
                          <span>Declined</span>
                        </span>
                      ) : (
                        <span className="px-2.5 py-1 rounded bg-amber-100 dark:bg-amber-500/20 text-amber-700 dark:text-amber-400 border border-amber-200 dark:border-amber-500/30 text-xs font-semibold flex items-center space-x-1">
                          <ShieldCheck className="w-3.5 h-3.5" />
                          <span>Pending Review</span>
                        </span>
                      )}
                    </div>
                  </div>

                  {/* Proposals Diff Body */}
                  <div className="mt-3 space-y-3">
                    {proposals.map((prop, idx) => {
                      const isFieldSelected = fieldSelection[prop.field] ?? true;

                      return (
                        <div
                          key={idx}
                          className="bg-slate-50 dark:bg-slate-900/80 rounded-lg p-3 border border-slate-200 dark:border-slate-800"
                        >
                          <div className="flex items-center justify-between mb-1.5">
                            <div className="flex items-center space-x-2">
                              {!isApproved && !isRejected && !isBlocked && (
                                <input
                                  type="checkbox"
                                  checked={isFieldSelected}
                                  onChange={() => toggleField(item.id, prop.field)}
                                  className="w-3.5 h-3.5 rounded bg-white dark:bg-slate-800 border-slate-300 dark:border-slate-700 text-emerald-600 focus:ring-0 cursor-pointer"
                                />
                              )}
                              <span className="text-[11px] font-bold uppercase tracking-wider text-emerald-700 dark:text-emerald-400">
                                Suggested {prop.field === "title" ? "Title" : "Description"}
                              </span>
                            </div>

                            <span className="text-[11px] text-slate-500 dark:text-slate-400">
                              Based on:{" "}
                              <span className="font-medium text-slate-700 dark:text-slate-300">
                                {prop.supported_by?.length > 0
                                  ? prop.supported_by.join(", ")
                                  : "Verified Product Details"}
                              </span>
                            </span>
                          </div>

                          {/* Editable vs Static Text */}
                          {editState.editing ? (
                            <textarea
                              rows={2}
                              value={
                                prop.field === "title"
                                  ? editState.titleText || prop.proposed_text
                                  : editState.descText || prop.proposed_text
                              }
                              onChange={(e) => {
                                const val = e.target.value;
                                setEditStates((prev) => ({
                                  ...prev,
                                  [item.id]: {
                                    ...prev[item.id],
                                    ...(prop.field === "title" ? { titleText: val } : { descText: val }),
                                  },
                                }));
                              }}
                              className="w-full text-xs text-slate-900 dark:text-slate-200 bg-white dark:bg-slate-950 p-2.5 rounded-lg border border-slate-300 dark:border-slate-700 focus:outline-none focus:border-emerald-500 font-sans shadow-inner"
                            />
                          ) : (
                            <p className="text-xs text-slate-800 dark:text-slate-200 font-sans leading-relaxed bg-white dark:bg-slate-950 p-2.5 rounded-lg border border-slate-200 dark:border-slate-800/80">
                              {prop.proposed_text}
                            </p>
                          )}

                          <div className="mt-2 text-[11px] text-slate-600 dark:text-slate-400 flex items-start space-x-1">
                            <span className="text-emerald-600 dark:text-emerald-500 font-semibold shrink-0">Why:</span>
                            <span>{prop.rationale}</span>
                          </div>
                        </div>
                      );
                    })}

                    {/* Action Buttons (Approve / Reject / Edit) */}
                    {!isApproved && !isRejected && !isBlocked && (
                      <div className="pt-2 flex items-center justify-between border-t border-slate-200 dark:border-slate-800/80">
                        <button
                          onClick={() => {
                            setEditStates((prev) => ({
                              ...prev,
                              [item.id]: {
                                editing: !editState.editing,
                                titleText: editState.titleText || proposals.find((p) => p.field === "title")?.proposed_text || "",
                                descText: editState.descText || proposals.find((p) => p.field === "description")?.proposed_text || "",
                              },
                            }));
                          }}
                          className="px-2.5 py-1 rounded-lg bg-slate-100 hover:bg-slate-200 dark:bg-slate-800 dark:hover:bg-slate-700 text-slate-700 dark:text-slate-300 border border-slate-200 dark:border-slate-700 text-xs font-medium flex items-center space-x-1 transition-all"
                        >
                          <Edit3 className="w-3 h-3 text-slate-500 dark:text-slate-400" />
                          <span>{editState.editing ? "Cancel Edit" : "Edit Text"}</span>
                        </button>

                        <div className="flex items-center space-x-2">
                          <button
                            onClick={() => handleReject(item)}
                            disabled={actingId === item.id}
                            className="px-3 py-1 rounded-lg bg-slate-100 hover:bg-rose-50 dark:bg-slate-800 dark:hover:bg-rose-950/40 text-slate-600 hover:text-rose-600 dark:text-slate-300 dark:hover:text-rose-400 border border-slate-200 hover:border-rose-300 dark:border-slate-700 dark:hover:border-rose-900 text-xs font-semibold flex items-center space-x-1 transition-all"
                          >
                            <XCircle className="w-3.5 h-3.5" />
                            <span>Decline</span>
                          </button>

                          <button
                            onClick={() => handleApprove(item)}
                            disabled={actingId === item.id}
                            className="px-3 py-1 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white text-xs font-semibold flex items-center space-x-1 shadow-sm transition-all"
                          >
                            {actingId === item.id ? (
                              <RefreshCw className="w-3.5 h-3.5 animate-spin" />
                            ) : (
                              <CheckCircle2 className="w-3.5 h-3.5" />
                            )}
                            <span>{editState.editing ? "Approve Edited Version" : "Approve Selected"}</span>
                          </button>
                        </div>
                      </div>
                    )}

                    {/* Safety Gate Evidence Summary */}
                    <div className="pt-2 text-[11px] text-slate-500 dark:text-slate-400 border-t border-slate-200 dark:border-slate-800/60 flex flex-wrap gap-2 items-center">
                      <span className="font-semibold text-slate-700 dark:text-slate-300">Safety Checks:</span>
                      {Object.entries(gates).map(([gateName, res]: [string, any]) => {
                        const friendlyName =
                          gateName === "schema"
                            ? "Format Valid"
                            : gateName === "hallucination"
                            ? "Facts Verified"
                            : gateName === "brand_safety"
                            ? "Brand Safe"
                            : gateName;

                        return (
                          <span
                            key={gateName}
                            className={`px-2 py-0.5 rounded text-[10px] font-medium ${
                              res?.passed
                                ? "bg-emerald-50 dark:bg-emerald-950/60 text-emerald-700 dark:text-emerald-400 border border-emerald-200 dark:border-emerald-800/50"
                                : "bg-rose-50 dark:bg-rose-950/60 text-rose-700 dark:text-rose-400 border border-rose-200 dark:border-rose-800/50"
                            }`}
                          >
                            {friendlyName}: {res?.passed ? "Passed ✓" : "Needs Review"}
                          </span>
                        );
                      })}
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
