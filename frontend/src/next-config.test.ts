import { describe, expect, it } from "vitest";
import nextConfig from "../next.config.mjs";

describe("next.config rewrites", () => {
  it("forwards /api/v1/ paths to the backend and keeps the trailing slash Django needs", async () => {
    const rules = (await nextConfig.rewrites?.()) as { source: string; destination: string }[];

    const slash = rules.find((rule) => rule.source === "/api/v1/:path*/");
    expect(slash?.destination).toMatch(/^https?:\/\/[^/]+(:\d+)?\/api\/v1\/:path\*\/$/);
    expect(rules.some((rule) => rule.source === "/api/v1/:path*")).toBe(true);
  });

  it("does not let Next strip the trailing slash with a redirect", () => {
    expect(nextConfig.skipTrailingSlashRedirect).toBe(true);
  });

  it("does not gzip responses itself: gzip buffers the query SSE stream until it ends, so the stage notices would arrive together with the result (compression belongs to the edge, which skips only /queries/)", () => {
    expect(nextConfig.compress).toBe(false);
  });

  it("lets a whole upload through the rewrite proxy: the 10MB default would cut a 25 MiB PDF (the largest format limit) in half", () => {
    const limit = nextConfig.experimental?.proxyClientMaxBodySize;
    const bytes = typeof limit === "number" ? limit : Number.parseInt(String(limit), 10) * 1024 * 1024;
    expect(bytes).toBeGreaterThan(25 * 1024 * 1024);
  });
});
