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
});
