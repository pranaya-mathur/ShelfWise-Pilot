"use client";

import React from "react";
import {
  Check,
  UploadCloud,
  Layers,
  ShieldCheck,
  Sparkles,
  UserCheck,
  Send,
  ChevronRight,
} from "lucide-react";

interface PipelineStatusProps {
  hasData?: boolean;
  pendingReviewCount?: number;
  approvedCount?: number;
  onNavigateTab?: (tabId: string) => void;
}

export default function PipelineStatus({
  hasData = false,
  pendingReviewCount = 0,
  approvedCount = 0,
  onNavigateTab,
}: PipelineStatusProps) {
  const steps = [
    {
      num: "01",
      id: "upload",
      name: "Import Catalog",
      desc: "CSV, Excel, or Store",
      icon: UploadCloud,
      status: hasData ? "completed" : "current",
      badge: hasData ? "Done" : "Start Here",
    },
    {
      num: "02",
      id: "upload",
      name: "Standardize",
      desc: "Clean & Map Fields",
      icon: Layers,
      status: hasData ? "completed" : "upcoming",
      badge: hasData ? "Mapped" : "Step 2",
    },
    {
      num: "03",
      id: "audit",
      name: "Quality Scan",
      desc: "5-Area Catalog Audit",
      icon: ShieldCheck,
      status: hasData ? "completed" : "upcoming",
      badge: hasData ? "Audited" : "Step 3",
    },
    {
      num: "04",
      id: "review",
      name: "Smart Fixes",
      desc: "AI Generates Fixes",
      icon: Sparkles,
      status: hasData ? (pendingReviewCount > 0 ? "completed" : "ready") : "upcoming",
      badge: pendingReviewCount > 0 ? "Generated" : hasData ? "Ready" : "Step 4",
    },
    {
      num: "05",
      id: "review",
      name: "Review & Approve",
      desc: "Approve Each Change",
      icon: UserCheck,
      status: pendingReviewCount > 0 ? "current" : approvedCount > 0 ? "completed" : "upcoming",
      badge: pendingReviewCount > 0 ? `${pendingReviewCount} Waiting` : "Step 5",
    },
    {
      num: "06",
      id: "shopify",
      name: "Publish to Store",
      desc: "Shopify Sync or Export",
      icon: Send,
      status: approvedCount > 0 ? "ready" : "upcoming",
      badge: approvedCount > 0 ? `${approvedCount} Ready` : "Step 6",
    },
  ];

  return (
    <div className="bg-white dark:bg-slate-900/60 border border-slate-200 dark:border-slate-800 rounded-xl p-4 sm:p-5 shadow-sm transition-colors space-y-3.5">
      {/* Workflow Header Banner */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 text-xs">
        <div className="flex items-center space-x-2">
          <span className="font-semibold text-slate-800 dark:text-slate-200 text-xs uppercase tracking-wider">
            Store Optimization Workflow
          </span>
          <span className="hidden sm:inline-block text-slate-400 dark:text-slate-500">•</span>
          <span className="text-slate-500 dark:text-slate-400 text-xs hidden sm:inline-block">
            {hasData
              ? "Catalog analyzed and ready for optimization"
              : "Import your product catalog to begin quality audit"}
          </span>
        </div>

        <span
          className={`self-start sm:self-auto text-[11px] font-medium px-2.5 py-0.5 rounded-full border ${
            hasData
              ? "text-emerald-700 dark:text-emerald-400 bg-emerald-50 dark:bg-emerald-500/10 border-emerald-200 dark:border-emerald-500/20"
              : "text-slate-600 dark:text-slate-400 bg-slate-100 dark:bg-slate-800 border-slate-200 dark:border-slate-700"
          }`}
        >
          {hasData ? "Active Catalog Ingested" : "Awaiting Catalog"}
        </span>
      </div>

      {/* 6 Step Interactive Tiles */}
      <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-6 gap-2.5">
        {steps.map((step) => {
          const Icon = step.icon;
          const isCompleted = step.status === "completed";
          const isCurrent = step.status === "current";
          const isReady = step.status === "ready";

          return (
            <div
              key={step.num}
              onClick={() => onNavigateTab && onNavigateTab(step.id)}
              className={`p-3 rounded-xl border text-xs transition-all relative flex flex-col justify-between ${
                onNavigateTab ? "cursor-pointer hover:-translate-y-0.5" : ""
              } ${
                isCompleted
                  ? "bg-emerald-50/70 dark:bg-emerald-500/5 border-emerald-200 dark:border-emerald-500/20 text-emerald-900 dark:text-emerald-200"
                  : isCurrent
                  ? "bg-white dark:bg-slate-900 border-emerald-400 dark:border-emerald-500/50 text-slate-900 dark:text-white ring-2 ring-emerald-500/20 shadow-sm"
                  : isReady
                  ? "bg-blue-50/50 dark:bg-blue-500/5 border-blue-200 dark:border-blue-500/20 text-slate-800 dark:text-slate-200"
                  : "bg-slate-50/80 dark:bg-slate-950/40 border-slate-200 dark:border-slate-800/80 text-slate-500 dark:text-slate-400 opacity-80"
              }`}
            >
              {/* Top row: step number + status indicator */}
              <div className="flex items-center justify-between mb-2">
                <span className="font-mono text-[10px] font-semibold text-slate-400 dark:text-slate-500">
                  {step.num}
                </span>

                {isCompleted ? (
                  <div className="h-5 w-5 rounded-full bg-emerald-100 dark:bg-emerald-500/20 flex items-center justify-center">
                    <Check className="w-3 h-3 text-emerald-600 dark:text-emerald-400" />
                  </div>
                ) : isCurrent ? (
                  <span className="relative flex h-2 w-2">
                    <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-emerald-400 opacity-75" />
                    <span className="relative inline-flex rounded-full h-2 w-2 bg-emerald-500" />
                  </span>
                ) : (
                  <span className="text-[10px] text-slate-400 dark:text-slate-500 font-mono">
                    •
                  </span>
                )}
              </div>

              {/* Middle row: Icon + Step Name */}
              <div className="space-y-0.5">
                <div className="flex items-center space-x-1.5">
                  <Icon
                    className={`w-3.5 h-3.5 ${
                      isCompleted || isCurrent
                        ? "text-emerald-600 dark:text-emerald-400"
                        : "text-slate-400"
                    }`}
                  />
                  <div className="font-semibold text-xs truncate">
                    {step.name}
                  </div>
                </div>
                <div className="text-[10px] text-slate-500 dark:text-slate-400 truncate">
                  {step.desc}
                </div>
              </div>

              {/* Bottom badge */}
              <div className="mt-2.5 pt-1.5 border-t border-slate-100 dark:border-slate-800/60">
                <span
                  className={`text-[9px] font-medium px-1.5 py-0.5 rounded ${
                    isCompleted
                      ? "bg-emerald-100/80 dark:bg-emerald-500/10 text-emerald-700 dark:text-emerald-400"
                      : isCurrent
                      ? "bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 font-semibold"
                      : "bg-slate-100 dark:bg-slate-800 text-slate-500 dark:text-slate-400"
                  }`}
                >
                  {step.badge}
                </span>
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}
