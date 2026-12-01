import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import {
  AUTH_CLEARED_EVENT,
  ApiError,
  SESSION_EXPIRED_MESSAGE,
  clearAuth,
  fetchWorkspace,
  getAccessToken,
  getAuthMeta,
  getTokenExpiry,
  isTokenExpired,
  loginAccount,
  logout,
  setAccessToken,
  submitReviewDecision,
  downloadExportFile,
} from "./api";
import { makeJwt } from "@/test/jwt";

const META = {
  access_token: "x",
  email: "a@b.co",
  org_id: "o1",
  org_name: "Org",
  user_id: "u1",
  role: "OWNER",
};

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "content-type": "application/json" },
  });
}

describe("JWT expiry helpers", () => {
  it("reads exp and detects expired / valid tokens", () => {
    const valid = makeJwt(3600);
    const expired = makeJwt(-60);
    expect(getTokenExpiry(valid)).toBeGreaterThan(Date.now() / 1000);
    expect(isTokenExpired(valid)).toBe(false);
    expect(isTokenExpired(expired)).toBe(true);
  });

  it("treats tokens expiring within the skew window as expired", () => {
    expect(isTokenExpired(makeJwt(2))).toBe(true);
  });

  it("does not treat opaque / exp-less tokens as expired", () => {
    expect(getTokenExpiry("not-a-jwt")).toBeNull();
    expect(isTokenExpired("not-a-jwt")).toBe(false);
    expect(isTokenExpired(makeJwt(null))).toBe(false);
  });
});

describe("session storage", () => {
  beforeEach(() => localStorage.clear());

  it("getAccessToken returns a valid token", () => {
    const t = makeJwt(3600);
    setAccessToken(t, META);
    expect(getAccessToken()).toBe(t);
  });

  it("getAccessToken clears token + meta and emits event when expired", () => {
    setAccessToken(makeJwt(-10), META);
    const handler = vi.fn();
    window.addEventListener(AUTH_CLEARED_EVENT, handler);
    expect(getAccessToken()).toBeNull();
    expect(localStorage.getItem("shelfwise_access_token")).toBeNull();
    expect(localStorage.getItem("shelfwise_auth_meta")).toBeNull();
    expect(handler).toHaveBeenCalledTimes(1);
    window.removeEventListener(AUTH_CLEARED_EVENT, handler);
  });

  it("getAuthMeta drops stale meta when token is expired", () => {
    setAccessToken(makeJwt(-10), META);
    expect(getAuthMeta()).toBeNull();
    expect(localStorage.getItem("shelfwise_auth_meta")).toBeNull();
  });

  it("logout clears token and auth meta and notifies listeners", () => {
    setAccessToken(makeJwt(3600), META);
    const handler = vi.fn();
    window.addEventListener(AUTH_CLEARED_EVENT, handler);
    logout();
    expect(localStorage.getItem("shelfwise_access_token")).toBeNull();
    expect(getAuthMeta()).toBeNull();
    expect(handler).toHaveBeenCalledTimes(1);
    window.removeEventListener(AUTH_CLEARED_EVENT, handler);
  });

  it("clearAuth is quiet when nothing was stored", () => {
    const handler = vi.fn();
    window.addEventListener(AUTH_CLEARED_EVENT, handler);
    clearAuth();
    expect(handler).not.toHaveBeenCalled();
    window.removeEventListener(AUTH_CLEARED_EVENT, handler);
  });
});

