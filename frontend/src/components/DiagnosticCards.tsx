"use client";

import React from "react";
import {
  PackageCheck,
  ShieldAlert,
  Sparkles,
  CheckCircle2,
  AlertCircle,
  ArrowUpRight,
} from "lucide-react";

interface DiagnosticCardsProps {
  itemsEvaluated?: number;
  catalogQualityScore?: number;
  missingSpecifications?: number;
  descriptionsToReview?: number;
  pendingReviewCount?: number;
  onNavigateToReview?: () => void;
  onNavigateToIssues?: () => void;
}

export default function DiagnosticCards({
  itemsEvaluated = 0,
  catalogQualityScore = 0,
  missingSpecifications = 0,
  descriptionsToReview = 0,
  pendingReviewCount,
  onNavigateToReview,
  onNavigateToIssues,
}: DiagnosticCardsProps) {
  const hasData = itemsEvaluated > 0;
  const effectiveReviewCount = pendingReviewCount !== undefined ? pendingReviewCount : descriptionsToReview;

  // Circular Radial Gauge calculations
  const radius = 34;
  const circumference = 2 * Math.PI * radius; // ~213.63
  const clampedScore = Math.min(100, Math.max(0, catalogQualityScore));
  const strokeDashoffset = circumference - (clampedScore / 100) * circumference;

  // Score band color and label mapping
  const getScoreInfo = () => {
    if (!hasData) {
      return {
        label: "Pending Scan",
        badgeColor: "text-slate-500 bg-slate-100 dark:bg-slate-800/80 border-slate-200 dark:border-slate-700",
        strokeColor: "stroke-slate-300 dark:stroke-slate-700",
        textColor: "text-slate-400 dark:text-slate-500",
        desc: "Import products or run scan to calculate",
      };
    }
    if (catalogQualityScore >= 80) {
      return {
        label: "High Quality",
        badgeColor: "text-emerald-700 dark:text-emerald-400 bg-emerald-50 dark:bg-emerald-500/10 border-emerald-200 dark:border-emerald-500/20",
        strokeColor: "stroke-emerald-500",
        textColor: "text-emerald-600 dark:text-emerald-400",
        desc: "Catalog meets top marketplace standards",
      };
    }
    if (catalogQualityScore >= 60) {
      return {
        label: "Fair Quality",
        badgeColor: "text-amber-700 dark:text-amber-400 bg-amber-50 dark:bg-amber-500/10 border-amber-200 dark:border-amber-500/20",
        strokeColor: "stroke-amber-500",
        textColor: "text-amber-600 dark:text-amber-400",
        desc: "Minor improvements recommended",
      };
    }
    return {
      label: "Needs Attention",
      badgeColor: "text-rose-700 dark:text-rose-400 bg-rose-50 dark:bg-rose-500/10 border-rose-200 dark:border-rose-500/20",
      strokeColor: "stroke-rose-500",
      textColor: "text-rose-600 dark:text-rose-400",
      desc: "Missing key details or clear titles",
    };
  };

  const scoreInfo = getScoreInfo();

  return (
    <div className="space-y-4">
      {/* 4 Core Scorecards */}
      <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-4">
        {/* Card 1: Hero Radial Gauge - Overall Catalog Quality Score */}
        <div className="bg-white dark:bg-slate-900/60 border border-slate-200 dark:border-slate-800 rounded-xl p-5 shadow-sm hover:border-slate-300 dark:hover:border-slate-700 transition-all flex flex-col justify-between">
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold text-slate-500 dark:text-slate-400 uppercase tracking-wider">
              Quality Score
            </span>
            <span className={`text-[11px] px-2 py-0.5 rounded-full border font-medium ${scoreInfo.badgeColor}`}>
              {scoreInfo.label}
            </span>
          </div>

          <div className="my-3 flex items-center justify-between">
            {/* Animated SVG Radial Gauge */}
            <div className="relative w-20 h-20 shrink-0">
              <svg className="w-20 h-20 transform -rotate-90" viewBox="0 0 88 88">
                {/* Gauge Background Ring */}
                <circle
                  cx="44"
                  cy="44"
                  r={radius}
                  className="stroke-slate-100 dark:stroke-slate-800"
                  strokeWidth="7"
                  fill="transparent"
                />
                {/* Gauge Progress Ring */}
                <circle
                  cx="44"
                  cy="44"
                  r={radius}
                  className={`${scoreInfo.strokeColor} transition-all duration-1000 ease-out`}
                  strokeWidth="7"
                  strokeDasharray={circumference}
                  strokeDashoffset={hasData ? strokeDashoffset : circumference}
                  strokeLinecap="round"
                  fill="transparent"
                />
              </svg>
              {/* Score inside ring */}
              <div className="absolute inset-0 flex flex-col items-center justify-center text-center">
                <span className={`text-xl font-black tracking-tight font-mono ${scoreInfo.textColor}`}>
                  {hasData ? catalogQualityScore : "--"}
                </span>
                <span className="text-[9px] uppercase font-semibold text-slate-400 dark:text-slate-500">
                  / 100
                </span>
              </div>
            </div>

            {/* Score Context */}
            <div className="text-right pl-3 space-y-1">
              <span className="text-xs font-semibold text-slate-700 dark:text-slate-200 block">
                Catalog Health
              </span>
              <p className="text-[11px] text-slate-500 dark:text-slate-400 leading-snug">
                {scoreInfo.desc}
              </p>
            </div>
          </div>

          <div className="pt-2 border-t border-slate-100 dark:border-slate-800/80 text-[11px] text-slate-500 dark:text-slate-400 flex items-center justify-between">
            <span>Audit Standard</span>
            <span className="font-semibold text-slate-700 dark:text-slate-300">5-Area Scan</span>
          </div>
        </div>

        {/* Card 2: Products Audited */}
        <div className="bg-white dark:bg-slate-900/60 border border-slate-200 dark:border-slate-800 rounded-xl p-5 shadow-sm hover:border-slate-300 dark:hover:border-slate-700 transition-all flex flex-col justify-between">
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
            <span
              className={`text-[11px] px-2 py-0.5 rounded-full border font-medium ${
                hasData
                  ? "text-blue-700 dark:text-blue-400 bg-blue-50 dark:bg-blue-500/10 border-blue-200 dark:border-blue-500/20"
                  : "text-slate-500 bg-slate-100 dark:bg-slate-800/80 border-slate-200 dark:border-slate-700"
              }`}
            >
              {hasData ? "Active" : "No Items"}
            </span>
          </div>

          <div className="mt-3 pt-2 border-t border-slate-100 dark:border-slate-800/80 text-[11px] text-slate-500 dark:text-slate-400">
            {hasData
              ? "All products evaluated in current catalog"
              : "Upload a product file or connect store to begin"}
          </div>
        </div>

        {/* Card 3: Missing Details */}
        <div
          onClick={onNavigateToIssues}
          className={`bg-white dark:bg-slate-900/60 border border-slate-200 dark:border-slate-800 rounded-xl p-5 shadow-sm hover:border-slate-300 dark:hover:border-slate-700 transition-all flex flex-col justify-between ${
            onNavigateToIssues ? "cursor-pointer group" : ""
          }`}
        >
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold text-slate-500 dark:text-slate-400 uppercase tracking-wider">
              Missing Details
            </span>
            <div className="h-8 w-8 rounded-lg bg-rose-50 dark:bg-rose-500/10 border border-rose-200 dark:border-rose-500/20 flex items-center justify-center group-hover:scale-105 transition-transform">
              <ShieldAlert className="w-4 h-4 text-rose-600 dark:text-rose-400" />
            </div>
          </div>

          <div className="mt-4 flex items-baseline justify-between">
            <span
              className={`text-3xl font-extrabold tracking-tight font-mono ${
                hasData && missingSpecifications > 0
                  ? "text-rose-600 dark:text-rose-400"
                  : "text-slate-400 dark:text-slate-500"
              }`}
            >
              {missingSpecifications.toLocaleString()}
            </span>
            <span
              className={`text-[11px] px-2 py-0.5 rounded-full border font-medium ${
                hasData && missingSpecifications > 0
                  ? "text-rose-700 dark:text-rose-400 bg-rose-50 dark:bg-rose-500/10 border-rose-200 dark:border-rose-500/20"
                  : "text-slate-500 bg-slate-100 dark:bg-slate-800/80 border-slate-200 dark:border-slate-700"
              }`}
            >
              {hasData && missingSpecifications > 0 ? "Needs Values" : "Clean"}
            </span>
          </div>

          <div className="mt-3 pt-2 border-t border-slate-100 dark:border-slate-800/80 text-[11px] text-slate-500 dark:text-slate-400 flex items-center justify-between">
            <span>
              {hasData && missingSpecifications > 0
                ? "Key specifications missing"
                : "No missing attributes flagged"}
            </span>
            {onNavigateToIssues && (
              <ArrowUpRight className="w-3.5 h-3.5 text-slate-400 group-hover:text-slate-700 dark:group-hover:text-slate-200 transition-colors" />
            )}
          </div>
        </div>

        {/* Card 4: AI Fixes Ready to Review */}
        <div
          onClick={onNavigateToReview}
          className={`bg-white dark:bg-slate-900/60 border border-slate-200 dark:border-slate-800 rounded-xl p-5 shadow-sm hover:border-slate-300 dark:hover:border-slate-700 transition-all flex flex-col justify-between ${
            onNavigateToReview ? "cursor-pointer group" : ""
          }`}
        >
          <div className="flex items-center justify-between">
            <span className="text-xs font-semibold text-slate-500 dark:text-slate-400 uppercase tracking-wider">
              Pending Review
            </span>
            <div className="h-8 w-8 rounded-lg bg-emerald-50 dark:bg-emerald-500/10 border border-emerald-200 dark:border-emerald-500/20 flex items-center justify-center group-hover:scale-105 transition-transform">
              <Sparkles className="w-4 h-4 text-emerald-600 dark:text-emerald-400" />
            </div>
          </div>

          <div className="mt-4 flex items-baseline justify-between">
            <span
              className={`text-3xl font-extrabold tracking-tight font-mono ${
                effectiveReviewCount > 0
                  ? "text-emerald-600 dark:text-emerald-400"
                  : "text-slate-400 dark:text-slate-500"
              }`}
            >
              {effectiveReviewCount.toLocaleString()}
            </span>
            <span
              className={`text-[11px] px-2 py-0.5 rounded-full border font-medium ${
                effectiveReviewCount > 0
                  ? "text-emerald-700 dark:text-emerald-400 bg-emerald-50 dark:bg-emerald-500/10 border-emerald-200 dark:border-emerald-500/20 animate-pulse"
                  : "text-slate-500 bg-slate-100 dark:bg-slate-800/80 border-slate-200 dark:border-slate-700"
              }`}
            >
              {effectiveReviewCount > 0 ? "Ready to Approve" : "Queue Empty"}
            </span>
          </div>

          <div className="mt-3 pt-2 border-t border-slate-100 dark:border-slate-800/80 text-[11px] text-slate-500 dark:text-slate-400 flex items-center justify-between">
            <span>
              {effectiveReviewCount > 0
                ? "Enhancements awaiting your check"
                : "All suggestions reviewed"}
            </span>
            {onNavigateToReview && (
              <ArrowUpRight className="w-3.5 h-3.5 text-slate-400 group-hover:text-emerald-600 dark:group-hover:text-emerald-400 transition-colors" />
            )}
          </div>
        </div>
      </div>

      {/* Trust & Transparency Guarantee Banner */}
      <div className="flex items-center space-x-2.5 p-3 rounded-lg border border-slate-200 dark:border-slate-800 bg-slate-50/80 dark:bg-slate-950/40 text-xs text-slate-600 dark:text-slate-400 transition-colors">
        <CheckCircle2 className="w-4 h-4 text-emerald-600 dark:text-emerald-400 shrink-0" />
        <span>
          <strong>Safe & Grounded AI:</strong> ShelfWise only enhances listings using your verified product details. Changes are never applied or published to your store without your explicit approval.
        </span>
      </div>
    </div>
  );
}
