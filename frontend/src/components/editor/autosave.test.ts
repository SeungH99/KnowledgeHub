import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { AUTOSAVE_IDLE_MS, AUTOSAVE_MAX_MS, Autosaver, type AutosaveState } from "./autosave";

// 자동 저장(DR39): 마지막 입력 2초 뒤, 계속 입력해도 10초마다, 요청은 하나만 날고 그 사이의 변경은 최신 것 하나로 합친다.
let sent: Array<{ content: string; keepalive: boolean }>;
let gate: Array<{ resolve: () => void; reject: (error: unknown) => void }>;
let states: AutosaveState[];
let auto: Autosaver;

function manual() {
  return (content: string, options: { keepalive: boolean }) => {
    sent.push({ content, ...options });
    return new Promise<void>((resolve, reject) => gate.push({ resolve, reject }));
  };
}

function make(send: (content: string, options: { keepalive: boolean }) => Promise<void> = manual()) {
  auto = new Autosaver({ send, onState: (state) => states.push(state), baseline: "처음" });
}

beforeEach(() => {
  vi.useFakeTimers();
  vi.setSystemTime(new Date("2026-12-13T12:00:00Z"));
  sent = [];
  gate = [];
  states = [];
});
afterEach(() => {
  auto?.stop();
  vi.useRealTimers();
});

const settle = () => vi.advanceTimersByTimeAsync(0);

describe("when it sends", () => {
  it("sends the latest content 2 seconds after the last edit", async () => {
    make();
    auto.change("가");
    await vi.advanceTimersByTimeAsync(AUTOSAVE_IDLE_MS - 1);
    expect(sent).toHaveLength(0);
    auto.change("가나");
    await vi.advanceTimersByTimeAsync(AUTOSAVE_IDLE_MS - 1);
    expect(sent).toHaveLength(0);
    await vi.advanceTimersByTimeAsync(1);
    expect(sent).toEqual([{ content: "가나", keepalive: false }]);
  });

  it("does not send when the text is back to what the server has", async () => {
    make();
    auto.change("가");
    auto.change("처음");
    await vi.advanceTimersByTimeAsync(AUTOSAVE_MAX_MS * 2);
    expect(sent).toHaveLength(0);
  });

  it("sends at least every 10 seconds while typing never pauses", async () => {
    make();
    for (let second = 0; second < 10; second += 1) {
      auto.change(`글 ${second}`);
      await vi.advanceTimersByTimeAsync(1000);
    }
    expect(sent).toEqual([{ content: "글 9", keepalive: false }]);
  });

  it("keeps one request in flight and sends the newest content once when it comes back", async () => {
    make();
    auto.change("하나");
    await vi.advanceTimersByTimeAsync(AUTOSAVE_IDLE_MS);
    expect(sent.map((item) => item.content)).toEqual(["하나"]);

    auto.change("둘");
    auto.change("셋");
    await vi.advanceTimersByTimeAsync(AUTOSAVE_MAX_MS * 2);
    expect(sent).toHaveLength(1); // 앞 요청이 아직 안 돌아왔다

    gate[0].resolve();
    await settle();
    await vi.advanceTimersByTimeAsync(AUTOSAVE_IDLE_MS);
    expect(sent.map((item) => item.content)).toEqual(["하나", "셋"]);
  });
});

