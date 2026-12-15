import { describe, expect, it } from "vitest";
import { getPathMatch } from "next/dist/shared/lib/router/utils/path-match";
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

describe("next.config security headers", () => {
  type HeaderRule = { source: string; headers: { key: string; value: string }[] };

  async function rules() {
    return (await nextConfig.headers?.()) as HeaderRule[];
  }

  // Next matches a source with path-to-regexp; getPathMatch is the helper Next uses for its own routes.
  function applies(rule: HeaderRule, pathname: string) {
    return getPathMatch(rule.source)(pathname) !== false;
  }

  it("sets nosniff, same-origin referrer and DENY framing on the page responses", async () => {
    const all = (await rules()).flatMap((rule) => rule.headers);
    const byKey = new Map(all.map((header) => [header.key, header.value]));

    expect(byKey.get("X-Content-Type-Options")).toBe("nosniff");
    expect(byKey.get("Referrer-Policy")).toBe("same-origin");
    expect(byKey.get("X-Frame-Options")).toBe("DENY");
    expect(all.map((header) => header.key).sort()).toEqual([
      "Referrer-Policy",
      "X-Content-Type-Options",
      "X-Frame-Options",
    ]);
  });

  it("covers pages and static assets but leaves /api/v1/ alone, where Django already sets the same headers", async () => {
    const rule = (await rules())[0];

    for (const page of ["/", "/login", "/documents/abc", "/_next/static/x.js"]) {
      expect(applies(rule, page), page).toBe(true);
    }
    for (const api of ["/api/v1/health/ready/", "/api/v1/queries/", "/api/v1/auth/login"]) {
      expect(applies(rule, api), api).toBe(false);
    }
  });
});
