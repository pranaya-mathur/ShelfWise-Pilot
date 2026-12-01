"use client";

import React, { useState, useEffect, useRef } from "react";
import Header from "@/components/Header";
import Sidebar from "@/components/Sidebar";
import DiagnosticCards from "@/components/DiagnosticCards";
import DimensionsBreakdown from "@/components/DimensionsBreakdown";
import IssueTable from "@/components/IssueTable";
import PipelineStatus from "@/components/PipelineStatus";
import SuggestionQueue from "@/components/SuggestionQueue";
import ExportModal from "@/components/ExportModal";
import ImportModal from "@/components/ImportModal";
import IntegrationsWorkspace from "@/components/IntegrationsWorkspace";
import ClaudeConnectorStatus from "@/components/ClaudeConnectorStatus";
import SettingsWorkspace from "@/components/SettingsWorkspace";
import ProductCatalog from "@/components/ProductCatalog";
import JobCenter from "@/components/JobCenter";
import DataSourcesWorkspace from "@/components/DataSourcesWorkspace";
import CatalogAuditWorkspace from "@/components/CatalogAuditWorkspace";
import PublishingCenter from "@/components/PublishingCenter";
import MonitoringCenter from "@/components/MonitoringCenter";
import ImpactAnalytics from "@/components/ImpactAnalytics";
import CompetitorIntelligence from "@/components/CompetitorIntelligence";
import VisualIntelligence from "@/components/VisualIntelligence";
import RevenueIntelligence from "@/components/RevenueIntelligence";
import OpportunityIntelligence from "@/components/OpportunityIntelligence";
import OverviewMetrics from "@/components/OverviewMetrics";
import AiOptimization from "@/components/AiOptimization";
import ProductKnowledge from "@/components/ProductKnowledge";
import BrandPolicies from "@/components/BrandPolicies";
import SeoIntelligence from "@/components/SeoIntelligence";
import {
  ArrowRight,
  Play,
  FileText,
  CheckCircle2,
  RefreshCw,
  UploadCloud,
  Sparkles,
  Download,
  Store,
  Layers,
  ShieldCheck,
  FileSpreadsheet,
} from "lucide-react";
import {
  fetchLatestAudit,
  triggerAudit,
  fetchAuditResults,
  seedBlueprintCatalog,
  uploadCatalogFile,
  fetchSuggestions,
  generateSuggestions,
  fetchUsageSummary,
  fetchReviewSummary,
  triggerExport,
  AuditRun,
  IssueItem,
  SuggestionItem,
  UsageSummary,
  ReviewSummary,
} from "@/lib/api";

