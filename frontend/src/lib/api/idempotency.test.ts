import { describe, expect, it } from "vitest";
import { ApiError, NetworkError } from "./client";
import { WriteIntent, newIdempotencyKey } from "./idempotency";

const rejected = (status: number, code = "X") => new ApiError(status, { code });

describe("newIdempotencyKey", () => {
  it("returns a UUIDv4 each time", () => {
    const a = newIdempotencyKey();
    expect(a).toMatch(/^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/);
    expect(newIdempotencyKey()).not.toBe(a);
  });
});

describe("WriteIntent", () => {
  async function attempt(intent: WriteIntent, signature: string, outcome: "ok" | Error) {
    let used = "";
    try {
      await intent.run(signature, async (key) => {
        used = key;
        if (outcome !== "ok") throw outcome;
        return "done";
      });
    } catch {
      // 호출한 쪽이 화면에 알린다. 여기서는 쓴 키만 본다.
    }
    return used;
  }

  it("uses one key for the same intent and reuses it after the connection failed", async () => {
    const intent = new WriteIntent();
    const first = await attempt(intent, "create:a", new NetworkError());
    const retry = await attempt(intent, "create:a", "ok");
    expect(retry).toBe(first);
  });

  it("reuses the key after a 5xx or 429, because the server may have done the work", async () => {
    for (const status of [500, 503, 429]) {
      const intent = new WriteIntent();
      const first = await attempt(intent, "x", rejected(status));
      expect(await attempt(intent, "x", "ok")).toBe(first);
    }
  });

  it("uses a new key for a new attempt after a 409 (the server replays a stored 409 for the old key, API 8.4a)", async () => {
    const intent = new WriteIntent();
    const first = await attempt(intent, "create:a", rejected(409, "FOLDER_NAME_CONFLICT"));
    expect(await attempt(intent, "create:a", "ok")).not.toBe(first);
  });

  it("uses a new key after a 4xx the server does not store, and after success", async () => {
    const intent = new WriteIntent();
    const first = await attempt(intent, "x", rejected(400));
    const second = await attempt(intent, "x", "ok");
    const third = await attempt(intent, "x", "ok");
    expect(new Set([first, second, third]).size).toBe(3);
  });

  it("uses a new key when the request body changes, even after a lost response", async () => {
    const intent = new WriteIntent();
    const first = await attempt(intent, "create:a", new NetworkError());
    expect(await attempt(intent, "create:b", "ok")).not.toBe(first);
  });
});
