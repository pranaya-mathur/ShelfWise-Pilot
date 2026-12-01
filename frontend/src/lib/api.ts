/**
 * ShelfWise frontend API client.
 * Proxies through Next.js rewrites: /api/v1/* → http://127.0.0.1:8000/v1/*
 */

const API_BASE = "/api/v1";
const TOKEN_KEY = "shelfwise_access_token";
const AUTH_META_KEY = "shelfwise_auth_meta";

/**
 * AUD-011 — Browser session handling (see frontend/docs/hardening/AUTH.md)
 *
 * The access token is a Bearer JWT persisted in localStorage. This is readable
 * by any script running on the origin, so an XSS bug would expose it. Mitigations
 * in this client:
 *   - the JWT `exp` claim is checked before every request; expired tokens are
 *     cleared and the request fails locally with SESSION_EXPIRED_MESSAGE
 *   - a 401 from the API clears token + auth meta
 *   - `logout()` clears everything and notifies listeners (AUTH_CLEARED_EVENT)
 *   - the UI never renders API/LLM content via dangerouslySetInnerHTML
 * Phase 2: move to HttpOnly + Secure + SameSite cookies (needs backend support).
 */

export const SESSION_EXPIRED_MESSAGE = "Your session has expired. Please sign in again.";
/** Dispatched on `window` whenever stored credentials are cleared by the client. */
export const AUTH_CLEARED_EVENT = "shelfwise:auth-cleared";
/** Treat tokens expiring within this window as already expired (clock skew). */
const EXPIRY_SKEW_SECONDS = 5;

