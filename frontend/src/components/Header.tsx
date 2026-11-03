"use client";

import React, { useState, useEffect } from "react";
import { 
  Sparkles,
  Building2,
  Sun,
  Moon,
  Menu,
  X,
  ChevronRight,
} from "lucide-react";
import { fetchHealth, fetchWorkspace, WorkspaceInfo } from "@/lib/api";

interface HeaderProps {
  onMenuToggle?: () => void;
  isMobileMenuOpen?: boolean;
  activeTabLabel?: string;
}

export default function Header({
  onMenuToggle,
  isMobileMenuOpen = false,
  activeTabLabel,
}: HeaderProps) {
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

    // Connect to live backend health & workspace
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
    <header className="h-16 border-b border-slate-200 dark:border-slate-800 bg-white/95 dark:bg-slate-900/90 backdrop-blur-md px-3 sm:px-6 flex items-center justify-between sticky top-0 z-40 transition-colors">
      {/* Left: Mobile Drawer Toggle + Brand & Platform Identity */}
      <div className="flex items-center space-x-2.5 sm:space-x-3">
        {/* Mobile Hamburger Button (Only on screens < 1024px) */}
        <button
          type="button"
          onClick={onMenuToggle}
          aria-label={isMobileMenuOpen ? "Close navigation menu" : "Open navigation menu"}
          className="lg:hidden p-2 rounded-lg text-slate-600 dark:text-slate-300 hover:bg-slate-100 dark:hover:bg-slate-800 focus:outline-none focus:ring-2 focus:ring-emerald-500/50 transition-colors"
        >
          {isMobileMenuOpen ? (
            <X className="w-5 h-5 text-slate-800 dark:text-slate-100" />
          ) : (
            <Menu className="w-5 h-5 text-slate-800 dark:text-slate-100" />
          )}
        </button>

        {/* Brand Icon */}
        <div className="h-9 w-9 rounded-xl bg-gradient-to-tr from-emerald-600 to-teal-400 flex items-center justify-center shadow-md shadow-emerald-500/20 shrink-0">
          <Sparkles className="w-5 h-5 text-white" />
        </div>

        {/* Brand Name & Tag */}
        <div>
          <div className="flex items-center space-x-2">
            <span className="font-bold text-base sm:text-lg tracking-tight text-slate-900 dark:text-white">
              ShelfWise
            </span>
            <span className="hidden xs:inline-flex text-[11px] px-2 py-0.5 rounded-full bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 font-semibold border border-emerald-500/20">
              Smart Catalog AI
            </span>
          </div>
          <p className="text-[11px] text-slate-500 dark:text-slate-400 hidden sm:block">
            Automated Catalog Quality & Optimization
          </p>
        </div>

        {/* Active Section Breadcrumb (Desktop / Tablet view) */}
        {activeTabLabel && (
          <div className="hidden md:flex items-center space-x-2 pl-3 ml-2 border-l border-slate-200 dark:border-slate-800 text-xs">
            <span className="text-slate-400">Store</span>
            <ChevronRight className="w-3.5 h-3.5 text-slate-400" />
            <span className="font-semibold text-slate-700 dark:text-slate-200">
              {activeTabLabel}
            </span>
          </div>
        )}
      </div>

      {/* Middle: Active Store / Workspace Pill (Tablet & Desktop) */}
      <div className="hidden sm:flex items-center space-x-2.5 bg-slate-100/90 dark:bg-slate-950/70 border border-slate-200 dark:border-slate-800/80 rounded-lg px-3 py-1.5">
        <Building2 className="w-4 h-4 text-emerald-600 dark:text-emerald-400 shrink-0" />
        <div className="flex flex-col text-left">
          <span className="text-[10px] text-slate-500 dark:text-slate-400 uppercase tracking-wider font-semibold">
            Current Store
          </span>
          <span className="text-xs font-semibold text-slate-800 dark:text-slate-200 truncate max-w-[130px] md:max-w-[200px]">
            {workspace?.org_name || "Acme Commerce Demo"}
          </span>
        </div>
      </div>

      {/* Right: Dark/Light Mode Switcher + Live Backend Status */}
      <div className="flex items-center space-x-2 sm:space-x-3">
        {/* Live System Status Pill */}
        <div className="flex items-center space-x-2 text-xs bg-slate-100/90 dark:bg-slate-950/60 border border-slate-200 dark:border-slate-800 px-2.5 sm:px-3 py-1.5 rounded-full">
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
            {apiOnline === null
              ? "Connecting..."
              : apiOnline
              ? "System Ready"
              : "Standby"}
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
