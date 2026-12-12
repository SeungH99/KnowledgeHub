import { act, renderHook, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { resetCsrfToken } from "@/lib/api/client";
import { useConversations } from "./use-conversations";

const A = "11111111-1111-4111-8111-111111111111";
const json = (body: unknown) => new Response(JSON.stringify(body), { status: 200, headers: { "Content-Type": "application/json" } });
const item = (id: string, title: string) => ({ id, title, updated_at: "2026-12-12T01:00:00Z" });
let pages: Array<{ results: ReturnType<typeof item>[]; next: string | null }>;
let calls: string[];

beforeEach(() => {
  resetCsrfToken();
  calls = [];
  pages = [{ results: [item("c1", "첫 대화")], next: null }];
  vi.stubGlobal(
    "fetch",
    vi.fn(async (url: string) => {
      calls.push(url);
      return json(pages[Math.min(calls.length - 1, pages.length - 1)]);
    }),
  );
});
afterEach(() => vi.unstubAllGlobals());

describe("useConversations reload, remove, enabled (질의 화면이 목록을 갱신한다)", () => {
  it("reload fetches again and puts the new conversation at the top without going back to loading", async () => {
    pages = [
      { results: [item("c1", "첫 대화")], next: null },
      { results: [item("c2", "새 대화"), item("c1", "첫 대화")], next: null },
    ];
    const { result } = renderHook(() => useConversations(A, "7"));
    await waitFor(() => expect(result.current.status).toBe("ready"));

    act(() => result.current.reload());

    expect(result.current.status).toBe("ready");
    await waitFor(() => expect(result.current.items.map((entry) => entry.id)).toEqual(["c2", "c1"]));
  });

  it("keeps the old list when a reload fails", async () => {
    const { result } = renderHook(() => useConversations(A, "7"));
    await waitFor(() => expect(result.current.status).toBe("ready"));
    vi.stubGlobal("fetch", vi.fn(async () => new Response("{}", { status: 500 })));

    await act(async () => result.current.reload());

    expect(result.current.status).toBe("ready");
    expect(result.current.items.map((entry) => entry.id)).toEqual(["c1"]);
  });

  it("remove drops one conversation from the list at once", async () => {
    pages = [{ results: [item("c1", "첫 대화"), item("c2", "둘째")], next: null }];
    const { result } = renderHook(() => useConversations(A, "7"));
    await waitFor(() => expect(result.current.status).toBe("ready"));

    act(() => result.current.remove("c1"));

    expect(result.current.items.map((entry) => entry.id)).toEqual(["c2"]);
  });

  it("ignores an older response that arrives after a newer reload (the new conversation must not vanish)", async () => {
    const resolvers: Array<(response: Response) => void> = [];
    vi.stubGlobal("fetch", vi.fn((url: string) => new Promise<Response>((resolve) => {
      calls.push(url);
      resolvers.push(resolve);
    })));
    const { result } = renderHook(() => useConversations(A, "7"));
    await waitFor(() => expect(resolvers).toHaveLength(1));

    act(() => result.current.reload());
    await waitFor(() => expect(resolvers).toHaveLength(2));
    await act(async () => resolvers[1](json({ results: [item("c2", "새 대화"), item("c1", "첫 대화")], next: null })));
    await act(async () => resolvers[0](json({ results: [item("c1", "첫 대화")], next: null })));

    expect(result.current.items.map((entry) => entry.id)).toEqual(["c2", "c1"]);
  });

  it("ignores a late reload response after a retry has started a newer read", async () => {
    const resolvers: Array<(response: Response) => void> = [];
    vi.stubGlobal("fetch", vi.fn((url: string) => new Promise<Response>((resolve) => {
      calls.push(url);
      resolvers.push(resolve);
    })));
    const { result } = renderHook(() => useConversations(A, "7"));
    await waitFor(() => expect(resolvers).toHaveLength(1));
    act(() => result.current.reload());
    await waitFor(() => expect(resolvers).toHaveLength(2));

    act(() => result.current.retry());
    await waitFor(() => expect(resolvers).toHaveLength(3));
    await act(async () => resolvers[2](json({ results: [item("c3", "최신")], next: null })));
    await act(async () => resolvers[1](json({ results: [item("c1", "낡은 것")], next: null })));

    expect(result.current.items.map((entry) => entry.id)).toEqual(["c3"]);
  });

  it("does not read the list when it is turned off (another owner already reads it)", async () => {
    renderHook(() => useConversations(A, "7", { enabled: false }));
    await act(async () => undefined);

    expect(calls).toEqual([]);
  });
});