describe("what it reports", () => {
  it("goes saving, then saved with the time of the save", async () => {
    make();
    auto.change("가");
    await vi.advanceTimersByTimeAsync(AUTOSAVE_IDLE_MS);
    expect(states.at(-1)).toEqual({ kind: "saving" });
    gate[0].resolve();
    await settle();
    expect(states.at(-1)).toEqual({ kind: "saved", at: new Date("2026-12-13T12:00:02Z") });
  });

  it("goes failed with the error, keeps the content, and does not retry by itself", async () => {
    make();
    auto.change("가");
    await vi.advanceTimersByTimeAsync(AUTOSAVE_IDLE_MS);
    const error = new Error("down");
    gate[0].reject(error);
    await settle();
    expect(states.at(-1)).toEqual({ kind: "failed", error });
    await vi.advanceTimersByTimeAsync(AUTOSAVE_MAX_MS * 3);
    expect(sent).toHaveLength(1);
    expect(auto.hasUnsaved()).toBe(true);
  });

  it("tries again on the next edit after a failure, and on retry()", async () => {
    make();
    auto.change("가");
    await vi.advanceTimersByTimeAsync(AUTOSAVE_IDLE_MS);
    gate[0].reject(new Error("down"));
    await settle();

    auto.change("가나");
    await vi.advanceTimersByTimeAsync(AUTOSAVE_IDLE_MS);
    expect(sent.map((item) => item.content)).toEqual(["가", "가나"]);
    gate[1].reject(new Error("down"));
    await settle();

    void auto.retry();
    expect(sent.map((item) => item.content)).toEqual(["가", "가나", "가나"]);
    gate[2].resolve();
    await settle();
    expect(states.at(-1)?.kind).toBe("saved");
    expect(auto.hasUnsaved()).toBe(false);
  });
});

describe("after a failure the server's content is uncertain", () => {
  it("still sends when the text goes back to what the server had, because the failed request may have reached it", async () => {
    make();
    auto.change("가");
    await vi.advanceTimersByTimeAsync(AUTOSAVE_IDLE_MS);
    gate[0].reject(new Error("down"));
    await settle();
    auto.change("처음"); // 되돌렸다
    expect(auto.hasUnsaved()).toBe(true);
    await vi.advanceTimersByTimeAsync(AUTOSAVE_IDLE_MS);
    expect(sent.map((item) => item.content)).toEqual(["가", "처음"]);
    gate[1].resolve();
    await settle();
    expect(states.at(-1)?.kind).toBe("saved");
    expect(auto.hasUnsaved()).toBe(false);
  });

  it("retry() sends the unchanged text again after a failure instead of reporting it saved", async () => {
    make();
    auto.change("가");
    await vi.advanceTimersByTimeAsync(AUTOSAVE_IDLE_MS);
    gate[0].reject(new Error("down"));
    await settle();
    auto.change("처음");
    void auto.retry();
    expect(sent.map((item) => item.content)).toEqual(["가", "처음"]);
  });
});

describe("flush", () => {
  it("sends right away and resolves true when it was saved", async () => {
    make();
    auto.change("가");
    const done = auto.flush();
    expect(sent).toEqual([{ content: "가", keepalive: false }]);
    gate[0].resolve();
    await expect(done).resolves.toBe(true);
  });

  it("resolves true at once when nothing changed", async () => {
    make();
    await expect(auto.flush()).resolves.toBe(true);
    expect(sent).toHaveLength(0);
  });

  it("waits for the request in flight, then sends what was typed meanwhile", async () => {
    make();
    auto.change("하나");
    await vi.advanceTimersByTimeAsync(AUTOSAVE_IDLE_MS);
    auto.change("둘");
    const done = auto.flush();
    expect(sent).toHaveLength(1);
    gate[0].resolve();
    await settle();
    expect(sent.map((item) => item.content)).toEqual(["하나", "둘"]);
    gate[1].resolve();
    await expect(done).resolves.toBe(true);
  });

  it("resolves false when the save fails, so the caller does not save a new version", async () => {
    make();
    auto.change("가");
    const done = auto.flush();
    gate[0].reject(new Error("down"));
    await expect(done).resolves.toBe(false);
  });
});

describe("leaving the page", () => {
  it("makes one last send with keepalive when something is unsent", () => {
    make();
    auto.change("가");
    auto.flushOnHide();
    expect(sent).toEqual([{ content: "가", keepalive: true }]);
  });

  it("sends nothing when everything is saved", () => {
    make();
    auto.flushOnHide();
    expect(sent).toHaveLength(0);
  });
});

describe("stop", () => {
  it("cancels the timer and sends nothing afterwards, even on edits", async () => {
    make();
    auto.change("가");
    auto.stop();
    auto.change("가나");
    await vi.advanceTimersByTimeAsync(AUTOSAVE_MAX_MS * 2);
    expect(sent).toHaveLength(0);
    await expect(auto.flush()).resolves.toBe(false);
  });
});