export default function Home() {
  const [activeTab, setActiveTab] = useState<string>("dashboard");
  const [auditRun, setAuditRun] = useState<AuditRun | null>(null);
  const [issues, setIssues] = useState<IssueItem[]>([]);
  const [suggestions, setSuggestions] = useState<SuggestionItem[]>([]);
  const [usageSummary, setUsageSummary] = useState<UsageSummary | null>(null);
  const [reviewSummary, setReviewSummary] = useState<ReviewSummary | null>(null);
  const [loading, setLoading] = useState<boolean>(false);
  const [aiGenerating, setAiGenerating] = useState<boolean>(false);
  const [isExportModalOpen, setIsExportModalOpen] = useState<boolean>(false);
  const [isImportModalOpen, setIsImportModalOpen] = useState<boolean>(false);
  const [uploadStatus, setUploadStatus] = useState<string | null>(null);
  const [mobileMenuOpen, setMobileMenuOpen] = useState<boolean>(false);
  const [loadError, setLoadError] = useState<string | null>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);

  // Load latest live audit run, suggestions, usage and review summary on mount
  const loadAuditData = async () => {
    setLoading(true);
    try {
      const [latest, suggList, usage, revSummary] = await Promise.all([
        fetchLatestAudit(),
        fetchSuggestions(),
        fetchUsageSummary(),
        fetchReviewSummary(),
      ]);

      if (latest) {
        setAuditRun(latest);
        const results = await fetchAuditResults(latest.id);
        const allIssues: IssueItem[] = [];
        results.forEach((r) => {
          if (r.issues && r.issues.length > 0) {
            allIssues.push(...r.issues);
          }
        });
        setIssues(allIssues);
      }
      if (suggList) setSuggestions(suggList);
      if (usage) setUsageSummary(usage);
      if (revSummary) setReviewSummary(revSummary);
      setLoadError(null);
    } catch (e: any) {
      // AUD-011: do not swallow load failures; show a banner so stale data is not mistaken for current.
      setLoadError(e?.message || "Failed to load workspace data");
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadAuditData();
  }, []);

  const handleGenerateAI = async () => {
    setAiGenerating(true);
    try {
      await generateSuggestions(true);
      const [updatedSuggs, updatedUsage] = await Promise.all([
        fetchSuggestions(),
        fetchUsageSummary(),
      ]);
      setSuggestions(updatedSuggs);
      setUsageSummary(updatedUsage);
      setActiveTab("review");
    } catch (err: any) {
      alert(`AI Suggestion Generation failed: ${err.message}`);
    } finally {
      setAiGenerating(false);
    }
  };

  const handleRunAudit = async () => {
    setLoading(true);
    try {
      // SW-009: Do not auto-seed demo fixtures into real workspaces.
      // Empty catalogs produce an honest empty audit result.
      const newRun = await triggerAudit();
      if (newRun) {
        setAuditRun(newRun);
        const results = await fetchAuditResults(newRun.id);
        const allIssues: IssueItem[] = [];
        results.forEach((r) => {
          if (r.issues && r.issues.length > 0) {
            allIssues.push(...r.issues);
          }
        });
        setIssues(allIssues);
      }
    } catch (e: any) {
      alert(e?.message || "Failed to run audit. Please ensure FastAPI server is running on port 8000.");
    } finally {
      setLoading(false);
    }
  };

  const handleSeedCatalog = async () => {
    setLoading(true);
    try {
      await seedBlueprintCatalog();
      await handleRunAudit();
    } catch (e: any) {
      alert(`Failed to load sample demo catalog: ${e?.message || "unknown error"}`);
    } finally {
      setLoading(false);
    }
  };

  const handleFileInputChange = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;

    setLoading(true);
    setUploadStatus(`Importing '${file.name}'...`);
    try {
      const res = await uploadCatalogFile(file);
      setUploadStatus(`Imported ${res.processed_rows} products. Running quality scan...`);
      await handleRunAudit();
      setUploadStatus(null);
      setActiveTab("dashboard");
    } catch (err: any) {
      alert(`Import failed: ${err.message}`);
      setUploadStatus(null);
    } finally {
      setLoading(false);
      if (fileInputRef.current) fileInputRef.current.value = "";
    }
  };

  const hasData = Boolean(auditRun && (auditRun.summary_scores?.items_evaluated ?? 0) > 0);
  const summary = auditRun?.summary_scores;

  const getTabTitle = () => {
    switch (activeTab) {
      case "dashboard":
        return {
          title: "Overview",
          desc: "High-level summary of your product catalog quality, health, and optimization progress.",
        };
      case "catalog":
        return {
          title: "Product Catalog",
          desc: "Browse, search, and inspect products, variants, scores, and version history.",
        };
      case "upload":
        return {
          title: "Data Sources",
          desc: "Connect CSV, URL, sitemap, collection, and Shopify sources for catalog acquisition.",
        };
      case "jobs":
        return {
          title: "Job Center",
          desc: "Track durable asynchronous jobs, progress, cancellation, and recovery.",
        };
      case "audit":
        return {
          title: "Catalog Audit",
          desc: "Review detected quality issues across product titles, descriptions, and specifications.",
        };
      case "seo":
        return {
          title: "SEO Intelligence",
          desc: "On-page SEO audit and grounded recommendations from your stored product data (no search-volume estimates).",
        };
      case "optimize":
        return {
          title: "AI Optimization",
          desc: "Generate grounded improvements for title, description, SEO title, meta description, bullets, tags and alt text.",
        };
      case "knowledge":
        return {
          title: "Product Knowledge",
          desc: "Attach evidence (manual facts, text PDFs) to products and resolve conflicting facts before AI uses them.",
        };
      case "policies":
        return {
          title: "Brand Policies",
          desc: "Versioned brand rules applied to every AI proposal, always beneath system safety rules.",
        };
      case "publishing":
        return {
          title: "Publishing",
          desc: "Publish history, post-publish re-audit results, and governed rollback.",
        };
      case "monitoring":
        return {
          title: "Monitoring",
          desc: "Failed, stale or uncertain publishes, sync failures and evidence conflicts, with acknowledge/resolve workflow.",
        };
      case "impact":
        return {
          title: "Impact Analytics",
          desc: "Measured quality change from verified publishes only. No revenue or traffic estimates.",
        };
      case "competitors":
        return {
          title: "Competitor Intelligence",
          desc: "Competitor sources, hybrid matching, benchmarks, and assortment gaps (observation-only).",
        };
      case "visual":
        return {
          title: "Visual Intelligence",
          desc: "Image quality, duplicates, OCR evidence, and catalog consistency — no image generation.",
        };
      case "revenue":
        return {
          title: "Revenue Intelligence",
          desc: "CSV-first commercial metrics and publish impact windows (observed correlation, not causal ROI).",
        };
      case "opportunities":
        return {
          title: "Opportunity Intelligence",
          desc: "Unified control tower scoring catalog, commercial, competitor, visual, and monitoring signals.",
        };
      case "review":
        return {
          title: "Review",
          desc: "Approve or refine smart AI recommendations before applying them to your store.",
        };
      case "shopify":
        return {
          title: "Integrations",
          desc: "Connect Shopify, synchronize catalog listings and publish approved updates to your store.",
        };
      case "reports":
        return {
          title: "Export & Quality Reports",
          desc: "Download updated product catalogs in CSV format or generate executive PDF summaries.",
        };
      case "settings":
        return {
          title: "Settings",
          desc: "Workspace, quota, AI usage, effective brand policy, field writeback rules and system safeguards.",
        };
      default:
        return {
          title: "Catalog Manager",
          desc: "Automated catalog quality audit and optimization platform.",
        };
    }
  };

  const tabInfo = getTabTitle();

  return (
    <div className="min-h-screen flex flex-col bg-slate-50 dark:bg-slate-950 text-slate-900 dark:text-slate-100 transition-colors">
      {/* Hidden File Input for Streaming Ingestion */}
      <input
        type="file"
        ref={fileInputRef}
        onChange={handleFileInputChange}
        accept=".csv,.xlsx"
        className="hidden"
      />

      {/* 1. Global Header */}
      <Header
        onMenuToggle={() => setMobileMenuOpen((prev) => !prev)}
        isMobileMenuOpen={mobileMenuOpen}
        activeTabLabel={tabInfo.title}
        onAuthChange={loadAuditData}
      />

      {/* 2. Main Body: Sidebar + Main Workspace */}
      <div className="flex-1 flex overflow-hidden">
        <Sidebar
          currentTab={activeTab}
          onTabChange={(tab) => {
            setActiveTab(tab);
            setMobileMenuOpen(false);
          }}
          isMobileOpen={mobileMenuOpen}
          onClose={() => setMobileMenuOpen(false)}
          pendingReviewCount={reviewSummary?.pending_review}
        />

        {/* 3. Scrollable Content Area */}
        <main className="flex-1 overflow-y-auto overflow-x-hidden p-4 sm:p-6 lg:p-8 space-y-6">
          {loadError && (
            <div
              role="alert"
              className="flex items-center justify-between gap-3 p-3 rounded-lg bg-rose-50 dark:bg-rose-500/10 border border-rose-200 dark:border-rose-500/20 text-xs text-rose-700 dark:text-rose-300"
            >
              <span>Could not load workspace data: {loadError}</span>
              <button
                type="button"
                onClick={loadAuditData}
                className="px-2 py-1 rounded border border-rose-300 dark:border-rose-500/40 font-semibold hover:bg-rose-100 dark:hover:bg-rose-500/20"
              >
                Retry
              </button>
            </div>
          )}

          {/* Top Title & Universal Action Bar */}
          <div className="flex flex-col sm:flex-row sm:items-center justify-between gap-4 border-b border-slate-200 dark:border-slate-800 pb-5">
            <div>
              <div className="flex items-center space-x-2">
                <h1 className="text-xl font-bold tracking-tight text-slate-900 dark:text-white">
                  {tabInfo.title}
                </h1>
                <span className="text-xs px-2.5 py-0.5 rounded-full bg-emerald-50 dark:bg-emerald-500/10 text-emerald-700 dark:text-emerald-400 border border-emerald-200 dark:border-emerald-500/20 font-medium">
                  Active
                </span>
              </div>
              <p className="text-xs text-slate-500 dark:text-slate-400 mt-1">
                {tabInfo.desc}
              </p>
            </div>

            <div className="flex flex-wrap items-center gap-2.5">
              {uploadStatus && (
                <span className="text-xs text-amber-600 dark:text-amber-300 font-medium animate-pulse">
                  {uploadStatus}
                </span>
              )}

              {/* Direct CSV Upload Button */}
              <button
                onClick={() => fileInputRef.current?.click()}
                disabled={loading}
                className="px-3 py-1.5 rounded-lg bg-white hover:bg-slate-50 dark:bg-slate-800 dark:hover:bg-slate-700 disabled:opacity-50 text-slate-700 dark:text-slate-200 border border-slate-200 dark:border-slate-700 text-xs font-semibold flex items-center space-x-1.5 shadow-sm transition-all"
                title="Select CSV or Excel file to upload"
              >
                <UploadCloud className="w-3.5 h-3.5 text-emerald-600 dark:text-emerald-400" />
                <span>Import File</span>
              </button>

              {/* Sample Catalog Quick Loader */}
              {!hasData && (
                <button
                  onClick={handleSeedCatalog}
                  disabled={loading}
                  className="px-3 py-1.5 rounded-lg bg-white hover:bg-slate-50 dark:bg-slate-800 dark:hover:bg-slate-700 disabled:opacity-50 text-slate-700 dark:text-slate-200 border border-slate-200 dark:border-slate-700 text-xs font-semibold flex items-center space-x-1.5 shadow-sm transition-all"
                  title="Load sample eCommerce products"
                >
                  <Layers className="w-3.5 h-3.5 text-blue-600 dark:text-blue-400" />
                  <span>Try Demo Catalog</span>
                </button>
              )}

              {/* Scan Quality Button */}
              <button
                onClick={handleRunAudit}
                disabled={loading}
                className="px-3 py-1.5 rounded-lg bg-white hover:bg-slate-50 dark:bg-slate-800 dark:hover:bg-slate-700 disabled:opacity-50 text-slate-700 dark:text-slate-200 border border-slate-200 dark:border-slate-700 text-xs font-semibold flex items-center space-x-1.5 shadow-sm transition-all"
              >
                {loading ? (
                  <RefreshCw className="w-3.5 h-3.5 animate-spin" />
                ) : (
                  <Play className="w-3.5 h-3.5 fill-emerald-600 dark:fill-emerald-400 text-emerald-600 dark:text-emerald-400" />
                )}
                <span>{loading ? "Scanning..." : "Scan Quality"}</span>
              </button>

              {/* Generate AI Improvements Button */}
              <button
                onClick={handleGenerateAI}
                disabled={aiGenerating || loading}
                className="px-3.5 py-1.5 rounded-lg bg-emerald-600 hover:bg-emerald-500 disabled:opacity-50 text-white text-xs font-semibold flex items-center space-x-1.5 shadow-sm transition-all"
              >
                {aiGenerating ? (
                  <RefreshCw className="w-3.5 h-3.5 animate-spin" />
                ) : (
                  <Sparkles className="w-3.5 h-3.5" />
                )}
                <span>{aiGenerating ? "Generating..." : "Generate AI Fixes"}</span>
              </button>

              {/* Import Modal Trigger */}
              <button
                onClick={() => setIsImportModalOpen(true)}
                className="px-3 py-1.5 rounded-lg bg-emerald-50 dark:bg-emerald-950/50 hover:bg-emerald-100 dark:hover:bg-emerald-900/50 text-emerald-700 dark:text-emerald-300 border border-emerald-200 dark:border-emerald-800 text-xs font-semibold flex items-center space-x-1.5 shadow-sm transition-all"
                title="Import products via Single URL, Bulk URLs, or CSV"
              >
                <UploadCloud className="w-3.5 h-3.5 text-emerald-600 dark:text-emerald-400" />
                <span>Import Products</span>
              </button>

              {/* Export Modal Trigger */}
              <button
                onClick={() => setIsExportModalOpen(true)}
                className="px-3 py-1.5 rounded-lg bg-white hover:bg-slate-50 dark:bg-slate-800 dark:hover:bg-slate-700 text-emerald-700 dark:text-emerald-400 border border-slate-200 dark:border-slate-700 text-xs font-semibold flex items-center space-x-1.5 shadow-sm transition-all"
                title="Download updated CSV feed or PDF report"
              >
                <Download className="w-3.5 h-3.5 text-emerald-600 dark:text-emerald-400" />
                <span>Export Feed</span>
              </button>
            </div>
          </div>

          {/* TAB 1: DASHBOARD OVERVIEW */}
          {activeTab === "catalog" && <ProductCatalog />}
          {activeTab === "jobs" && <JobCenter />}
          {activeTab === "seo" && <SeoIntelligence />}
          {activeTab === "optimize" && <AiOptimization />}
          {activeTab === "knowledge" && <ProductKnowledge />}
          {activeTab === "policies" && <BrandPolicies />}
          {activeTab === "publishing" && <PublishingCenter />}
          {activeTab === "monitoring" && <MonitoringCenter />}
          {activeTab === "impact" && <ImpactAnalytics />}
          {activeTab === "competitors" && <CompetitorIntelligence />}
          {activeTab === "visual" && <VisualIntelligence />}
          {activeTab === "revenue" && <RevenueIntelligence />}
          {activeTab === "opportunities" && <OpportunityIntelligence />}

          {activeTab === "dashboard" && (
            <div className="space-y-6">
              <OverviewMetrics />
              {/* Pipeline Workflow Banner */}
              <PipelineStatus
                hasData={hasData}
                pendingReviewCount={reviewSummary?.pending_review}
                approvedCount={reviewSummary?.changesets_pending_export}
                onNavigateTab={setActiveTab}
              />

              {/* 4 Scorecards */}
              <DiagnosticCards
                itemsEvaluated={hasData ? (summary?.items_evaluated ?? 0) : 0}
                catalogQualityScore={hasData ? (summary?.overall_score ?? 0) : 0}
                missingSpecifications={hasData ? (summary?.missing_specifications ?? 0) : 0}
                descriptionsToReview={hasData ? (summary?.descriptions_to_review ?? 0) : 0}
                pendingReviewCount={reviewSummary?.pending_review}
                onNavigateToReview={() => setActiveTab("review")}
                onNavigateToIssues={() => setActiveTab("audit")}
              />

              {/* Middle Section: Quality Breakdown & Operations Summary */}
              <div className="grid grid-cols-1 lg:grid-cols-3 gap-6">
                <div className="lg:col-span-2">
                  <DimensionsBreakdown
                    hasData={hasData}
                    dimensionScores={summary?.dimension_scores}
                  />
                </div>

                {/* Clean Operations & Actions Card */}
                <div className="bg-white dark:bg-slate-900/60 border border-slate-200 dark:border-slate-800 rounded-xl p-5 shadow-sm flex flex-col justify-between space-y-4 transition-colors">
                  <div className="space-y-4">
                    <h3 className="font-semibold text-slate-900 dark:text-slate-100 text-sm flex items-center space-x-2">
                      <CheckCircle2 className="w-4 h-4 text-emerald-600 dark:text-emerald-400" />
                      <span>Next Steps & Quick Actions</span>
                    </h3>

                    <div className="space-y-2.5">
                      {/* Review Suggestions Item */}
                      <div
                        onClick={() => setActiveTab("review")}
                        className="p-3 rounded-lg bg-slate-50 dark:bg-slate-950 border border-slate-200 dark:border-slate-800/80 hover:border-emerald-300 dark:hover:border-emerald-500/40 cursor-pointer transition-all flex items-center justify-between group"
                      >
                        <div className="flex items-center space-x-3">
                          <div className="h-8 w-8 rounded-lg bg-emerald-50 dark:bg-emerald-500/10 border border-emerald-200 dark:border-emerald-500/20 flex items-center justify-center shrink-0">
                            <Sparkles className="w-4 h-4 text-emerald-600 dark:text-emerald-400" />
                          </div>
                          <div>
                            <div className="text-xs font-semibold text-slate-800 dark:text-slate-200">
                              Review AI Fixes
                            </div>
                            <div className="text-[11px] text-slate-500 dark:text-slate-400">
                              {reviewSummary?.pending_review ?? 0} suggestions waiting for approval
                            </div>
                          </div>
                        </div>
                        <ArrowRight className="w-4 h-4 text-slate-400 group-hover:text-emerald-600 dark:group-hover:text-emerald-400 group-hover:translate-x-0.5 transition-all" />
                      </div>

                      {/* View Catalog Issues Item */}
                      <div
                        onClick={() => setActiveTab("audit")}
                        className="p-3 rounded-lg bg-slate-50 dark:bg-slate-950 border border-slate-200 dark:border-slate-800/80 hover:border-emerald-300 dark:hover:border-emerald-500/40 cursor-pointer transition-all flex items-center justify-between group"
                      >
                        <div className="flex items-center space-x-3">
                          <div className="h-8 w-8 rounded-lg bg-rose-50 dark:bg-rose-500/10 border border-rose-200 dark:border-rose-500/20 flex items-center justify-center shrink-0">
                            <ShieldCheck className="w-4 h-4 text-rose-600 dark:text-rose-400" />
                          </div>
                          <div>
                            <div className="text-xs font-semibold text-slate-800 dark:text-slate-200">
                              Inspect Catalog Issues
                            </div>
                            <div className="text-[11px] text-slate-500 dark:text-slate-400">
                              {issues.length} items flagged for attention
                            </div>
                          </div>
                        </div>
                        <ArrowRight className="w-4 h-4 text-slate-400 group-hover:text-rose-600 dark:group-hover:text-rose-400 group-hover:translate-x-0.5 transition-all" />
                      </div>

                      {/* Shopify Sync Item */}
                      <div
                        onClick={() => setActiveTab("shopify")}
                        className="p-3 rounded-lg bg-slate-50 dark:bg-slate-950 border border-slate-200 dark:border-slate-800/80 hover:border-emerald-300 dark:hover:border-emerald-500/40 cursor-pointer transition-all flex items-center justify-between group"
                      >
                        <div className="flex items-center space-x-3">
                          <div className="h-8 w-8 rounded-lg bg-blue-50 dark:bg-blue-500/10 border border-blue-200 dark:border-blue-500/20 flex items-center justify-center shrink-0">
                            <Store className="w-4 h-4 text-blue-600 dark:text-blue-400" />
                          </div>
                          <div>
                            <div className="text-xs font-semibold text-slate-800 dark:text-slate-200">
                              Integrations (Shopify)
                            </div>
                            <div className="text-[11px] text-slate-500 dark:text-slate-400">
                              Publish approved updates to store
                            </div>
                          </div>
                        </div>
                        <ArrowRight className="w-4 h-4 text-slate-400 group-hover:text-blue-600 dark:group-hover:text-blue-400 group-hover:translate-x-0.5 transition-all" />
                      </div>
                    </div>
                  </div>

                  {/* Documentation & Integration Guide Link */}
                  <div className="pt-3 border-t border-slate-200 dark:border-slate-800">
                    <a
                      href="http://127.0.0.1:8000/v1/docs"
                      target="_blank"
                      rel="noreferrer"
                      className="w-full flex items-center justify-center space-x-1.5 py-2 px-3 rounded-lg border border-slate-200 dark:border-slate-700 bg-slate-50 hover:bg-slate-100 dark:bg-slate-800/80 dark:hover:bg-slate-700 text-slate-700 dark:text-slate-200 text-xs font-medium transition-all"
                    >
                      <FileText className="w-3.5 h-3.5 text-emerald-600 dark:text-emerald-400" />
                      <span>Store Integration & Guides</span>
                    </a>
                  </div>
                </div>
              </div>
            </div>
          )}

          {/* TAB 2: IMPORT PRODUCTS */}
          {activeTab === "upload" && (
            <div className="space-y-6 max-w-4xl mx-auto">
              <ImportModal
                isEmbedded={true}
                onImportComplete={loadAuditData}
                onNavigateTab={setActiveTab}
              />

              <DataSourcesWorkspace showDiscovery={false} />

              {/* 3 Step Guidance */}
              <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
                <div className="p-4 rounded-xl bg-white dark:bg-slate-900/60 border border-slate-200 dark:border-slate-800 space-y-1">
                  <div className="text-xs font-bold text-emerald-600 dark:text-emerald-400">Step 1</div>
                  <div className="text-sm font-semibold text-slate-800 dark:text-slate-200">Import Source</div>
                  <p className="text-xs text-slate-500 dark:text-slate-400">
                    Import via live Product URL, bulk URL batch, or standard CSV/Excel feeds.
                  </p>
                </div>
                <div className="p-4 rounded-xl bg-white dark:bg-slate-900/60 border border-slate-200 dark:border-slate-800 space-y-1">
                  <div className="text-xs font-bold text-emerald-600 dark:text-emerald-400">Step 2</div>
                  <div className="text-sm font-semibold text-slate-800 dark:text-slate-200">5-D Quality Audit</div>
                  <p className="text-xs text-slate-500 dark:text-slate-400">
                    Deterministic checks for completeness, accuracy, clarity, discoverability & policy.
                  </p>
                </div>
                <div className="p-4 rounded-xl bg-white dark:bg-slate-900/60 border border-slate-200 dark:border-slate-800 space-y-1">
                  <div className="text-xs font-bold text-emerald-600 dark:text-emerald-400">Step 3</div>
                  <div className="text-sm font-semibold text-slate-800 dark:text-slate-200">Grounded Fixes</div>
                  <p className="text-xs text-slate-500 dark:text-slate-400">
                    Review and approve fact-grounded suggestions with side-by-side LCS diffs.
                  </p>
                </div>
              </div>
            </div>
          )}

          {/* TAB 3: CATALOG ISSUES */}
          {activeTab === "audit" && (
            <div className="space-y-6">
              <CatalogAuditWorkspace />
              <IssueTable
                hasData={hasData}
                issues={issues}
                onTriggerAudit={handleRunAudit}
                onSeedCatalog={handleSeedCatalog}
              />
            </div>
          )}

          {/* TAB 4: REVIEW */}
          {activeTab === "review" && (
            <div className="space-y-6">
              <SuggestionQueue
                suggestions={suggestions}
                usageSummary={usageSummary}
                reviewSummary={reviewSummary}
                loading={aiGenerating}
                onGenerateSuggestions={handleGenerateAI}
                onRefreshData={loadAuditData}
              />
            </div>
          )}

          {/* TAB 5: INTEGRATIONS */}
          {activeTab === "shopify" && (
            <div className="space-y-6">
              <ClaudeConnectorStatus />
              <IntegrationsWorkspace onSyncComplete={loadAuditData} />
            </div>
          )}

          {/* TAB 6: EXPORT & REPORTS */}
          {activeTab === "reports" && (
            <div className="space-y-6 max-w-4xl mx-auto">
              <div className="grid grid-cols-1 md:grid-cols-2 gap-6">
                {/* Option 1: CSV Export */}
                <div className="bg-white dark:bg-slate-900/60 border border-slate-200 dark:border-slate-800 rounded-xl p-6 space-y-4 shadow-sm transition-colors flex flex-col justify-between">
                  <div className="space-y-3">
                    <div className="h-10 w-10 rounded-xl bg-emerald-50 dark:bg-emerald-500/10 border border-emerald-200 dark:border-emerald-500/20 flex items-center justify-center text-emerald-600 dark:text-emerald-400">
                      <FileSpreadsheet className="w-5 h-5" />
                    </div>
                    <div>
                      <h3 className="font-bold text-slate-900 dark:text-white text-sm">
                        Updated Product Catalog (CSV)
                      </h3>
                      <p className="text-xs text-slate-500 dark:text-slate-400 mt-1 leading-relaxed">
                        Download a clean product feed ready for your eCommerce store with your approved titles and descriptions seamlessly merged.
                      </p>
                    </div>

                    <div className="p-3 rounded-lg bg-slate-50 dark:bg-slate-950 border border-slate-200 dark:border-slate-800 text-xs">
                      <span className="text-slate-500 dark:text-slate-400">Approved updates ready:</span>
                      <p className="font-bold text-emerald-700 dark:text-emerald-400 mt-0.5">
                        {reviewSummary?.changesets_pending_export ?? 0} products
                      </p>
                    </div>
                  </div>

                  <button
                    onClick={() => {
                      setIsExportModalOpen(true);
                    }}
                    className="w-full py-2 px-4 rounded-lg bg-emerald-600 hover:bg-emerald-500 text-white font-semibold text-xs flex items-center justify-center space-x-2 shadow-sm transition-all"
                  >
                    <Download className="w-4 h-4" />
                    <span>Download Catalog Feed</span>
                  </button>
                </div>

                {/* Option 2: PDF Report */}
                <div className="bg-white dark:bg-slate-900/60 border border-slate-200 dark:border-slate-800 rounded-xl p-6 space-y-4 shadow-sm transition-colors flex flex-col justify-between">
                  <div className="space-y-3">
                    <div className="h-10 w-10 rounded-xl bg-blue-50 dark:bg-blue-500/10 border border-blue-200 dark:border-blue-500/20 flex items-center justify-center text-blue-600 dark:text-blue-400">
                      <FileText className="w-5 h-5" />
                    </div>
                    <div>
                      <h3 className="font-bold text-slate-900 dark:text-white text-sm">
                        Executive Quality Report (PDF)
                      </h3>
                      <p className="text-xs text-slate-500 dark:text-slate-400 mt-1 leading-relaxed">
                        Download a professional summary PDF with your catalog quality scores, 5-area breakdown, and audit verification.
                      </p>
                    </div>

                    <div className="p-3 rounded-lg bg-slate-50 dark:bg-slate-950 border border-slate-200 dark:border-slate-800 text-xs">
                      <span className="text-slate-500 dark:text-slate-400">Latest overall score:</span>
                      <p className="font-bold text-amber-600 dark:text-amber-400 mt-0.5">
                        {hasData ? `${summary?.overall_score ?? 0} / 100` : "Scan required"}
                      </p>
                    </div>
                  </div>

                  <button
                    onClick={() => {
                      setIsExportModalOpen(true);
                    }}
                    className="w-full py-2 px-4 rounded-lg bg-slate-100 hover:bg-slate-200 dark:bg-slate-800 dark:hover:bg-slate-700 text-slate-800 dark:text-slate-200 border border-slate-200 dark:border-slate-700 font-semibold text-xs flex items-center justify-center space-x-2 transition-all"
                  >
                    <Download className="w-4 h-4 text-emerald-600 dark:text-emerald-400" />
                    <span>Download PDF Report</span>
                  </button>
                </div>
              </div>
            </div>
          )}

          {/* TAB 7: SYSTEM HEALTH */}
          {activeTab === "settings" && (
            <div className="space-y-6">
              <SettingsWorkspace />
            </div>
          )}

          {/* Delivery & Export Modal */}
          <ExportModal
            isOpen={isExportModalOpen}
            onClose={() => setIsExportModalOpen(false)}
            reviewSummary={reviewSummary}
            latestAuditId={auditRun?.id}
          />

          {/* 3-Mode Import Switcher & Progress Modal */}
          <ImportModal
            isOpen={isImportModalOpen}
            onClose={() => setIsImportModalOpen(false)}
            onImportComplete={loadAuditData}
            onNavigateTab={setActiveTab}
          />
        </main>
      </div>
    </div>
  );
}
