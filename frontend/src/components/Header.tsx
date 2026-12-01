"use client";

import React, { useState, useEffect, useRef } from "react";
import {
  Sparkles,
  Building2,
  Sun,
  Moon,
  Menu,
  X,
  ChevronRight,
  LogIn,
  LogOut,
} from "lucide-react";
import {
  fetchHealth,
  fetchWorkspace,
  WorkspaceInfo,
  getAuthMeta,
  logout,
  AUTH_CLEARED_EVENT,
  AuthSession,
} from "@/lib/api";
import AuthModal from "@/components/AuthModal";

interface HeaderProps {
  onMenuToggle?: () => void;
  isMobileMenuOpen?: boolean;
  activeTabLabel?: string;
  onAuthChange?: () => void;
}

export default function Header({
  onMenuToggle,
  isMobileMenuOpen = false,
  activeTabLabel,
  onAuthChange,
}: HeaderProps) {
  const [apiOnline, setApiOnline] = useState<boolean | null>(null);
  const [workspace, setWorkspace] = useState<WorkspaceInfo | null>(null);
  const [auth, setAuth] = useState<AuthSession | null>(null);
  const [isDark, setIsDark] = useState<boolean>(true);
  const [authOpen, setAuthOpen] = useState(false);

  const onAuthChangeRef = useRef(onAuthChange);
  onAuthChangeRef.current = onAuthChange;

  const [workspaceError, setWorkspaceError] = useState<string | null>(null);

  const refreshWorkspace = () => {
    fetchWorkspace()
      .then((data) => {
        if (data) setWorkspace(data);
        setWorkspaceError(null);
      })
      .catch((err: any) => {
        setWorkspaceError(err?.message || "Workspace unavailable");
      });
    setAuth(getAuthMeta());
  };

  useEffect(() => {
    const savedTheme = localStorage.getItem("shelfwise_theme");
    if (savedTheme === "light") {
      setIsDark(false);
      document.documentElement.classList.remove("dark");
    } else {
      setIsDark(true);
      document.documentElement.classList.add("dark");
    }

    setAuth(getAuthMeta());

    fetchHealth()
      .then((data) => {
        if (data && data.status === "healthy") setApiOnline(true);
        else setApiOnline(false);
      })
      .catch(() => setApiOnline(false));

    refreshWorkspace();

    // Token expired / 401 / logout elsewhere: reflect signed-out state immediately.
    const onAuthCleared = () => {
      setAuth(null);
      setWorkspace(null);
      setWorkspaceError("Your session has expired. Please sign in again.");
      if (onAuthChangeRef.current) onAuthChangeRef.current();
    };
    window.addEventListener(AUTH_CLEARED_EVENT, onAuthCleared);
    return () => window.removeEventListener(AUTH_CLEARED_EVENT, onAuthCleared);
    // eslint-disable-next-line react-hooks/exhaustive-deps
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

  const handleLogout = () => {
    logout(); // clears token + auth meta; AUTH_CLEARED_EVENT handler resets UI + notifies parent
    setAuth(null);
    setWorkspaceError(null);
    refreshWorkspace();
  };

  return (
    <>
      <header className="h-16 border-b border-slate-200 dark:border-slate-800 bg-white/95 dark:bg-slate-900/90 backdrop-blur-md px-3 sm:px-6 flex items-center justify-between sticky top-0 z-40 transition-colors">
        <div className="flex items-center space-x-2.5 sm:space-x-3">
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

          <div className="h-9 w-9 rounded-xl bg-gradient-to-tr from-emerald-600 to-teal-400 flex items-center justify-center shadow-md shadow-emerald-500/20 shrink-0">
            <Sparkles className="w-5 h-5 text-white" />
          </div>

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

        <div className="hidden sm:flex items-center space-x-2.5 bg-slate-100/90 dark:bg-slate-950/70 border border-slate-200 dark:border-slate-800/80 rounded-lg px-3 py-1.5">
          <Building2 className="w-4 h-4 text-emerald-600 dark:text-emerald-400 shrink-0" />
          <div className="flex flex-col text-left">
            <span className="text-[10px] text-slate-500 dark:text-slate-400 uppercase tracking-wider font-semibold">
              {auth?.email || "Current Store"}
            </span>
            <span className="text-xs font-semibold text-slate-800 dark:text-slate-200 truncate max-w-[130px] md:max-w-[200px]">
              {workspace?.org_name || auth?.org_name || "Acme Commerce Demo"}
            </span>
          </div>
        </div>

        <div className="flex items-center space-x-2 sm:space-x-3">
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
            <span
              className="text-slate-700 dark:text-slate-300 font-medium text-[11px]"
              title={workspaceError || undefined}
            >
              {apiOnline === null
                ? "Connecting..."
                : apiOnline
                ? workspaceError
                  ? "API Ready (workspace issue)"
                  : "System Ready"
                : "Standby"}
            </span>
          </div>

          {auth ? (
            <button
              onClick={handleLogout}
              className="px-2.5 py-1.5 rounded-lg bg-slate-100 hover:bg-slate-200 dark:bg-slate-800 dark:hover:bg-slate-700 text-slate-700 dark:text-slate-300 border border-slate-200 dark:border-slate-700 text-[11px] font-semibold flex items-center space-x-1.5"
              title="Sign out"
            >
              <LogOut className="w-3.5 h-3.5" />
              <span className="hidden sm:inline">Logout</span>
            </button>
          ) : (
            <button
              onClick={() => setAuthOpen(true)}
              className="px-2.5 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white text-[11px] font-semibold flex items-center space-x-1.5"
              title="Sign in"
            >
              <LogIn className="w-3.5 h-3.5" />
              <span className="hidden sm:inline">Login</span>
            </button>
          )}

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

      <AuthModal
        isOpen={authOpen}
        onClose={() => setAuthOpen(false)}
        onAuthSuccess={() => {
          refreshWorkspace();
          if (onAuthChange) onAuthChange();
        }}
      />
    </>
  );
}
