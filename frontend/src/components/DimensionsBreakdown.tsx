"use client";

import React from "react";
import { Sliders, CheckCircle2 } from "lucide-react";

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
      description: "Titles, full descriptions, essential specifications, product images, and identifiers",
    },
    {
      key: "accuracy_and_consistency",
      name: "Data Accuracy & Units",
      weight: 25,
      score: hasData ? (dimensionScores?.accuracy_and_consistency ?? 72) : 0,
      description: "Standard measurement units, valid dimensions, consistent formatting, and unique SKUs",
    },
    {
      key: "content_clarity",
      name: "Content Clarity & Readability",
      weight: 20,
      score: hasData ? (dimensionScores?.content_clarity ?? 58) : 0,
      description: "Engaging and clear titles, readable bullet points, free of repetitive or vague words",
    },
    {
      key: "discoverability",
      name: "Search Discoverability",
      weight: 15,
      score: hasData ? (dimensionScores?.discoverability ?? 65) : 0,
      description: "Rich relevant keywords, standard category taxonomy, and buyer-friendly terms",
    },
    {
      key: "policy_and_claims",
      name: "Store Policy & Brand Safety",
      weight: 5,
      score: hasData ? (dimensionScores?.policy_and_claims ?? 96) : 0,
      description: "Safe product claims, verified statements, and adherence to marketplace guidelines",
    },
  ];

  return (
    <div className="bg-white dark:bg-slate-900/60 border border-slate-200 dark:border-slate-800 rounded-xl p-5 shadow-sm space-y-4 transition-colors">
      <div className="flex items-center justify-between border-b border-slate-200 dark:border-slate-800 pb-3">
        <div>
          <h3 className="font-semibold text-slate-900 dark:text-slate-100 text-sm flex items-center space-x-2">
            <Sliders className="w-4 h-4 text-emerald-600 dark:text-emerald-400" />
            <span>Catalog Quality Breakdown</span>
          </h3>
          <p className="text-xs text-slate-500 dark:text-slate-400 mt-0.5">
            Balanced scoring evaluated across 5 core product catalog dimensions.
          </p>
        </div>
        <span className="text-xs bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-300 px-2.5 py-1 rounded-md font-medium border border-slate-200 dark:border-slate-700/60">
          Standards: v1.0
        </span>
      </div>

      <div className="space-y-3">
        {dimensions.map((dim) => (
          <div
            key={dim.key}
            className="p-3 bg-slate-50 dark:bg-slate-950/40 border border-slate-200 dark:border-slate-800/80 rounded-lg space-y-2 hover:border-slate-300 dark:hover:border-slate-700/80 transition-all"
          >
            <div className="flex items-center justify-between text-xs">
              <div className="flex items-center space-x-2">
                <span className="font-semibold text-slate-800 dark:text-slate-200">{dim.name}</span>
                <span className="text-[10px] bg-slate-200 dark:bg-slate-800/80 text-slate-600 dark:text-slate-400 px-1.5 py-0.5 rounded font-mono">
                  {dim.weight}% weight
                </span>
              </div>
              <div className="flex items-center space-x-3">
                <span className="text-[11px] text-slate-500 dark:text-slate-400">
                  {hasData ? (
                    <span className="text-emerald-600 dark:text-emerald-400 font-medium">Audited</span>
                  ) : (
                    <span className="text-slate-400 dark:text-slate-500 italic">Ready for scan</span>
                  )}
                </span>
                <span
                  className={`font-mono font-bold text-xs ${
                    !hasData
                      ? "text-slate-400 dark:text-slate-500"
                      : dim.score >= 80
                      ? "text-emerald-600 dark:text-emerald-400"
                      : dim.score >= 60
                      ? "text-amber-600 dark:text-amber-400"
                      : "text-rose-600 dark:text-rose-400"
                  }`}
                >
                  {hasData ? `${dim.score} / 100` : "-- / 100"}
                </span>
              </div>
            </div>

            {/* Score progress bar */}
            <div className="w-full bg-slate-200 dark:bg-slate-800/60 h-1.5 rounded-full overflow-hidden">
              <div
                className={`h-full rounded-full transition-all duration-500 ${
                  !hasData
                    ? "bg-slate-300 dark:bg-slate-700"
                    : dim.score >= 80
                    ? "bg-emerald-500"
                    : dim.score >= 60
                    ? "bg-amber-500"
                    : "bg-rose-500"
                }`}
                style={{ width: `${hasData ? dim.score : 0}%` }}
              />
            </div>

            <p className="text-[11px] text-slate-500 dark:text-slate-400 leading-normal">
              {dim.description}
            </p>
          </div>
        ))}
      </div>
    </div>
  );
}
