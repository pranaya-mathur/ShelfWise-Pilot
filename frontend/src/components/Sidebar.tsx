"use client";

import React from "react";
import {
  LayoutDashboard,
  UploadCloud,
  FileCheck2,
  GitCompare,
  FileText,
  Store,
  ShieldCheck,
} from "lucide-react";

interface SidebarProps {
  currentTab: string;
  onTabChange: (tab: string) => void;
}

export default function Sidebar({ currentTab, onTabChange }: SidebarProps) {
  const navItems = [
    {
      id: "dashboard",
      label: "Dashboard Overview",
      icon: LayoutDashboard,
      badge: null,
    },
    {
      id: "upload",
      label: "Import Products",
      icon: UploadCloud,
      badge: "CSV / Excel",
    },
    {
      id: "audit",
      label: "Catalog Issues",
      icon: FileCheck2,
      badge: null,
    },
    {
      id: "review",
      label: "Review & Approve",
      icon: GitCompare,
      badge: null,
    },
    {
      id: "shopify",
      label: "Shopify Store Sync",
      icon: Store,
      badge: "Connected",
    },
    {
      id: "reports",
      label: "Export & Reports",
      icon: FileText,
      badge: "CSV / PDF",
    },
    {
      id: "settings",
      label: "System Health",
      icon: ShieldCheck,
      badge: null,
    },
  ];

  return (
    <aside className="w-64 border-r border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900/40 p-4 flex flex-col justify-between shrink-0 transition-colors">
      <div className="space-y-1">
        <div className="px-3 py-2 text-[11px] font-semibold tracking-wider uppercase text-slate-500 dark:text-slate-400">
          Catalog Manager
        </div>

        {navItems.map((item) => {
          const Icon = item.icon;
          const isActive = currentTab === item.id;

          return (
            <button
              key={item.id}
              onClick={() => onTabChange(item.id)}
              className={`w-full flex items-center justify-between px-3 py-2.5 rounded-lg text-sm font-medium transition-all ${
                isActive
                  ? "bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 border border-emerald-500/20 font-semibold shadow-sm"
                  : "text-slate-600 hover:text-slate-900 hover:bg-slate-100 dark:text-slate-300 dark:hover:text-white dark:hover:bg-slate-800/60"
              }`}
            >
              <div className="flex items-center space-x-3">
                <Icon className={`w-4 h-4 ${isActive ? "text-emerald-600 dark:text-emerald-400" : "text-slate-400"}`} />
                <span>{item.label}</span>
              </div>

              {item.badge ? (
                <span className="text-[10px] px-2 py-0.5 rounded-full font-medium bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-400 border border-slate-200 dark:border-slate-700/50">
                  {item.badge}
                </span>
              ) : null}
            </button>
          );
        })}
      </div>

      {/* Trust & Quality Assurance Badge */}
      <div className="p-3.5 rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-950/70 text-xs space-y-1.5">
        <div className="flex items-center space-x-2 text-emerald-600 dark:text-emerald-400 font-semibold text-xs">
          <span className="h-2 w-2 rounded-full bg-emerald-500 animate-pulse" />
          <span>Verified Safe AI</span>
        </div>
        <p className="text-[11px] text-slate-500 dark:text-slate-400 leading-relaxed">
          AI suggestions only use your verified product details. Changes are never published without your review.
        </p>
      </div>
    </aside>
  );
}
