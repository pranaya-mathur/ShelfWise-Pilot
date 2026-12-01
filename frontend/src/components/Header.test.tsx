import React from "react";
import { describe, it, expect, vi, beforeEach, afterEach } from "vitest";
import { render, screen, waitFor, act } from "@testing-library/react";

vi.mock("@/components/AuthModal", () => ({ default: () => null }));

import Header from "./Header";
import { setAccessToken, AUTH_CLEARED_EVENT, getAuthMeta } from "@/lib/api";
import { makeJwt } from "@/test/jwt";

const META = {
  access_token: "x",
  email: "owner@shop.example",
  org_id: "o1",
  org_name: "Org",
  user_id: "u1",
  role: "OWNER",
};

describe("Header session handling", () => {
  const fetchMock = vi.fn();
  beforeEach(() => {
    fetchMock.mockReset();
    fetchMock.mockImplementation(async (url: string) => {
      if (String(url).endsWith("/health"))
        return new Response(JSON.stringify({ status: "healthy" }), { status: 200 });
      return new Response(JSON.stringify({ detail: "nope" }), { status: 500 });
    });
    vi.stubGlobal("fetch", fetchMock);
  });
  afterEach(() => vi.unstubAllGlobals());

  it("signs the user out of the UI and notifies the parent when auth is cleared", async () => {
    setAccessToken(makeJwt(3600), META);
    const onAuthChange = vi.fn();
    render(<Header onAuthChange={onAuthChange} />);
    await waitFor(() => expect(screen.getByText(/owner@shop\.example/)).toBeInTheDocument());

    act(() => {
      localStorage.clear();
      window.dispatchEvent(new Event(AUTH_CLEARED_EVENT));
    });
    await waitFor(() =>
      expect(screen.queryByText(/owner@shop\.example/)).not.toBeInTheDocument()
    );
    expect(onAuthChange).toHaveBeenCalled();
  });

  it("does not treat an already-expired stored token as a signed-in user", async () => {
    setAccessToken(makeJwt(-100), META);
    render(<Header />);
    await waitFor(() => expect(fetchMock).toHaveBeenCalled());
    expect(screen.queryByText(/owner@shop\.example/)).not.toBeInTheDocument();
    expect(getAuthMeta()).toBeNull();
  });
});