describe("request()", () => {
  const fetchMock = vi.fn();

  beforeEach(() => {
    localStorage.clear();
    fetchMock.mockReset();
    vi.stubGlobal("fetch", fetchMock);
  });
  afterEach(() => vi.unstubAllGlobals());

  it("sends Bearer token for a valid session", async () => {
    setAccessToken(makeJwt(3600), META);
    fetchMock.mockResolvedValue(jsonResponse({ org_id: "o1" }));
    await fetchWorkspace();
    const headers = fetchMock.mock.calls[0][1].headers as Headers;
    expect(headers.get("Authorization")).toMatch(/^Bearer /);
  });

  it("fails locally without a network call when the token is expired, and clears auth", async () => {
    setAccessToken(makeJwt(-30), META);
    await expect(fetchWorkspace()).rejects.toMatchObject({
      name: "ApiError",
      status: 401,
      message: SESSION_EXPIRED_MESSAGE,
    });
    expect(fetchMock).not.toHaveBeenCalled();
    expect(localStorage.getItem("shelfwise_access_token")).toBeNull();
    expect(localStorage.getItem("shelfwise_auth_meta")).toBeNull();
  });

  it("clears the token and emits an event on 401 from the API", async () => {
    setAccessToken(makeJwt(3600), META);
    const handler = vi.fn();
    window.addEventListener(AUTH_CLEARED_EVENT, handler);
    fetchMock.mockResolvedValue(jsonResponse({}, 401));
    const err = await fetchWorkspace().catch((e) => e);
    expect(err).toBeInstanceOf(ApiError);
    expect(err.status).toBe(401);
    expect(err.message).toBe(SESSION_EXPIRED_MESSAGE);
    expect(localStorage.getItem("shelfwise_access_token")).toBeNull();
    expect(getAuthMeta()).toBeNull();
    expect(handler).toHaveBeenCalledTimes(1);
    window.removeEventListener(AUTH_CLEARED_EVENT, handler);
  });

  it("401 on login (no stored token) surfaces backend detail and does not emit auth-cleared", async () => {
    const handler = vi.fn();
    window.addEventListener(AUTH_CLEARED_EVENT, handler);
    fetchMock.mockResolvedValue(jsonResponse({ detail: "Invalid credentials" }, 401));
    await expect(loginAccount({ email: "a@b.co", password: "bad" })).rejects.toThrow(
      "Invalid credentials"
    );
    expect(handler).not.toHaveBeenCalled();
    window.removeEventListener(AUTH_CLEARED_EVENT, handler);
  });

  it("surfaces string, validation-array and message error bodies", async () => {
    fetchMock.mockResolvedValueOnce(jsonResponse({ detail: "Quota exceeded" }, 429));
    await expect(fetchWorkspace()).rejects.toThrow("Quota exceeded");

    fetchMock.mockResolvedValueOnce(
      jsonResponse({ detail: [{ msg: "field required" }, { msg: "bad email" }] }, 422)
    );
    await expect(fetchWorkspace()).rejects.toThrow("field required; bad email");

    fetchMock.mockResolvedValueOnce(jsonResponse({ message: "teapot" }, 418));
    await expect(fetchWorkspace()).rejects.toThrow("teapot");
  });

  it("falls back to a status message for non-JSON failures", async () => {
    fetchMock.mockResolvedValue(new Response("<html>bad gateway</html>", { status: 502 }));
    const err = await fetchWorkspace().catch((e) => e);
    expect(err.message).toBe("Request failed (502)");
    expect(err.status).toBe(502);
  });

  it("propagates network errors (does not swallow)", async () => {
    fetchMock.mockRejectedValue(new TypeError("Failed to fetch"));
    await expect(fetchWorkspace()).rejects.toThrow("Failed to fetch");
  });

  it("review decision failure (e.g. stale suggestion 409) rejects with backend detail", async () => {
    setAccessToken(makeJwt(3600), META);
    fetchMock.mockResolvedValue(
      jsonResponse({ detail: "Suggestion is stale: product changed since generation" }, 409)
    );
    await expect(
      submitReviewDecision("s1", { decision: "APPROVE", approved_fields: ["title"] })
    ).rejects.toMatchObject({ status: 409, message: /stale/ });
    // 409 must not log the user out
    expect(getAccessToken()).not.toBeNull();
  });

  it("downloadExportFile rejects without fetching when session expired", async () => {
    setAccessToken(makeJwt(-30), META);
    await expect(downloadExportFile("e1")).rejects.toThrow(SESSION_EXPIRED_MESSAGE);
    expect(fetchMock).not.toHaveBeenCalled();
  });

  it("downloadExportFile 401 clears auth and surfaces detail", async () => {
    setAccessToken(makeJwt(3600), META);
    fetchMock.mockResolvedValue(jsonResponse({ detail: "Not authenticated" }, 401));
    await expect(downloadExportFile("e1")).rejects.toThrow("Not authenticated");
    expect(localStorage.getItem("shelfwise_access_token")).toBeNull();
  });
});
