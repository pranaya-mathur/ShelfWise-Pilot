"use client";

import React, { useEffect } from "react";
import {
  LayoutDashboard,
  UploadCloud,
  FileCheck2,
  GitCompare,
  FileText,
  Store,
  ShieldCheck,
  X,
  Sparkles,
  Package,
  ListTodo,
  Search,
  BookOpen,
  Scale,
  Wand2,
  Activity,
  Rocket,
  TrendingUp,
  Swords,
  ImageIcon,
  CircleDollarSign,
  Target,
} from "lucide-react";

interface SidebarProps {
  currentTab: string;
  onTabChange: (tab: string) => void;
  isMobileOpen?: boolean;
  onClose?: () => void;
  pendingReviewCount?: number;
}

export default function Sidebar({
  currentTab,
  onTabChange,
  isMobileOpen = false,
  onClose,
  pendingReviewCount = 0,
}: SidebarProps) {
  // Prevent body scroll when mobile drawer is open
  useEffect(() => {
    if (isMobileOpen) {
      document.body.style.overflow = "hidden";
    } else {
      document.body.style.overflow = "";
    }
    return () => {
      document.body.style.overflow = "";
    };
  }, [isMobileOpen]);

  // Support closing mobile drawer via Escape key
  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape" && isMobileOpen && onClose) {
        onClose();
      }
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [isMobileOpen, onClose]);

  const navItems = [
    {
      id: "dashboard",
      label: "Overview",
      icon: LayoutDashboard,
      badge: null,
      highlightBadge: false,
    },
    {
      id: "catalog",
      label: "Product Catalog",
      icon: Package,
      badge: null,
      highlightBadge: false,
    },
    {
      id: "upload",
      label: "Data Sources",
      icon: UploadCloud,
      badge: "URL / CSV",
      highlightBadge: false,
    },
    {
      id: "jobs",
      label: "Job Center",
      icon: ListTodo,
      badge: null,
      highlightBadge: false,
    },
    {
      id: "audit",
      label: "Catalog Audit",
      icon: FileCheck2,
      badge: null,
      highlightBadge: false,
    },
    {
      id: "seo",
      label: "SEO Intelligence",
      icon: Search,
      badge: null,
      highlightBadge: false,
    },
    {
      id: "optimize",
      label: "AI Optimization",
      icon: Wand2,
      badge: null,
      highlightBadge: false,
    },
    {
      id: "knowledge",
      label: "Product Knowledge",
      icon: BookOpen,
      badge: null,
      highlightBadge: false,
    },
    {
      id: "policies",
      label: "Brand Policies",
      icon: Scale,
      badge: null,
      highlightBadge: false,
    },
    {
      id: "review",
      label: "Review",
      icon: GitCompare,
      badge: pendingReviewCount > 0 ? `${pendingReviewCount} New` : null,
      highlightBadge: pendingReviewCount > 0,
    },
    {
      id: "publishing",
      label: "Publishing",
      icon: Rocket,
      badge: null,
      highlightBadge: false,
    },
    {
      id: "monitoring",
      label: "Monitoring",
      icon: Activity,
      badge: null,
      highlightBadge: false,
    },
    {
      id: "impact",
      label: "Impact Analytics",
      icon: TrendingUp,
      badge: null,
      highlightBadge: false,
    },
    {
      id: "competitors",
      label: "Competitor Intelligence",
      icon: Swords,
      badge: null,
      highlightBadge: false,
    },
    {
      id: "visual",
      label: "Visual Intelligence",
      icon: ImageIcon,
      badge: null,
      highlightBadge: false,
    },
    {
      id: "revenue",
      label: "Revenue Intelligence",
      icon: CircleDollarSign,
      badge: null,
      highlightBadge: false,
    },
    {
      id: "opportunities",
      label: "Opportunity Intelligence",
      icon: Target,
      badge: null,
      highlightBadge: false,
    },
    {
      id: "shopify",
      label: "Integrations",
      icon: Store,
      badge: "Live Store",
      highlightBadge: false,
    },
    {
      id: "reports",
      label: "Export & Reports",
      icon: FileText,
      badge: "CSV / PDF",
      highlightBadge: false,
    },
    {
      id: "settings",
      label: "Settings",
      icon: ShieldCheck,
      badge: null,
      highlightBadge: false,
    },
  ];

  const handleItemClick = (tabId: string) => {
    onTabChange(tabId);
    if (onClose) {
      onClose();
    }
  };

  const renderNavList = () => (
    <nav className="space-y-1">
      {navItems.map((item) => {
        const Icon = item.icon;
        const isActive = currentTab === item.id;

        return (
          <button
            key={item.id}
            onClick={() => handleItemClick(item.id)}
            className={`w-full flex items-center justify-between px-3 py-2.5 rounded-lg text-sm font-medium transition-all ${
              isActive
                ? "bg-emerald-500/10 text-emerald-600 dark:text-emerald-400 border border-emerald-500/20 font-semibold shadow-sm"
                : "text-slate-600 hover:text-slate-900 hover:bg-slate-100 dark:text-slate-300 dark:hover:text-white dark:hover:bg-slate-800/60"
            }`}
          >
            <div className="flex items-center space-x-3 truncate">
              <Icon
                className={`w-4 h-4 shrink-0 ${
                  isActive
                    ? "text-emerald-600 dark:text-emerald-400"
                    : "text-slate-400"
                }`}
              />
              <span className="truncate">{item.label}</span>
            </div>

            {item.badge ? (
              <span
                className={`text-[10px] px-2 py-0.5 rounded-full font-medium shrink-0 ml-2 ${
                  item.highlightBadge
                    ? "bg-emerald-500/15 text-emerald-600 dark:text-emerald-400 border border-emerald-500/30 animate-pulse font-semibold"
                    : "bg-slate-100 dark:bg-slate-800 text-slate-600 dark:text-slate-400 border border-slate-200 dark:border-slate-700/50"
                }`}
              >
                {item.badge}
              </span>
            ) : null}
          </button>
        );
      })}
    </nav>
  );

  const renderTrustBadge = () => (
    <div className="p-3.5 rounded-xl border border-slate-200 dark:border-slate-800 bg-slate-50 dark:bg-slate-950/70 text-xs space-y-1.5 shrink-0">
      <div className="flex items-center space-x-2 text-emerald-600 dark:text-emerald-400 font-semibold text-xs">
        <span className="h-2 w-2 rounded-full bg-emerald-500 animate-pulse" />
        <span>Verified Safe AI</span>
      </div>
      <p className="text-[11px] text-slate-500 dark:text-slate-400 leading-relaxed">
        AI suggestions only use your verified product details. Changes are never published without your direct review.
      </p>
    </div>
  );

  return (
    <>
      {/* 1. Mobile Drawer Overlay (Screens < 1024px) */}
      {isMobileOpen && (
        <div className="fixed inset-0 z-50 lg:hidden flex">
          {/* Backdrop Blur Overlay */}
          <div
            className="fixed inset-0 bg-slate-900/60 backdrop-blur-sm transition-opacity"
            onClick={onClose}
            aria-hidden="true"
          />

          {/* Slide-out Drawer Menu */}
          <aside className="relative w-72 max-w-[85vw] bg-white dark:bg-slate-900 border-r border-slate-200 dark:border-slate-800 p-4 flex flex-col justify-between shadow-2xl z-50">
            <div className="space-y-4">
              {/* Drawer Header: Brand + Close Icon */}
              <div className="flex items-center justify-between pb-3 border-b border-slate-200 dark:border-slate-800">
                <div className="flex items-center space-x-2.5">
                  <div className="h-8 w-8 rounded-lg bg-gradient-to-tr from-emerald-600 to-teal-400 flex items-center justify-center shadow-md shadow-emerald-500/20">
                    <Sparkles className="w-4 h-4 text-white" />
                  </div>
                  <div>
                    <span className="font-bold text-base text-slate-900 dark:text-white tracking-tight">
                      ShelfWise
                    </span>
                    <span className="block text-[10px] text-emerald-600 dark:text-emerald-400 font-medium">
                      Smart Catalog AI
                    </span>
                  </div>
                </div>

                <button
                  onClick={onClose}
                  className="p-1.5 rounded-lg text-slate-500 hover:text-slate-800 dark:text-slate-400 dark:hover:text-slate-100 hover:bg-slate-100 dark:hover:bg-slate-800 transition-colors"
                  aria-label="Close navigation menu"
                >
                  <X className="w-5 h-5" />
                </button>
              </div>

              {/* Navigation Links */}
              <div>
                <div className="px-3 pb-2 text-[11px] font-semibold tracking-wider uppercase text-slate-500 dark:text-slate-400">
                  Store Navigation
                </div>
                {renderNavList()}
              </div>
            </div>

            {/* Quality Safeguards Footer Badge */}
            {renderTrustBadge()}
          </aside>
        </div>
      )}

      {/* 2. Desktop Permanent Sidebar (Screens >= 1024px) */}
      <aside className="hidden lg:flex lg:flex-col lg:w-64 border-r border-slate-200 dark:border-slate-800 bg-white dark:bg-slate-900/40 p-4 justify-between shrink-0 transition-colors">
        <div className="space-y-1">
          <div className="px-3 py-2 text-[11px] font-semibold tracking-wider uppercase text-slate-500 dark:text-slate-400">
            Store Navigation
          </div>
          {renderNavList()}
        </div>

        {renderTrustBadge()}
      </aside>
    </>
  );
}