export class ApiError extends Error {
  status?: number;
  constructor(message: string, status?: number) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

/** Decode the `exp` claim (seconds since epoch) from a JWT without verifying it. */
export function getTokenExpiry(token: string): number | null {
  try {
    const part = token.split(".")[1];
    if (!part) return null;
    const b64 = part.replace(/-/g, "+").replace(/_/g, "/");
    const padded = b64 + "=".repeat((4 - (b64.length % 4)) % 4);
    const payload = JSON.parse(atob(padded));
    return typeof payload?.exp === "number" ? payload.exp : null;
  } catch {
    return null;
  }
}

/** True only when the token carries an `exp` that is in the past (tokens without `exp` are not treated as expired). */
export function isTokenExpired(token: string, nowMs: number = Date.now()): boolean {
  const exp = getTokenExpiry(token);
  if (exp === null) return false;
  return exp - EXPIRY_SKEW_SECONDS <= Math.floor(nowMs / 1000);
}

function notifyAuthCleared(): void {
  if (typeof window === "undefined") return;
  window.dispatchEvent(new Event(AUTH_CLEARED_EVENT));
}

/** Raw read; does not enforce expiry. */
function readStoredToken(): string | null {
  if (typeof window === "undefined") return null;
  return localStorage.getItem(TOKEN_KEY);
}

/** Returns the stored token, or null (and clears storage) if it has expired. */
export function getAccessToken(): string | null {
  const token = readStoredToken();
  if (!token) return null;
  if (isTokenExpired(token)) {
    clearAuth();
    return null;
  }
  return token;
}

export function setAccessToken(token: string | null, meta?: AuthSession | null): void {
  if (typeof window === "undefined") return;
  if (token) localStorage.setItem(TOKEN_KEY, token);
  else localStorage.removeItem(TOKEN_KEY);

  if (meta) localStorage.setItem(AUTH_META_KEY, JSON.stringify(meta));
  else localStorage.removeItem(AUTH_META_KEY);
}

export function getAuthMeta(): AuthSession | null {
  if (typeof window === "undefined") return null;
  // Drop stale meta together with an expired token.
  const token = readStoredToken();
  if (token && isTokenExpired(token)) {
    clearAuth();
    return null;
  }
  const raw = localStorage.getItem(AUTH_META_KEY);
  if (!raw) return null;
  try {
    return JSON.parse(raw) as AuthSession;
  } catch {
    return null;
  }
}

/** Clear token + auth meta and notify listeners. */
export function clearAuth(): void {
  const had = typeof window !== "undefined" && readStoredToken() !== null;
  setAccessToken(null, null);
  if (had) notifyAuthCleared();
}

/** Explicit user logout: always clears credentials and notifies listeners. */
export function logout(): void {
  setAccessToken(null, null);
  notifyAuthCleared();
}

async function request<T>(
  path: string,
  options: RequestInit = {}
): Promise<T> {
  const headers = new Headers(options.headers || {});
  if (!(options.body instanceof FormData) && !headers.has("Content-Type")) {
    headers.set("Content-Type", "application/json");
  }

  const hadStoredToken = readStoredToken() !== null;
  const token = getAccessToken(); // clears + returns null when expired
  if (hadStoredToken && !token && !headers.has("Authorization")) {
    throw new ApiError(SESSION_EXPIRED_MESSAGE, 401);
  }
  if (token && !headers.has("Authorization")) {
    headers.set("Authorization", `Bearer ${token}`);
  }

  const res = await fetch(`${API_BASE}${path}`, {
    ...options,
    headers,
  });

  if (!res.ok) {
    if (res.status === 401 && token) {
      clearAuth();
    }
    let detail = `Request failed (${res.status})`;
    try {
      const body = await res.json();
      if (typeof body?.detail === "string") detail = body.detail;
      else if (Array.isArray(body?.detail)) {
        detail = body.detail
          .map((d: { msg?: string }) => d.msg || JSON.stringify(d))
          .join("; ");
      } else if (body?.message) detail = body.message;
    } catch {
      // Non-JSON error body: keep the generic status-based message above.
    }
    if (res.status === 401 && token) detail = detail.startsWith("Request failed") ? SESSION_EXPIRED_MESSAGE : detail;
    throw new ApiError(detail, res.status);
  }

  if (res.status === 204) return undefined as T;
  return (await res.json()) as T;
}

// ---------------------------------------------------------------------------
// Shared / Workspace
// ---------------------------------------------------------------------------

export interface HealthResponse {
  status: string;
  environment?: string;
  project?: string;
  version?: string;
}

export interface WorkspaceInfo {
  org_id: string;
  org_name: string;
  status: string;
  plan: string;
  quotas: Record<string, unknown>;
  user_email?: string | null;
  user_role?: string | null;
  auth_mode?: string;
  sku_quota_used?: number | null;
  sku_quota_limit?: number | null;
}

export interface AuthSession {
  access_token: string;
  email: string;
  org_id: string;
  org_name: string;
  user_id: string;
  role: string;
}

export interface TokenResponse {
  access_token: string;
  token_type: string;
  expires_in_minutes: number;
  org_id: string;
  org_name: string;
  user_id: string;
  email: string;
  role: string;
}

export async function registerAccount(payload: {
  email: string;
  password: string;
  full_name?: string;
  org_name?: string;
}): Promise<TokenResponse> {
  const data = await request<TokenResponse>("/auth/register", {
    method: "POST",
    body: JSON.stringify(payload),
  });
  setAccessToken(data.access_token, {
    access_token: data.access_token,
    email: data.email,
    org_id: data.org_id,
    org_name: data.org_name,
    user_id: data.user_id,
    role: data.role,
  });
  return data;
}

export async function loginAccount(payload: {
  email: string;
  password: string;
}): Promise<TokenResponse> {
  const data = await request<TokenResponse>("/auth/login", {
    method: "POST",
    body: JSON.stringify(payload),
  });
  setAccessToken(data.access_token, {
    access_token: data.access_token,
    email: data.email,
    org_id: data.org_id,
    org_name: data.org_name,
    user_id: data.user_id,
    role: data.role,
  });
  return data;
}

export async function fetchMe(): Promise<{
  user_id: string;
  email: string;
  full_name?: string | null;
  active_org_id: string;
  active_org_name: string;
  role: string;
}> {
  return request("/auth/me");
}

export async function fetchHealth(): Promise<HealthResponse> {
  return request<HealthResponse>("/health");
}

export async function fetchWorkspace(): Promise<WorkspaceInfo> {
  return request<WorkspaceInfo>("/workspace");
}

// ---------------------------------------------------------------------------
// Audit
// ---------------------------------------------------------------------------

export interface AuditRun {
  id: string;
  org_id: string;
  rule_set_version: string;
  status: string;
  summary_scores: {
    items_evaluated?: number;
    overall_score?: number;
    missing_specifications?: number;
    descriptions_to_review?: number;
    dimension_scores?: Record<string, number>;
    [key: string]: unknown;
  };
  created_at: string;
}

export interface IssueItem {
  id?: string;
  audit_result_id?: string;
  rule_id?: string;
  field_path: string;
  severity: string;
  evidence?: string;
  message: string;
  created_at?: string;
}

export interface AuditResultItem {
  id: string;
  audit_run_id: string;
  product_version_id: string;
  score: number;
  dimension_scores: Record<string, unknown>;
  created_at: string;
  issues?: IssueItem[];
}

export async function fetchLatestAudit(): Promise<AuditRun | null> {
  return request<AuditRun | null>("/audits/latest");
}

export async function triggerAudit(): Promise<AuditRun> {
  return request<AuditRun>("/audits", {
    method: "POST",
    body: JSON.stringify({ rule_set_version: "v1.0.0" }),
  });
}

export async function fetchAuditResults(
  auditId: string
): Promise<AuditResultItem[]> {
  return request<AuditResultItem[]>(`/audits/${auditId}/results`);
}

// ---------------------------------------------------------------------------
// Catalog / Import
// ---------------------------------------------------------------------------

export interface CatalogUploadResult {
  id: string;
  org_id: string;
  status: string;
  total_rows: number;
  processed_rows: number;
  failed_rows: number;
  checksum?: string | null;
  import_version: number;
  error_summary: Array<Record<string, unknown>>;
  created_at: string;
}

export interface URLImportItemStatus {
  id: string;
  source_url: string;
  item_status: string;
  product_id?: string | null;
  product_version_id?: string | null;
  audit_id?: string | null;
  /** Backend field */
  extracted_title?: string | null;
  /** UI-friendly aliases */
  product_title?: string | null;
  sku?: string | null;
  extractor_tier?: string | null;
  error_code?: string | null;
  error_message?: string | null;
  warnings?: string[];
  created_at?: string;
  updated_at?: string | null;
}

export interface URLImportJobStatus {
  import_id: string;
  status: string;
  source?: string;
  /** UI alias for source */
  source_type?: string;
  source_label?: string | null;
  /** Backend fields */
  total_count?: number;
  succeeded_count?: number;
  failed_count?: number;
  /** UI aliases used by ImportModal */
  total_items: number;
  processed_items: number;
  failed_items: number;
  items: URLImportItemStatus[];
  created_at?: string;
  updated_at?: string | null;
}

export interface URLImportJobCreateResponse {
  url_import_id: string;
  status: string;
  total_urls: number;
  status_url: string;
  created_at: string;
}

function normalizeUrlImportStatus(raw: Record<string, unknown>): URLImportJobStatus {
  const items = ((raw.items as Array<Record<string, unknown>>) || []).map(
    (item) => ({
      ...item,
      product_title:
        (item.product_title as string) ||
        (item.extracted_title as string) ||
        null,
      sku: (item.sku as string) || null,
      extractor_tier: (item.extractor_tier as string) || null,
    })
  ) as URLImportItemStatus[];

  const total =
    (raw.total_items as number) ??
    (raw.total_count as number) ??
    items.length;
  const succeeded =
    (raw.processed_items as number) ??
    (raw.succeeded_count as number) ??
    0;
  const failed =
    (raw.failed_items as number) ?? (raw.failed_count as number) ?? 0;

  return {
    import_id: String(raw.import_id),
    status: String(raw.status),
    source: raw.source as string | undefined,
    source_type: (raw.source_type as string) || (raw.source as string),
    source_label: (raw.source_label as string) || null,
    total_count: total,
    succeeded_count: succeeded,
    failed_count: failed,
    total_items: total,
    processed_items: succeeded,
    failed_items: failed,
    items,
    created_at: raw.created_at as string | undefined,
    updated_at: (raw.updated_at as string) || null,
  };
}

export async function uploadCatalogFile(
  file: File
): Promise<CatalogUploadResult> {
  const form = new FormData();
  form.append("file", file);
  return request<CatalogUploadResult>("/catalogs/imports/upload-direct", {
    method: "POST",
    body: form,
  });
}

export async function seedBlueprintCatalog(): Promise<unknown> {
  return request("/products/seed-blueprint-fixtures", { method: "POST" });
}

export async function createUrlImport(
  urls: string[],
  runAuditAfterImport = true,
  sourceLabel = "direct-url-audit"
): Promise<URLImportJobCreateResponse> {
  return request<URLImportJobCreateResponse>("/catalogs/url-imports", {
    method: "POST",
    body: JSON.stringify({
      urls,
      run_audit_after_import: runAuditAfterImport,
      source_label: sourceLabel,
    }),
  });
}

export async function fetchUrlImportStatus(
  importId: string
): Promise<URLImportJobStatus> {
  const raw = await request<Record<string, unknown>>(
    `/catalogs/url-imports/${importId}`
  );
  return normalizeUrlImportStatus(raw);
}

export async function processUrlImportNow(
  importId: string
): Promise<URLImportJobStatus> {
  const raw = await request<Record<string, unknown>>(
    `/catalogs/url-imports/${importId}/process`,
    { method: "POST" }
  );
  return normalizeUrlImportStatus(raw);
}

// ---------------------------------------------------------------------------
// AI Suggestions / Usage
// ---------------------------------------------------------------------------

export interface FieldProposal {
  field: AiFieldName;
  proposed_text: string;
  supported_by?: string[];
  rationale?: string;
  review_required?: boolean;
}

export interface SuggestionItem {
  id: string;
  product_version_id: string;
  product_id: string;
  sku: string;
  product_title?: string | null;
  prompt_version?: string;
  model_id?: string;
  proposed_patch?: {
    proposals?: FieldProposal[];
    warnings?: string[];
    [key: string]: unknown;
  };
  validation_result?: Record<string, unknown>;
  status: string;
  created_at: string;
  source_url?: string | null;
  extractor_version?: string | null;
  field_provenance?: Record<string, unknown> | null;
}

export interface UsageSummary {
  current_month_tokens: number;
  monthly_token_quota: number;
  quota_used_percentage: number;
  approximate_cost_usd: number;
  total_requests: number;
  by_model: Record<string, unknown>;
}

export async function fetchSuggestions(
  status?: string
): Promise<SuggestionItem[]> {
  const qs = status ? `?status=${encodeURIComponent(status)}` : "";
  return request<SuggestionItem[]>(`/suggestions${qs}`);
}

export type AiFieldName =
  | "title"
  | "description"
  | "seo_title"
  | "meta_description"
  | "bullet_points"
  | "tags"
  | "image_alt_text";

export async function generateSuggestions(
  forceRegenerate = false,
  maxItems = 25,
  fields?: AiFieldName[],
  productIds?: string[]
): Promise<unknown> {
  return request("/suggestions/generate", {
    method: "POST",
    body: JSON.stringify({
      max_items: maxItems,
      force_regenerate: forceRegenerate,
      ...(fields && fields.length ? { fields } : {}),
      ...(productIds && productIds.length ? { product_ids: productIds } : {}),
    }),
  });
}

export async function fetchUsageSummary(): Promise<UsageSummary> {
  return request<UsageSummary>("/usage");
}

// ---------------------------------------------------------------------------
// Review
// ---------------------------------------------------------------------------

export interface ReviewSummary {
  total_suggestions: number;
  pending_review: number;
  approved: number;
  partially_approved: number;
  rejected: number;
  blocked: number;
  changesets_pending_export: number;
}

export interface ReviewDecisionPayload {
  decision: "APPROVE" | "REJECT" | "EDIT_AND_APPROVE";
  approved_fields?: AiFieldName[];
  custom_edits?: Record<string, string>;
  rejection_reason?: string;
}

export interface ApprovedChangesetItem {
  id: string;
  org_id: string;
  product_id: string;
  sku: string;
  product_title?: string | null;
  source_version_id: string;
  source_version_hash: string;
  suggestion_id: string;
  review_decision_id: string;
  applied_patch: {
    title?: string;
    description?: string;
    [key: string]: unknown;
  };
  status: string;
  created_at: string;
  updated_at: string;
}

export async function fetchReviewSummary(): Promise<ReviewSummary> {
  return request<ReviewSummary>("/review/summary");
}

export async function submitReviewDecision(
  suggestionId: string,
  payload: ReviewDecisionPayload
): Promise<unknown> {
  return request(`/suggestions/${suggestionId}/decision`, {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export async function submitBulkDecision(
  suggestionIds: string[],
  decision: "APPROVE" | "REJECT"
): Promise<unknown> {
  return request("/suggestions/bulk-decision", {
    method: "POST",
    body: JSON.stringify({
      suggestion_ids: suggestionIds,
      decision,
      approved_fields: ["title", "description"],
    }),
  });
}

export async function fetchChangesets(
  statusFilter?: string
): Promise<ApprovedChangesetItem[]> {
  const qs = statusFilter
    ? `?status=${encodeURIComponent(statusFilter)}`
    : "";
  return request<ApprovedChangesetItem[]>(`/changesets${qs}`);
}

// ---------------------------------------------------------------------------
// Delivery / Exports
// ---------------------------------------------------------------------------

export interface ExportJobItem {
  id: string;
  org_id: string;
  export_type: string;
  status: string;
  object_key?: string | null;
  checksum?: string | null;
  record_count: number;
  file_size_bytes: number;
  download_url?: string | null;
  created_at: string;
  completed_at?: string | null;
}

export async function triggerExport(
  exportType: "CSV" | "PDF" | "BUNDLE",
  auditRunId?: string
): Promise<ExportJobItem> {
  return request<ExportJobItem>("/exports", {
    method: "POST",
    body: JSON.stringify({
      export_type: exportType,
      audit_run_id: auditRunId || null,
      include_traceability_columns: true,
    }),
  });
}

export async function fetchExports(
  exportType?: string
): Promise<ExportJobItem[]> {
  const qs = exportType
    ? `?export_type=${encodeURIComponent(exportType)}`
    : "";
  return request<ExportJobItem[]>(`/exports${qs}`);
}

/** Authenticated blob download (SW-013) — never open unauthenticated absolute backend URLs. */
export async function downloadExportFile(exportId: string): Promise<void> {
  const headers = new Headers();
  const hadStoredToken = readStoredToken() !== null;
  const token = getAccessToken();
  if (hadStoredToken && !token) throw new ApiError(SESSION_EXPIRED_MESSAGE, 401);
  if (token) headers.set("Authorization", `Bearer ${token}`);

  const res = await fetch(`${API_BASE}/exports/${exportId}/download`, {
    method: "GET",
    headers,
  });
  if (!res.ok) {
    if (res.status === 401 && token) clearAuth();
    let detail = `Download failed (${res.status})`;
    try {
      const body = await res.json();
      if (typeof body?.detail === "string") detail = body.detail;
    } catch {
      // Non-JSON error body: keep the generic status-based message.
    }
    throw new ApiError(detail, res.status);
  }

  const blob = await res.blob();
  const disposition = res.headers.get("content-disposition") || "";
  const match = /filename="?([^"]+)"?/i.exec(disposition);
  const filename = match?.[1] || `shelfwise-export-${exportId}`;
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

// ---------------------------------------------------------------------------
// Shopify
// ---------------------------------------------------------------------------

export interface ShopifyStoreStatusResponse {
  store_id: string;
  platform: string;
  external_store_id: string;
  is_connected: boolean;
  sync_cursor?: string | null;
  total_products: number;
}

export interface ShopifyConnectResponse {
  store_id: string;
  shop_domain: string;
  authorization_url: string;
  mock_mode: boolean;
  is_connected: boolean;
}

export interface ShopifySyncResponse {
  status: string;
  store_id: string;
  products_synced: number;
  new_versions_created: number;
  unchanged_count: number;
  cursor?: string | null;
  message?: string | null;
  new_products?: number | null;
  updated_products?: number | null;
  skipped_unchanged?: number | null;
  skipped_quota?: number | null;
}

export interface PublishJobResponse {
  id: string;
  org_id: string;
  store_id: string;
  approved_changeset_id: string;
  status: string;
  preflight_passed: boolean;
  published_fields: string[];
  verified_live: boolean;
  error_message?: string | null;
  created_at: string;
  completed_at?: string | null;
}

export async function fetchShopifyStatus(): Promise<ShopifyStoreStatusResponse> {
  return request<ShopifyStoreStatusResponse>("/stores/shopify/status");
}

export async function connectShopifyStore(
  shopDomain: string,
  accessToken?: string
): Promise<ShopifyConnectResponse> {
  return request<ShopifyConnectResponse>("/stores/shopify/connect", {
    method: "POST",
    body: JSON.stringify({
      shop_domain: shopDomain,
      access_token: accessToken || null,
    }),
  });
}

export async function syncShopifyCatalog(
  storeId?: string,
  maxProducts = 50
): Promise<ShopifySyncResponse> {
  return request<ShopifySyncResponse>("/stores/shopify/sync", {
    method: "POST",
    body: JSON.stringify({
      store_id: storeId || null,
      max_products: maxProducts,
    }),
  });
}

export async function publishChangesetToShopify(
  changesetId: string,
  storeId?: string
): Promise<PublishJobResponse> {
  return request<PublishJobResponse>("/stores/shopify/publish", {
    method: "POST",
    body: JSON.stringify({
      changeset_id: changesetId,
      store_id: storeId || null,
    }),
  });
}

export async function fetchPublishJobs(): Promise<PublishJobResponse[]> {
  return request<PublishJobResponse[]>("/publish-jobs");
}

// ---------------------------------------------------------------------------
// Observability
// ---------------------------------------------------------------------------

export interface SystemReadinessResponse {
  status: string;
  timestamp?: string;
  environment?: string;
  version?: string;
  checks?: {
    database?: { status: string; latency_ms?: number; error?: string };
    rules_engine?: {
      status: string;
      rules_loaded?: number;
      dimensions_count?: number;
      dimensions?: string[];
      error?: string;
    };
    encryption?: { status: string; algorithm?: string; error?: string };
    storage?: { status: string; provider?: string; bucket?: string };
    [key: string]: unknown;
  };
}

export interface ObservabilityStatsResponse {
  http?: {
    total_requests?: number;
    error_rate_pct?: number;
    latencies_ms?: {
      avg?: number;
      p50?: number;
      p90?: number;
      p95?: number;
      p99?: number;
    };
  };
  [key: string]: unknown;
}

export async function fetchSystemReadiness(): Promise<SystemReadinessResponse> {
  return request<SystemReadinessResponse>("/observability/readiness");
}

export async function fetchObservabilityStats(): Promise<ObservabilityStatsResponse> {
  return request<ObservabilityStatsResponse>("/observability/stats");
}

// ---------------------------------------------------------------------------
// Commercial MVP — Product workspace & durable jobs (SW-018 / SW-030)
// ---------------------------------------------------------------------------

export interface ProductWorkspaceItem {
  id: string;
  sku: string;
  title?: string;
  brand?: string;
  category?: string;
  quality_score?: number | null;
  issue_count?: number;
  variant_count?: number;
  optimization_status?: string;
  data_source?: string;
}

export async function getProductsWorkspace(params: {
  q?: string;
  limit?: number;
  offset?: number;
  store_id?: string;
  category?: string;
}): Promise<{ items: ProductWorkspaceItem[]; total: number; limit: number; offset: number }> {
  const sp = new URLSearchParams({ workspace: "true" });
  if (params.q) sp.set("q", params.q);
  if (params.limit != null) sp.set("limit", String(params.limit));
  if (params.offset != null) sp.set("offset", String(params.offset));
  if (params.store_id) sp.set("store_id", params.store_id);
  if (params.category) sp.set("category", params.category);
  return request(`/products?${sp.toString()}`);
}

export async function getProductDetail(productId: string): Promise<Record<string, unknown>> {
  return request(`/products/${productId}/detail`);
}

export async function bulkAuditProducts(productIds: string[]): Promise<{ job_id: string; status: string }> {
  return request("/products/bulk/audit", {
    method: "POST",
    body: JSON.stringify({ product_ids: productIds }),
  });
}

export interface DurableJob {
  id: string;
  job_type: string;
  status: string;
  progress_current: number;
  progress_total: number;
  error_message?: string | null;
  created_at: string;
}

export async function listDurableJobs(params?: {
  status?: string;
  job_type?: string;
}): Promise<DurableJob[]> {
  const sp = new URLSearchParams();
  if (params?.status) sp.set("status", params.status);
  if (params?.job_type) sp.set("job_type", params.job_type);
  const q = sp.toString();
  return request(`/jobs${q ? `?${q}` : ""}`);
}

export async function cancelDurableJob(jobId: string): Promise<DurableJob> {
  return request(`/jobs/${jobId}/cancel`, { method: "POST" });
}

export async function getDurableJobProgress(
  jobId: string
): Promise<{ percent: number; status: string; progress_current: number; progress_total: number }> {
  return request(`/jobs/${jobId}/progress`);
}

// ----------------------------------------------------------------------------
// Batch B: discovery + data sources + sync
// ----------------------------------------------------------------------------
export interface DiscoverySessionOut {
  id: string;
  source_kind: string;
  seed_url: string;
  seed_host: string;
  allowed_hosts: string[];
  status: string;
  stats: Record<string, unknown>;
  error_code?: string | null;
  error_message?: string | null;
  import_ids: string[];
  created_at: string;
  completed_at?: string | null;
  confirmed_at?: string | null;
}

export interface DiscoveredUrlOut {
  id: string;
  url: string;
  normalized_url: string;
  classification: string;
  reason?: string | null;
  source?: string | null;
  lastmod?: string | null;
  selected: boolean;
  import_id?: string | null;
  missing_since?: string | null;
}

export interface DataSourceOut {
  id: string;
  source_type: string;
  name: string;
  seed_url?: string | null;
  store_id?: string | null;
  sync_mode: string;
  schedule_minutes?: number | null;
  enabled: boolean;
  next_run_at?: string | null;
  last_run_at?: string | null;
  last_success_at?: string | null;
  last_status?: string | null;
  config: Record<string, unknown>;
}

export interface SyncRunOut {
  id: string;
  data_source_id: string;
  mode: string;
  trigger: string;
  status: string;
  pages_fetched: number;
  items_seen: number;
  items_created: number;
  items_updated: number;
  items_unchanged: number;
  items_failed: number;
  items_skipped_fingerprint: number;
  missing_flagged: number;
  deletions_applied: number;
  pagination_complete?: boolean | null;
  error_code?: string | null;
  error_message?: string | null;
  details: Record<string, unknown>;
  created_at: string;
  completed_at?: string | null;
}

export async function createDiscovery(body: {
  seed_url: string;
  source_kind: "website" | "sitemap" | "collection";
  max_urls?: number;
  max_pages?: number;
  exclude_patterns?: string[];
  run_now?: boolean;
}): Promise<DiscoverySessionOut> {
  return request("/discovery", { method: "POST", body: JSON.stringify(body) });
}

export async function getDiscovery(id: string): Promise<DiscoverySessionOut> {
  return request(`/discovery/${id}`);
}

export async function listDiscoveries(limit = 20): Promise<DiscoverySessionOut[]> {
  return request(`/discovery?limit=${limit}`);
}

export async function previewDiscoveryUrls(
  id: string,
  params: { classification?: string; limit?: number; offset?: number } = {}
): Promise<{ items: DiscoveredUrlOut[]; total: number; limit: number; offset: number }> {
  const sp = new URLSearchParams();
  if (params.classification) sp.set("classification", params.classification);
  if (params.limit != null) sp.set("limit", String(params.limit));
  if (params.offset != null) sp.set("offset", String(params.offset));
  const q = sp.toString();
  return request(`/discovery/${id}/urls${q ? `?${q}` : ""}`);
}

export async function updateDiscoverySelection(
  id: string,
  body: { select_ids?: string[]; deselect_ids?: string[]; select_classification?: string }
): Promise<Record<string, unknown>> {
  return request(`/discovery/${id}/selection`, { method: "PATCH", body: JSON.stringify(body) });
}

export async function confirmDiscovery(id: string, body: { run_audit?: boolean } = {}): Promise<Record<string, unknown>> {
  return request(`/discovery/${id}/confirm`, { method: "POST", body: JSON.stringify(body) });
}

export async function listDataSources(): Promise<DataSourceOut[]> {
  return request("/sync/data-sources");
}

export async function createDataSource(body: {
  source_type: string;
  name: string;
  seed_url?: string;
  sync_mode?: string;
  schedule_minutes?: number;
}): Promise<DataSourceOut> {
  return request("/sync/data-sources", { method: "POST", body: JSON.stringify(body) });
}

export async function triggerSync(
  dataSourceId: string,
  body: { mode?: string; run_now?: boolean } = {}
): Promise<SyncRunOut> {
  return request(`/sync/data-sources/${dataSourceId}/sync`, { method: "POST", body: JSON.stringify(body) });
}

export async function listSyncRuns(dataSourceId?: string, limit = 25): Promise<SyncRunOut[]> {
  const sp = new URLSearchParams({ limit: String(limit) });
  if (dataSourceId) sp.set("data_source_id", dataSourceId);
  return request(`/sync/runs?${sp.toString()}`);
}

// ----------------------------------------------------------------------------
// Batch C: audit rule packs + SEO intelligence
// ----------------------------------------------------------------------------
export interface AuditCoverage {
  total_rules: number;
  evaluated: number;
  not_evaluated: number;
  not_applicable: number;
  applicable: number;
  evaluated_ratio: number;
  by_area: Record<string, { pass: number; fail: number; not_applicable: number; not_evaluated: number }>;
  missing_inputs: Record<string, number>;
}

export interface AuditRunV2 {
  id: string;
  rule_set_version: string;
  status: string;
  created_at: string;
  summary_scores: {
    overall_score?: number;
    items_evaluated?: number;
    rule_set_version?: string;
    coverage?: AuditCoverage;
    pack_distribution?: Record<string, number>;
    issues_summary?: { critical: number; warning: number; info: number };
    dimension_scores?: Record<string, number>;
  };
}

export interface AuditRuleDef {
  rule_id: string;
  dimension: string;
  severity: string;
  version: string;
  description: string;
  area?: string | null;
  pack?: string | null;
}

export interface AuditPack {
  pack: string;
  keywords: string[];
  required: { rule: string; label: string; aliases: string[]; severity: string }[];
}

export interface SeoRecommendation {
  rule_id: string;
  severity: string;
  field: string;
  finding: string;
  evidence: string;
  action: string;
  suggested_value?: string | null;
}

export interface SeoOverview {
  products_analyzed: number;
  average_score: number | null;
  top_issues: { rule_id: string; products_affected: number }[];
  missing_inputs: Record<string, number>;
  lowest_scoring: { product_id: string; sku: string; score: number | null; issues: number }[];
  search_volume: null;
  data_limits: string;
}

export interface SeoProductAudit {
  product_id: string;
  sku: string;
  title?: string;
  score: number | null;
  checks_evaluated: number;
  checks_passed: number;
  checks_not_evaluated: number;
  not_evaluated: { rule_id: string; missing_inputs: string[] }[];
  recommendations: SeoRecommendation[];
  data_limits: string;
}

export async function runAuditWithRuleSet(ruleSetVersion: string): Promise<AuditRunV2> {
  return request("/audits", { method: "POST", body: JSON.stringify({ rule_set_version: ruleSetVersion }) });
}

export async function getLatestAuditRun(): Promise<AuditRunV2 | null> {
  return request("/audits/latest");
}

export async function listAuditRules(ruleSetVersion = "v2.0.0"): Promise<AuditRuleDef[]> {
  return request(`/audits/rules?rule_set_version=${encodeURIComponent(ruleSetVersion)}`);
}

export async function getAuditPacks(): Promise<{ rule_set_version: string; packs: AuditPack[] }> {
  return request("/audits/packs");
}

export async function getSeoOverview(): Promise<SeoOverview> {
  return request("/seo/overview");
}

export async function getSeoProduct(productId: string): Promise<SeoProductAudit> {
  return request(`/seo/products/${productId}`);
}

// ---------------------------------------------------------------------------
// Product knowledge, brand policy, AI field registry (Batch D)
// ---------------------------------------------------------------------------

export interface EvidenceOut {
  id: string;
  product_id: string;
  attribute: string;
  value: string;
  source_type: string;
  source_ref: string;
  quote?: string | null;
  status: "ACTIVE" | "CONFLICTED" | "SUPERSEDED" | "REJECTED";
  conflict_group?: string | null;
  conflicts_with_snapshot: boolean;
  resolution_note?: string | null;
  resolved_by?: string | null;
  created_by?: string | null;
  created_at: string;
  deduplicated?: boolean;
}

export interface EvidenceConflictGroup {
  conflict_group: string;
  product_id: string;
  attribute: string;
  conflicts_with_snapshot: boolean;
  evidence: EvidenceOut[];
}

export interface PdfExtractionOut {
  extraction: { status: string; pages: number; chars: number; message: string; ocr_supported: false };
  evidence: EvidenceOut[];
}

export interface PolicyRulesIn {
  banned_terms?: string[];
  forbidden_claims?: string[];
  required_title_terms?: string[];
  preferred_terms?: string[];
  allowed_terms?: string[];
  tone?: string | null;
  max_title_length?: number | null;
  notes?: string | null;
}

export interface BrandPolicyOut {
  id: string;
  name: string;
  scope: "org" | "store";
  store_id?: string | null;
  status: string;
  current_version: number;
  current_version_id?: string | null;
  rules: PolicyRulesIn;
  content_hash?: string | null;
  created_at: string;
}

export interface BrandPolicyVersionOut {
  id: string;
  version: number;
  rules: PolicyRulesIn;
  content_hash: string;
  change_note?: string | null;
  created_by?: string | null;
  created_at: string;
}

export interface EffectivePolicyOut {
  effective: (PolicyRulesIn & {
    policy_version_id: string;
    ignored_overrides: { term: string; scope: string; reason: string }[];
    sources: { scope: string; policy_id: string; version_id: string; version: number }[];
  }) | null;
  system_banned_terms: string[];
  precedence: string[];
}

export interface AiFieldCapability {
  name: AiFieldName;
  label: string;
  kind: string;
  shopify_writable: boolean;
  shopify_target?: string | null;
  max_len?: number | null;
  max_items?: number | null;
  max_item_len?: number | null;
  format: string;
  note?: string;
}

export async function listProductEvidence(productId: string, status?: string): Promise<EvidenceOut[]> {
  const qs = status ? `?status=${encodeURIComponent(status)}` : "";
  return request(`/evidence/products/${productId}${qs}`);
}

export async function addProductEvidence(
  productId: string,
  body: { attribute: string; value: string; source_type?: string; source_ref?: string; quote?: string }
): Promise<EvidenceOut> {
  return request(`/evidence/products/${productId}`, { method: "POST", body: JSON.stringify(body) });
}

export async function uploadEvidencePdf(productId: string, file: File): Promise<PdfExtractionOut> {
  const fd = new FormData();
  fd.append("file", file);
  return request(`/evidence/products/${productId}/pdf`, { method: "POST", body: fd });
}

export async function listEvidenceConflicts(): Promise<EvidenceConflictGroup[]> {
  return request("/evidence/conflicts");
}

export async function resolveEvidenceConflict(
  evidenceId: string,
  decision: "accept" | "reject",
  note: string
): Promise<EvidenceOut> {
  return request(`/evidence/${evidenceId}/resolve`, { method: "POST", body: JSON.stringify({ decision, note }) });
}

export async function listBrandPolicies(includeArchived = false): Promise<BrandPolicyOut[]> {
  return request(`/brand-policies${includeArchived ? "?include_archived=true" : ""}`);
}

export async function createBrandPolicy(body: {
  name: string;
  store_id?: string | null;
  rules: PolicyRulesIn;
  change_note?: string;
}): Promise<BrandPolicyOut> {
  return request("/brand-policies", { method: "POST", body: JSON.stringify(body) });
}

export async function addBrandPolicyVersion(
  policyId: string,
  rules: PolicyRulesIn,
  changeNote?: string
): Promise<BrandPolicyOut> {
  return request(`/brand-policies/${policyId}/versions`, {
    method: "POST",
    body: JSON.stringify({ rules, change_note: changeNote }),
  });
}

export async function listBrandPolicyVersions(policyId: string): Promise<BrandPolicyVersionOut[]> {
  return request(`/brand-policies/${policyId}/versions`);
}

export async function archiveBrandPolicy(policyId: string): Promise<{ id: string; status: string }> {
  return request(`/brand-policies/${policyId}/archive`, { method: "POST" });
}

export async function getEffectivePolicy(storeId?: string): Promise<EffectivePolicyOut> {
  return request(`/brand-policies/effective${storeId ? `?store_id=${storeId}` : ""}`);
}

export async function listAiFields(): Promise<{ fields: AiFieldCapability[]; writeback_note: string }> {
  return request("/ai/fields");
}

// ---------------------------------------------------------------------------
// Monitoring, post-publish, rollback, impact analytics (Batch E)
// ---------------------------------------------------------------------------

export interface MonitoringEventOut {
  id: string;
  event_type: string;
  severity: "INFO" | "WARNING" | "CRITICAL";
  status: "OPEN" | "ACKNOWLEDGED" | "RESOLVED";
  title: string;
  detail?: string | null;
  product_id?: string | null;
  store_id?: string | null;
  occurrence_count: number;
  payload: Record<string, unknown>;
  first_seen_at: string;
  last_seen_at: string;
  resolved_by?: string | null;
  resolution_note?: string | null;
}

export interface MonitoringSummary {
  by_status: Record<string, number>;
  unresolved_by_severity: Record<string, number>;
  unread_notifications: number;
}

export interface NotificationOut {
  id: string;
  event_id: string;
  severity: string;
  title: string;
  body?: string | null;
  read: boolean;
  created_at: string;
}

export interface PostPublishCheckOut {
  id: string;
  publish_job_id: string;
  publish_event_id?: string | null;
  changeset_id: string;
  product_id: string;
  status: string;
  kind: "PUBLISH" | "ROLLBACK";
  previous_version_id?: string | null;
  new_version_id?: string | null;
  rule_set_version?: string | null;
  score_before?: number | null;
  score_after?: number | null;
  score_delta?: number | null;
  issues_before?: number | null;
  issues_after?: number | null;
  fields: string[];
  rollback_changeset_id?: string | null;
  rolled_back_at?: string | null;
  created_at: string;
}

export interface RollbackResultOut {
  rollback_changeset_id: string;
  source_job_id: string;
  fields: string[];
  status: string;
  executed: boolean;
  publish_job?: PublishJobResponse | null;
}

export interface ImpactAnalytics {
  window_days: number;
  totals: {
    publishes_verified: number;
    rollbacks: number;
    publishes_rolled_back: number;
    products_changed: number;
    fields_published: Record<string, number>;
    changesets_by_status: Record<string, number>;
  };
  review: { suggestions_total: number; by_status: Record<string, number> };
  quality: {
    checks_with_scores: number;
    avg_score_before: number | null;
    avg_score_after: number | null;
    avg_score_delta: number | null;
    improved: number;
    regressed: number;
    unchanged: number;
    net_issues_resolved: number;
  };
  timeline: { date: string; publishes: number; avg_score_delta: number | null }[];
  products: { product_id: string; sku?: string | null; title?: string | null; publishes: number; net_score_delta: number }[];
  revenue: null;
  traffic: null;
  conversion: null;
  data_limits: string;
}

export interface OverviewMetrics {
  catalog: { products: number; audited_products: number; avg_quality_score: number | null };
  last_audit: { id: string; rule_set_version: string; created_at: string; overall_score?: number | null } | null;
  ai_review: { suggestions_by_status: Record<string, number>; pending_review: number; blocked: number };
  publishing: { changesets_by_status: Record<string, number>; pending_publish: number; published: number; needs_attention: number };
  monitoring: { unresolved_by_severity: Record<string, number>; unresolved_total: number };
  knowledge: { open_evidence_conflicts: number };
  sync: { status: string; created_at: string } | null;
}

export async function listMonitoringEvents(params: { status?: string; severity?: string } = {}): Promise<{ items: MonitoringEventOut[]; total: number }> {
  const sp = new URLSearchParams();
  if (params.status) sp.set("status", params.status);
  if (params.severity) sp.set("severity", params.severity);
  const qs = sp.toString();
  return request(`/monitoring/events${qs ? `?${qs}` : ""}`);
}

export async function getMonitoringSummary(): Promise<MonitoringSummary> {
  return request("/monitoring/summary");
}

export async function scanMonitoring(): Promise<{ conditions_detected: number; new_events: number; auto_resolved: number }> {
  return request("/monitoring/scan", { method: "POST" });
}

export async function acknowledgeMonitoringEvent(id: string): Promise<MonitoringEventOut> {
  return request(`/monitoring/events/${id}/acknowledge`, { method: "POST" });
}

export async function resolveMonitoringEvent(id: string, note: string): Promise<MonitoringEventOut> {
  return request(`/monitoring/events/${id}/resolve`, { method: "POST", body: JSON.stringify({ note }) });
}

export async function listNotifications(unreadOnly = false): Promise<NotificationOut[]> {
  return request(`/monitoring/notifications${unreadOnly ? "?unread_only=true" : ""}`);
}

export async function listPostPublishChecks(): Promise<PostPublishCheckOut[]> {
  return request("/post-publish");
}

export async function rollbackPublish(jobId: string, reason: string, execute: boolean): Promise<RollbackResultOut> {
  return request(`/post-publish/${jobId}/rollback`, {
    method: "POST",
    headers: { "Idempotency-Key": `rollback-${jobId}-${execute ? "run" : "plan"}-${Date.now()}` },
    body: JSON.stringify({ reason, execute }),
  });
}

export async function getImpactAnalytics(days = 30): Promise<ImpactAnalytics> {
  return request(`/analytics/impact?days=${days}`);
}

export async function getOverviewMetrics(): Promise<OverviewMetrics> {
  return request("/analytics/overview");
}

/* ─── Phase 3 Advanced Intelligence ─── */

export async function listCompetitorSources(): Promise<any[]> {
  return request("/competitors/sources");
}

export async function listCompetitorMatches(params: { match_class?: string } = {}): Promise<any[]> {
  const sp = new URLSearchParams();
  if (params.match_class) sp.set("match_class", params.match_class);
  const qs = sp.toString();
  return request(`/competitors/matches${qs ? `?${qs}` : ""}`);
}

export async function getAssortmentGaps(): Promise<any> {
  return request("/competitors/assortment-gaps");
}

export async function listVisualAssets(productId?: string): Promise<any[]> {
  const qs = productId ? `?product_id=${productId}` : "";
  return request(`/visual/assets${qs}`);
}

export async function listVisualAnalyses(productId?: string): Promise<any[]> {
  const qs = productId ? `?product_id=${productId}` : "";
  return request(`/visual/analyses${qs}`);
}

export async function listDuplicateImageGroups(): Promise<any[]> {
  return request("/visual/duplicates");
}

export async function listCommercialSources(): Promise<any[]> {
  return request("/commercial/sources");
}

export async function getRevenueOverview(days = 30): Promise<any> {
  return request(`/commercial/revenue/overview?days=${days}`);
}

export async function getCommercialImpactWindows(): Promise<any> {
  return request("/commercial/impact-windows");
}

export async function getConnectorCapabilities(): Promise<any> {
  return request("/commercial/connectors/capabilities");
}

export async function listOpportunities(priority?: string): Promise<any[]> {
  const qs = priority ? `?priority=${priority}` : "";
  return request(`/opportunities${qs}`);
}

export async function recomputeOpportunities(productId?: string): Promise<any> {
  const qs = productId ? `?product_id=${productId}` : "";
  return request(`/opportunities/recompute${qs}`, { method: "POST" });
}

export async function getOpportunityConfig(): Promise<any> {
  return request("/opportunities/config");
}

export async function getProductIntelligence(productId: string): Promise<any> {
  return request(`/opportunities/products/${productId}/intelligence`);
}

export async function getIntegrationInventory(): Promise<any> {
  return request("/integrations/inventory");
}

/** Convenience namespace used by newer commercial MVP components. */
export const api = {
  getProductsWorkspace,
  getProductDetail,
  bulkAuditProducts,
  listDurableJobs,
  cancelDurableJob,
  getDurableJobProgress,
  createDiscovery,
  getDiscovery,
  listDiscoveries,
  previewDiscoveryUrls,
  updateDiscoverySelection,
  confirmDiscovery,
  listDataSources,
  createDataSource,
  triggerSync,
  listSyncRuns,
  runAuditWithRuleSet,
  getLatestAuditRun,
  listAuditRules,
  getAuditPacks,
  getSeoOverview,
  getSeoProduct,
  listProductEvidence,
  addProductEvidence,
  uploadEvidencePdf,
  listEvidenceConflicts,
  resolveEvidenceConflict,
  listBrandPolicies,
  createBrandPolicy,
  addBrandPolicyVersion,
  listBrandPolicyVersions,
  archiveBrandPolicy,
  getEffectivePolicy,
  listAiFields,
  generateSuggestions,
  fetchSuggestions,
  listMonitoringEvents,
  getMonitoringSummary,
  scanMonitoring,
  acknowledgeMonitoringEvent,
  resolveMonitoringEvent,
  listNotifications,
  listPostPublishChecks,
  rollbackPublish,
  getImpactAnalytics,
  getOverviewMetrics,
  listCompetitorSources,
  listCompetitorMatches,
  getAssortmentGaps,
  listVisualAssets,
  listVisualAnalyses,
  listDuplicateImageGroups,
  listCommercialSources,
  getRevenueOverview,
  getCommercialImpactWindows,
  getConnectorCapabilities,
  listOpportunities,
  recomputeOpportunities,
  getOpportunityConfig,
  getProductIntelligence,
  getIntegrationInventory,
  fetchPublishJobs,
  fetchWorkspace,
  fetchUsageSummary,
};
