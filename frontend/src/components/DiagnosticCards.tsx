"use client";

import React from "react";
import { PackageCheck, ShieldAlert, FileEdit, CheckCircle2, AlertCircle } from "lucide-react";

interface DiagnosticCardsProps {
  itemsEvaluated?: number;
  catalogQualityScore?: number;
  missingSpecifications?: number;
  descriptionsToReview?: number;
}

export default function DiagnosticCards({
  itemsEvaluated = 0,
  catalogQualityScore = 0,
  missingSpecifications = 0,
  descriptionsToReview = 0,
}: DiagnosticCardsProps) {
  const hasData = itemsEvaluated > 0;

  // Score band color categorization
  const getScoreColor = (score: number) => {
    if (!hasData) return "text-slate-400 border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-950";
    if (score >= 80) return "text-emerald-600 dark:text-emerald-400 border-emerald-300 dark:border-emerald-500/30 bg-emerald-50 dark:bg-emerald-500/10";
    if (score >= 60) return "text-amber-600 dark:text-amber-400 border-amber-300 dark:border-amber-500/30 bg-amber-50 dark:bg-amber-500/10";
    return "text-rose-600 dark:text-rose-400 border-rose-300 dark:border-rose-500/30 bg-rose-50 dark:bg-rose-500/10";
  };

  return (
    <div className="space-y-4">
      {/* 4 Core Scorecards */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        {/* Card 1: Products Audited */}
        <div className="bg-white dark:bg-slate-900/60 border border-slate-200 dark:border-slate-800 rounded-xl p-5 shadow-sm hover:border-slate-300 dark:hover:border-slate-700 transition-all">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold text-slate-500 dark:text-slate-400 uppercase tracking-wider">
              Products Audited
            </span>
            <div className="h-8 w-8 rounded-lg bg-blue-50 dark:bg-blue-500/10 border border-blue-200 dark:border-blue-500/20 flex items-center justify-center">
              <PackageCheck className="w-4 h-4 text-blue-600 dark:text-blue-400" />
            </div>
          </div>
          <div className="mt-4 flex items-baseline justify-between">
            <span className="text-3xl font-extrabold tracking-tight text-slate-900 dark:text-white font-mono">
              {itemsEvaluated.toLocaleString()}
            </span>
            <span className={`text-xs px-2.5 py-0.5 rounded-full border ${
              hasData 
                ? "text-blue-700 dark:text-blue-400 bg-blue-50 dark:bg-blue-500/10 border-blue-200 dark:border-blue-500/20" 
                : "text-slate-500 dark:text-slate-500 bg-slate-100 dark:bg-slate-950 border-slate-200 dark:border-slate-800"
            }`}>
              {hasData ? "Active" : "No Products"}
            </span>
          </div>
          <p className="mt-2 text-[11px] text-slate-500 dark:text-slate-400">
            {hasData ? "Total product listings audited" : "Import a CSV or connect Shopify to begin"}
          </p>
        </div>

        {/* Card 2: Catalog Quality Score */}
        <div className="bg-white dark:bg-slate-900/60 border border-slate-200 dark:border-slate-800 rounded-xl p-5 shadow-sm hover:border-slate-300 dark:hover:border-slate-700 transition-all">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold text-slate-500 dark:text-slate-400 uppercase tracking-wider">
              Quality Score
            </span>
            <div className={`h-8 w-8 rounded-lg border flex items-center justify-center ${getScoreColor(catalogQualityScore)}`}>
              <CheckCircle2 className="w-4 h-4" />
            </div>
          </div>
          <div className="mt-4 flex items-baseline justify-between">
            <div className="flex items-baseline space-x-1">
              <span className={`text-3xl font-extrabold tracking-tight font-mono ${
                !hasData 
                  ? "text-slate-400 dark:text-slate-500" 
                  : catalogQualityScore >= 80 
                  ? "text-emerald-600 dark:text-emerald-400" 
                  : catalogQualityScore >= 60 
                  ? "text-amber-600 dark:text-amber-400" 
                  : "text-rose-600 dark:text-rose-400"
              }`}>
                {hasData ? catalogQualityScore : "--"}
              </span>
              <span className="text-slate-400 dark:text-slate-500 font-mono text-sm">/ 100</span>
            </div>
            <span className={`text-xs px-2.5 py-0.5 rounded-full border ${
              hasData 
                ? "text-amber-700 dark:text-amber-400 bg-amber-50 dark:bg-amber-500/10 border-amber-200 dark:border-amber-500/20" 
                : "text-slate-500 dark:text-slate-500 bg-slate-100 dark:bg-slate-950 border-slate-200 dark:border-slate-800"
            }`}>
              {hasData ? "Calculated" : "Pending Scan"}
            </span>
          </div>
          {/* Progress bar */}
          <div className="w-full bg-slate-100 dark:bg-slate-800 h-1.5 rounded-full mt-3 overflow-hidden">
            <div
              className={`h-full rounded-full transition-all duration-500 ${
                !hasData ? "bg-slate-300 dark:bg-slate-700" : catalogQualityScore >= 80 ? "bg-emerald-500" : "bg-amber-500"
              }`}
              style={{ width: `${hasData ? catalogQualityScore : 0}%` }}
            />
          </div>
        </div>

        {/* Card 3: Missing Attributes */}
        <div className="bg-white dark:bg-slate-900/60 border border-slate-200 dark:border-slate-800 rounded-xl p-5 shadow-sm hover:border-slate-300 dark:hover:border-slate-700 transition-all">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold text-slate-500 dark:text-slate-400 uppercase tracking-wider">
              Missing Details
            </span>
            <div className="h-8 w-8 rounded-lg bg-rose-50 dark:bg-rose-500/10 border border-rose-200 dark:border-rose-500/20 flex items-center justify-center">
              <ShieldAlert className="w-4 h-4 text-rose-600 dark:text-rose-400" />
            </div>
          </div>
          <div className="mt-4 flex items-baseline justify-between">
            <span className={`text-3xl font-extrabold tracking-tight font-mono ${
              hasData ? "text-rose-600 dark:text-rose-400" : "text-slate-400 dark:text-slate-500"
            }`}>
              {missingSpecifications.toLocaleString()}
            </span>
            <span className={`text-xs px-2.5 py-0.5 rounded-full border ${
              hasData 
                ? "text-rose-700 dark:text-rose-400 bg-rose-50 dark:bg-rose-500/10 border-rose-200 dark:border-rose-500/20" 
                : "text-slate-500 dark:text-slate-500 bg-slate-100 dark:bg-slate-950 border-slate-200 dark:border-slate-800"
            }`}>
              {hasData ? "Need Attention" : "0 Issues"}
            </span>
          </div>
          <p className="mt-2 text-[11px] text-slate-500 dark:text-slate-400">
            {hasData ? "Important specifications missing" : "No missing attributes detected"}
          </p>
        </div>

        {/* Card 4: To Review */}
        <div className="bg-white dark:bg-slate-900/60 border border-slate-200 dark:border-slate-800 rounded-xl p-5 shadow-sm hover:border-slate-300 dark:hover:border-slate-700 transition-all">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold text-slate-500 dark:text-slate-400 uppercase tracking-wider">
              Pending Review
            </span>
            <div className="h-8 w-8 rounded-lg bg-teal-50 dark:bg-teal-500/10 border border-teal-200 dark:border-teal-500/20 flex items-center justify-center">
              <FileEdit className="w-4 h-4 text-teal-600 dark:text-teal-400" />
            </div>
          </div>
          <div className="mt-4 flex items-baseline justify-between">
            <span className={`text-3xl font-extrabold tracking-tight font-mono ${
              hasData ? "text-teal-600 dark:text-teal-400" : "text-slate-400 dark:text-slate-500"
            }`}>
              {descriptionsToReview.toLocaleString()}
            </span>
            <span className={`text-xs px-2.5 py-0.5 rounded-full border ${
              hasData 
                ? "text-teal-700 dark:text-teal-400 bg-teal-50 dark:bg-teal-500/10 border-teal-200 dark:border-teal-500/20" 
                : "text-slate-500 dark:text-slate-500 bg-slate-100 dark:bg-slate-950 border-slate-200 dark:border-slate-800"
            }`}>
              {hasData ? "Ready to Check" : "Queue Empty"}
            </span>
          </div>
          <p className="mt-2 text-[11px] text-slate-500 dark:text-slate-400">
            {hasData ? "AI suggestions waiting for your approval" : "No unreviewed proposals waiting"}
          </p>
        </div>
      </div>

      {/* Trust & Transparency Banner */}
      <div className="flex items-center space-x-2.5 p-3 rounded-lg border border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-950/40 text-xs text-slate-600 dark:text-slate-400 transition-colors">
        <AlertCircle className="w-4 h-4 text-emerald-600 dark:text-emerald-400 shrink-0" />
        <span>
          <strong>Quality & Transparency:</strong> ShelfWise highlights detected issues and prepares grounded AI suggestions. No changes are ever applied to your store without your explicit review and approval.
        </span>
      </div>
    </div>
  );
}
