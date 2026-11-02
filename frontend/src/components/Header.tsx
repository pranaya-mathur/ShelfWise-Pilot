"use client";

import React, { useState, useEffect } from "react";
import { 
  Sparkles,
  Building2,
  Sun,
  Moon,
} from "lucide-react";
import { fetchHealth, fetchWorkspace, WorkspaceInfo } from "@/lib/api";

export default function Header() {
  const [apiOnline, setApiOnline] = useState<boolean | null>(null);
  const [workspace, setWorkspace] = useState<WorkspaceInfo | null>(null);
  const [isDark, setIsDark] = useState<boolean>(true);

  useEffect(() => {
    // Check initial theme from localStorage or document
    const savedTheme = localStorage.getItem("shelfwise_theme");
    if (savedTheme === "light") {
      setIsDark(false);
      document.documentElement.classList.remove("dark");
    } else {
      setIsDark(true);
      document.documentElement.classList.add("dark");
    }

    // Check backend health and workspace info
    fetchHealth()
      .then((data) => {
        if (data && data.status === "healthy") setApiOnline(true);
        else setApiOnline(false);
      })
      .catch(() => setApiOnline(false));

    fetchWorkspace()
      .then((data) => {
        if (data) setWorkspace(data);
      })
      .catch(() => {});
  }, []);

  const toggleTheme = () => {
    if (isDark) {
      document.documentElement.classList.remove("dark");
      localStorage.setItem("shelfwise_theme", "light");
      setIsDark(false);
    } else {
      document.documentElement.classList.add("dark");
      localStorage.setItem("shelfwise_theme", "dark");
      setIsDark(true);
    }
  };

  return (
    <header className="h-16 border-b border-slate-200 dark:border-slate-800 bg-white/90 dark:bg-slate-900/80 backdrop-blur-md px-6 flex items-center justify-between sticky top-0 z-50 transition-colors">
      {/* Brand & Platform Identity */}
      <div className="flex items-center space-x-3">
        <div className="h-9 w-9 rounded-xl bg-gradient-to-tr from-emerald-600 to-teal-400 flex items-center justify-center shadow-md shadow-emerald-500/20">
          <Sparkles className="w-5 h-5 text-white" />
        </div>
        <div>
          <div className="flex items-center space-x-2">
            <span className="font-bold text-lg tracking-tight text-slate-900 dark:text-white">ShelfWise</span>
            <span className="text-[11px] px-2 py-0.5 rounded-full bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 font-semibold border border-emerald-500/20">
              Smart Catalog AI
            </span>
          </div>
          <p className="text-[11px] text-slate-500 dark:text-slate-400 hidden sm:block">Automated Catalog Quality & Optimization</p>
        </div>
      </div>

      {/* Middle: Active Store / Workspace */}
      <div className="flex items-center space-x-2.5 bg-slate-100 dark:bg-slate-950/70 border border-slate-200 dark:border-slate-800/80 rounded-lg px-3 py-1.5">
        <Building2 className="w-4 h-4 text-emerald-600 dark:text-emerald-400" />
        <div className="flex flex-col text-left">
          <span className="text-[10px] text-slate-500 dark:text-slate-400 uppercase tracking-wider font-semibold">Current Workspace</span>
          <span className="text-xs font-semibold text-slate-800 dark:text-slate-200">
            {workspace?.org_name || "Acme Commerce Demo"}
          </span>
        </div>
      </div>

      {/* Right: Dark/Light Toggle + System Status */}
      <div className="flex items-center space-x-3">
        {/* System Status Pill */}
        <div className="flex items-center space-x-2 text-xs bg-slate-100 dark:bg-slate-950/60 border border-slate-200 dark:border-slate-800 px-3 py-1.5 rounded-full">
          <span className="relative flex h-2 w-2">
            <span
              className={`animate-ping absolute inline-flex h-full w-full rounded-full opacity-75 ${
                apiOnline ? "bg-emerald-400" : "bg-amber-400"
              }`}
            />
            <span
              className={`relative inline-flex rounded-full h-2 w-2 ${
                apiOnline ? "bg-emerald-500" : "bg-amber-500"
              }`}
            />
          </span>
          <span className="text-slate-700 dark:text-slate-300 font-medium text-[11px]">
            {apiOnline === null ? "Connecting..." : apiOnline ? "System Ready" : "Standby"}
          </span>
        </div>

        {/* Dark / Light Mode Switcher */}
        <button
          onClick={toggleTheme}
          className="p-2 rounded-lg bg-slate-100 hover:bg-slate-200 dark:bg-slate-800 dark:hover:bg-slate-700 text-slate-700 dark:text-slate-300 border border-slate-200 dark:border-slate-700 transition-all shadow-sm"
          title={isDark ? "Switch to Light Mode" : "Switch to Dark Mode"}
          aria-label="Toggle theme"
        >
          {isDark ? (
            <Sun className="w-4 h-4 text-amber-400 transition-transform rotate-0 hover:rotate-45" />
          ) : (
            <Moon className="w-4 h-4 text-indigo-600 transition-transform rotate-0 hover:-rotate-12" />
          )}
        </button>
      </div>
    </header>
  );
}
