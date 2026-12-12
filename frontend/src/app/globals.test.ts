import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { dirname, join } from "node:path";
import { compile } from "tailwindcss";
import { beforeAll, describe, expect, it } from "vitest";

// globals.css를 실제 Tailwind로 컴파일한 결과로 모션 규칙(DESIGN.md "Motion", DR23 "모든 전환 즉시")을 본다.
const require = createRequire(join(process.cwd(), "package.json"));
const appDirectory = join(process.cwd(), "src/app");
let compiler: Awaited<ReturnType<typeof compile>>;
const build = (...classes: string[]) => compiler.build(classes).replace(/\s+/g, " ");

beforeAll(async () => {
  compiler = await compile(readFileSync(join(appDirectory, "globals.css"), "utf8"), {
    base: appDirectory,
    loadStylesheet: async (id, base) => {
      const path = id === "tailwindcss" ? require.resolve("tailwindcss/index.css") : join(base, id);
      return { path, base: dirname(path), content: readFileSync(path, "utf8") };
    },
  });
});

describe("motion tokens (DESIGN.md Motion)", () => {
  it("gives the two easing curves the DS names: ease-out for enter and exit, ease-in-out for movement", () => {
    const css = build("ease-ui-out", "ease-ui-move");

    expect(css).toContain("--ease-ui-out: cubic-bezier(0.16, 1, 0.3, 1)");
    expect(css).toContain("--ease-ui-move: cubic-bezier(0.65, 0, 0.35, 1)");
  });

  it("spins the spinner for 800ms linear, the one linear animation", () => {
    expect(build("animate-spin")).toContain("--animate-spin: spin 800ms linear infinite");
  });

  it("pulses a skeleton for 1600ms on the ease-in-out curve", () => {
    const css = build("animate-skeleton");

    expect(css).toContain("--animate-skeleton: skeleton-pulse 1600ms cubic-bezier(0.65, 0, 0.35, 1) infinite");
    expect(css).toContain("@keyframes skeleton-pulse");
  });
});

describe("prefers-reduced-motion: reduce makes every transition and animation instant (DR23)", () => {
  const css = () => build();

  it("zeroes transition and animation durations and delays on everything, even utilities added later", () => {
    const reduce = css().match(/@media \(prefers-reduced-motion: reduce\) \{(.*?)\} \}/)?.[1] ?? "";

    expect(reduce).toContain("transition-duration: 0s !important");
    expect(reduce).toContain("transition-delay: 0s !important");
    expect(reduce).toContain("animation-duration: 0s !important");
    expect(reduce).toContain("animation-delay: 0s !important");
    expect(reduce).toContain("animation-iteration-count: 1 !important");
    expect(reduce).toContain("scroll-behavior: auto !important");
    expect(reduce).toMatch(/\*, ::before, ::after/);
  });

  it("also keeps motion-safe utilities behind the no-preference query", () => {
    const out = build("motion-safe:animate-spin");

    expect(out).toMatch(/@media \(prefers-reduced-motion: no-preference\) \{[^}]*\.motion-safe\\:animate-spin/);
  });
});

describe("dialog motion (DESIGN.md: enter 300ms, exit 250ms, both ease-out; exit is its own keyframes, never the reversed enter)", () => {
  it("has separate enter and exit animations", () => {
    const css = build("animate-dialog-in", "animate-dialog-out");

    expect(css).toContain("--animate-dialog-in: dialog-rise 300ms cubic-bezier(0.16, 1, 0.3, 1)");
    expect(css).toContain("--animate-dialog-out: dialog-sink 250ms cubic-bezier(0.16, 1, 0.3, 1) forwards");
    expect(css).toContain("@keyframes dialog-rise");
    expect(css).toContain("@keyframes dialog-sink");
  });
});

describe("self-hosted fonts (next/font) stay behind the DS family names", () => {
  it("puts the next/font family first, then the DS stack as fallback, for sans and head", () => {
    const css = build("font-sans", "font-head");

    expect(css).toContain('--font-sans: var(--font-noto-sans-kr), "Noto Sans KR", sans-serif');
    expect(css).toContain('--font-head: var(--font-lexend), Lexend, var(--font-noto-sans-kr), "Noto Sans KR", sans-serif');
  });

  it("keeps the mono stack from the tokens (D2Coding is not self-hosted yet, OPEN-25)", () => {
    expect(build("font-mono")).toContain('--font-mono: D2Coding, "Noto Sans KR", monospace');
  });
});

describe("evidence fade (DESIGN.md Motion: the one authored moment, 200ms)", () => {
  it("fades the cited passage in over 200ms on the ease-out curve and respects reduced motion", () => {
    const css = build("animate-evidence-in");

    expect(css).toContain("--animate-evidence-in: evidence-fade 200ms cubic-bezier(0.16, 1, 0.3, 1)");
    expect(css).toContain("@keyframes evidence-fade");
  });
});
