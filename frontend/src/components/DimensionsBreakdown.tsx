"use client";

import React from "react";
import {
  Sliders,
  CheckCircle2,
  AlertTriangle,
  Info,
  ShieldCheck,
  Search,
  BookOpen,
  Ruler,
  FileSpreadsheet,
} from "lucide-react";

interface DimensionsBreakdownProps {
  hasData?: boolean;
  dimensionScores?: Record<string, number>;
}

export default function DimensionsBreakdown({
  hasData = false,
  dimensionScores,
}: DimensionsBreakdownProps) {
  const dimensions = [
    {
      key: "completeness",
      name: "Information Completeness",
      weight: 35,
      score: hasData ? (dimensionScores?.completeness ?? 54) : 0,
      icon: FileSpreadsheet,
      description:
        "Validates that products have full titles, descriptions, essential specifications, brand, and identifiers.",
      tip: "Ensure all core product fields and variant attributes are populated.",
    },
    {
      key: "accuracy_and_consistency",
      name: "Data Accuracy & Units",
      weight: 25,
      score: hasData ? (dimensionScores?.accuracy_and_consistency ?? 72) : 0,
      icon: Ruler,
      description:
        "Verifies measurement units (cm, in, kg, lbs), dimensions formatting, and distinct product SKUs.",
      tip: "Use standardized measurement units across all catalog listings.",
    },
    {
      key: "content_clarity",
      name: "Content Clarity & Readability",
      weight: 20,
      score: hasData ? (dimensionScores?.content_clarity ?? 58) : 0,
      icon: BookOpen,
      description:
        "Ensures engaging titles, clear bullet points, and clean product copy free of repetitive phrases.",
      tip: "Highlight key benefits and keep bullet points easy to skim for buyers.",
    },
    {
      key: "discoverability",
      name: "Search Discoverability",
      weight: 15,
      score: hasData ? (dimensionScores?.discoverability ?? 65) : 0,
      icon: Search,
      description:
        "Evaluates relevant search keywords, product categories, and buyer-friendly search terms.",
      tip: "Include primary search keywords naturally in the first 60 characters of titles.",
    },
    {
      key: "policy_and_claims",
      name: "Store Policy & Brand Safety",
      weight: 5,
      score: hasData ? (dimensionScores?.policy_and_claims ?? 96) : 0,
      icon: ShieldCheck,
      description:
        "Adherence to marketplace standards, authentic product claims, and safe commercial content.",
      tip: "Avoid unverified superlatives or exaggerated claims.",
    },
  ];

  const getDimensionStatus = (score: number) => {
    if (!hasData) {
      return {
        label: "Ready to Scan",
        badge: "text-slate-400 bg-slate-100 dark:bg-slate-800 border-slate-200 dark:border-slate-700",
        barColor: "bg-slate-200 dark:bg-slate-700",
        textColor: "text-slate-400 dark:text-slate-500",
      };
    }
    if (score >= 80) {
      return {
        label: "High Quality",
        badge: "text-emerald-700 dark:text-emerald-400 bg-emerald-50 dark:bg-emerald-500/10 border-emerald-200 dark:border-emerald-500/20",
        barColor: "bg-gradient-to-r from-emerald-500 to-teal-400",
        textColor: "text-emerald-600 dark:text-emerald-400",
      };
    }
    if (score >= 60) {
      return {
        label: "Fair",
        badge: "text-amber-700 dark:text-amber-400 bg-amber-50 dark:bg-amber-500/10 border-amber-200 dark:border-amber-500/20",
        barColor: "bg-gradient-to-r from-amber-500 to-amber-400",
        textColor: "text-amber-600 dark:text-amber-400",
      };
    }
    return {
      label: "Needs Attention",
      badge: "text-rose-700 dark:text-rose-400 bg-rose-50 dark:bg-rose-500/10 border-rose-200 dark:border-rose-500/20",
      barColor: "bg-gradient-to-r from-rose-500 to-rose-400",
      textColor: "text-rose-600 dark:text-rose-400",
    };
  };

  return (
    <div className="bg-white dark:bg-slate-900/60 border border-slate-200 dark:border-slate-800 rounded-xl p-5 shadow-sm space-y-4 transition-colors">
      {/* Card Header */}
      <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 border-b border-slate-200 dark:border-slate-800 pb-3">
        <div>
          <h3 className="font-semibold text-slate-900 dark:text-slate-100 text-sm flex items-center space-x-2">
            <Sliders className="w-4 h-4 text-emerald-600 dark:text-emerald-400" />
            <span>Catalog Quality Breakdown</span>
          </h3>
          <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
            Balanced scoring evaluated across 5 core product catalog dimensions.
          </p>
        </div>
        <div className="flex items-center space-x-2">
          <span className="text-xs bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300 px-2.5 py-1 rounded-md font-medium border border-slate-200 dark:border-slate-700/60">
            5 Quality Standards
          </span>
        </div>
      </div>

      {/* 5 Dimension Rows */}
      <div className="space-y-3">
        {dimensions.map((dim) => {
          const Icon = dim.icon;
          const status = getDimensionStatus(dim.score);

          return (
            <div
              key={dim.key}
              className="p-3.5 bg-slate-50/80 dark:bg-slate-950/40 border border-slate-200 dark:border-slate-800/80 rounded-lg space-y-2 hover:border-slate-300 dark:hover:border-slate-700 transition-all"
            >
              <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-2 text-xs">
                {/* Title & Weight */}
                <div className="flex items-center space-x-2.5">
                  <div className="h-7 w-7 rounded-lg bg-white dark:bg-slate-900 border border-slate-200 dark:border-slate-800 flex items-center justify-center shrink-0">
                    <Icon className="w-3.5 h-3.5 text-slate-600 dark:text-slate-300" />
                  </div>
                  <div>
                    <span className="font-semibold text-slate-800 dark:text-slate-200 text-xs">
                      {dim.name}
                    </span>
                    <span className="ml-2 text-[10px] bg-slate-200/80 dark:bg-slate-800/80 text-slate-600 dark:text-slate-400 px-1.5 py-0.5 rounded font-mono font-medium">
                      {dim.weight}% Weight
                    </span>
                  </div>
                </div>

                {/* Score & Status Pill */}
                <div className="flex items-center space-x-2.5 self-end sm:self-center">
                  <span className={`text-[10px] px-2 py-0.5 rounded-full border font-medium ${status.badge}`}>
                    {status.label}
                  </span>
                  <span className={`font-mono font-bold text-xs ${status.textColor}`}>
                    {hasData ? `${dim.score} / 100` : "-- / 100"}
                  </span>
                </div>
              </div>

              {/* Score Progress Bar */}
              <div className="w-full bg-slate-200/80 dark:bg-slate-800/80 h-2 rounded-full overflow-hidden">
                <div
                  className={`h-full rounded-full transition-all duration-700 ${status.barColor}`}
                  style={{ width: `${hasData ? dim.score : 0}%` }}
                />
              </div>

              {/* Description & Actionable Tip */}
              <div className="pt-0.5 text-[11px] text-slate-500 dark:text-slate-400 leading-relaxed flex flex-col sm:flex-row sm:items-center justify-between gap-1">
                <span>{dim.description}</span>
                <span className="text-slate-400 dark:text-slate-500 text-[10px] italic shrink-0">
                  Tip: {dim.tip}
                </span>
              </div>
            </div>
          );
        })}
      </div>
    </div>
  );
}
