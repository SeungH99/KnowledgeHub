import { act, renderHook, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { resetCsrfToken } from "@/lib/api/client";
import { useConversations } from "./use-conversations";

const A = "11111111-1111-4111-8111-111111111111";
const B = "22222222-2222-4222-8222-222222222222";
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
let responder: (url: string, signal?: AbortSignal | null) => Promise<Response>;

beforeEach(() => {
  resetCsrfToken();
  vi.stubGlobal("fetch", vi.fn((url: string, init: RequestInit = {}) => responder(url, init.signal)));
});
afterEach(() => vi.unstubAllGlobals());

describe("useConversations (사이드바 지난 대화)", () => {
  it("loads the first page for the organization", async () => {
    responder = async () => json({ results: [{ id: "c1", title: "발주 전 승인", updated_at: "2026-12-12T01:00:00Z" }], next: null });

    const { result } = renderHook(() => useConversations(A, "7"));

    expect(result.current.status).toBe("loading");
    await waitFor(() => expect(result.current.status).toBe("ready"));
    expect(result.current.items.map((item) => item.title)).toEqual(["발주 전 승인"]);
  });

  it("is ready and empty for an organization with no saved conversations", async () => {
    responder = async () => json({ results: [], next: null });

    const { result } = renderHook(() => useConversations(A, "7"));

    await waitFor(() => expect(result.current.status).toBe("ready"));
    expect(result.current.items).toEqual([]);
  });

  it("reports a failed request as error and loads again on retry", async () => {
    responder = async () => json({ code: "INTERNAL_ERROR", status: 500 }, 500);
    const { result } = renderHook(() => useConversations(A, "7"));
    await waitFor(() => expect(result.current.status).toBe("error"));

    responder = async () => json({ results: [{ id: "c1", title: "다시", updated_at: "x" }], next: null });
    act(() => result.current.retry());

    await waitFor(() => expect(result.current.status).toBe("ready"));
    expect(result.current.items).toHaveLength(1);
  });

  it("clears the previous organization's list at once when the organization changes, and aborts its request", async () => {
    const aborted: string[] = [];
    responder = (url, signal) =>
      new Promise<Response>((resolve, reject) => {
        signal?.addEventListener("abort", () => {
          aborted.push(url);
          reject(new DOMException("aborted", "AbortError"));
        });
        if (url.includes(B)) resolve(json({ results: [{ id: "b1", title: "B 조직 대화", updated_at: "x" }], next: null }));
      });
    const { result, rerender } = renderHook(({ org }) => useConversations(org, "7"), { initialProps: { org: A } });

    rerender({ org: B });

    expect(result.current.status).toBe("loading");
    expect(result.current.items).toEqual([]);
    await waitFor(() => expect(result.current.items.map((item) => item.title)).toEqual(["B 조직 대화"]));
    expect(aborted).toEqual([expect.stringContaining(A)]);
  });

  it("ignores a late answer for an organization the user already left", async () => {
    let resolveA: (response: Response) => void = () => undefined;
    responder = (url) =>
      url.includes(A)
        ? new Promise<Response>((resolve) => { resolveA = resolve; })
        : Promise.resolve(json({ results: [{ id: "b1", title: "B 조직 대화", updated_at: "x" }], next: null }));
    const { result, rerender } = renderHook(({ org }) => useConversations(org, "7"), { initialProps: { org: A } });
    rerender({ org: B });
    await waitFor(() => expect(result.current.status).toBe("ready"));

    await act(async () => resolveA(json({ results: [{ id: "a1", title: "A 조직 대화", updated_at: "x" }], next: null })));

    expect(result.current.items.map((item) => item.title)).toEqual(["B 조직 대화"]);
  });

  it("starts over when another user signs in inside the same organization (demo account switch)", async () => {
    let call = 0;
    responder = async () => json({ results: [{ id: `c${++call}`, title: call === 1 ? "이전 사용자의 대화" : "새 사용자의 대화", updated_at: "x" }], next: null });
    const { result, rerender } = renderHook(({ user }) => useConversations(A, user), { initialProps: { user: "7" } });
    await waitFor(() => expect(result.current.items.map((item) => item.title)).toEqual(["이전 사용자의 대화"]));

    rerender({ user: "8" });

    expect(result.current.status).toBe("loading");
    expect(result.current.items).toEqual([]);
    await waitFor(() => expect(result.current.items.map((item) => item.title)).toEqual(["새 사용자의 대화"]));
  });
});
