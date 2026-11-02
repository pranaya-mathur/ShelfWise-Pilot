"use client";

import React from "react";
import { Check, Cpu, Sparkles, UserCheck, Send, ShieldCheck } from "lucide-react";

interface PipelineStatusProps {
  hasData?: boolean;
}

export default function PipelineStatus({ hasData = false }: PipelineStatusProps) {
  const steps = [
    { num: "01", name: "Import", desc: "CSV or Store", icon: Cpu, state: hasData ? "completed" : "ready" },
    { num: "02", name: "Standardize", desc: "Clean & Format", icon: Cpu, state: hasData ? "completed" : "idle" },
    { num: "03", name: "Quality Scan", desc: "5-Area Audit", icon: ShieldCheck, state: hasData ? "completed" : "idle" },
    { num: "04", name: "Smart Fixes", desc: "AI Suggestions", icon: Sparkles, state: hasData ? "active" : "idle" },
    { num: "05", name: "Your Review", desc: "Approve or Edit", icon: UserCheck, state: "idle" },
    { num: "06", name: "Publish", desc: "Export or Store Sync", icon: Send, state: "idle" },
  ];

  return (
    <div className="bg-white dark:bg-slate-900/60 border border-slate-200 dark:border-slate-800 rounded-xl p-4 shadow-sm transition-colors">
      <div className="flex items-center justify-between mb-3 text-xs">
        <span className="font-semibold text-slate-700 dark:text-slate-300 uppercase tracking-wider text-[11px]">
          Optimization Workflow: {hasData ? "Active Catalog Ingested" : "Ready to Import Products"}
        </span>
        <span className={`text-[11px] font-mono px-2.5 py-0.5 rounded-full border ${
          hasData 
            ? "text-emerald-700 dark:text-emerald-400 bg-emerald-50 dark:bg-emerald-500/10 border-emerald-200 dark:border-emerald-500/20" 
            : "text-slate-500 dark:text-slate-400 bg-slate-100 dark:bg-slate-950 border-slate-200 dark:border-slate-800"
        }`}>
          {hasData ? "Ready for Review" : "Awaiting Catalog"}
        </span>
      </div>

      <div className="grid grid-cols-2 md:grid-cols-6 gap-2">
        {steps.map((step) => {
          const isCompleted = step.state === "completed";
          const isReady = step.state === "ready";
          const isActive = step.state === "active";

          return (
            <div
              key={step.num}
              className={`p-3 rounded-lg border text-xs transition-all ${
                isCompleted
                  ? "bg-emerald-50/70 dark:bg-slate-950/60 border-emerald-300 dark:border-emerald-500/30 text-emerald-800 dark:text-emerald-300"
                  : isReady
                  ? "bg-emerald-50 dark:bg-emerald-500/5 border-emerald-300 dark:border-emerald-500/30 text-emerald-800 dark:text-emerald-300 ring-1 ring-emerald-400/30"
                  : isActive
                  ? "bg-amber-50 dark:bg-amber-500/10 border-amber-300 dark:border-amber-500/30 text-amber-800 dark:text-amber-200"
                  : "bg-slate-50 dark:bg-slate-950/20 border-slate-200 dark:border-slate-800/80 text-slate-500 dark:text-slate-600"
              }`}
            >
              <div className="flex items-center justify-between">
                <span className="font-mono text-[10px] text-slate-400 dark:text-slate-500">{step.num}</span>
                {isCompleted ? (
                  <Check className="w-3.5 h-3.5 text-emerald-600 dark:text-emerald-400" />
                ) : isReady ? (
                  <span className="relative flex h-2 w-2">
                    <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-emerald-400 opacity-75" />
                    <span className="relative inline-flex rounded-full h-2 w-2 bg-emerald-500" />
                  </span>
                ) : null}
              </div>
              <div className={`mt-1 font-semibold ${isReady || isCompleted ? "text-slate-800 dark:text-slate-200" : "text-slate-500 dark:text-slate-400"}`}>
                {step.name}
              </div>
              <div className="text-[10px] text-slate-500 dark:text-slate-400">{step.desc}</div>
            </div>
          );
        })}
      </div>
    </div>
  );
}
