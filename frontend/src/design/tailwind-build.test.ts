import { readFileSync } from "node:fs";
import { createRequire } from "node:module";
import { dirname, join } from "node:path";
import { compile } from "tailwindcss";
import { beforeAll, describe, expect, it } from "vitest";

// globals.css(tokens.css 포함)를 실제 Tailwind로 컴파일해 클래스가 CSS를 만드는지 본다.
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

describe("built CSS keeps Tailwind container sizes (DS spacing tokens must not shadow them)", () => {
  it.each([
    ["max-w-sm", "24rem"],
    ["max-w-md", "28rem"],
    ["max-w-lg", "32rem"],
    ["max-w-xl", "36rem"],
    ["max-w-2xl", "42rem"],
  ])("%s resolves to the container size %s, not a DS spacing value", (className, size) => {
    const css = build(className);

    expect(css).toContain(`max-width: var(--container-${className.slice("max-w-".length)})`);
    expect(css).toContain(`--container-${className.slice("max-w-".length)}: ${size}`);
  });

  it("also holds under a responsive variant (shadcn Dialog uses sm:max-w-lg)", () => {
    expect(build("sm:max-w-lg")).toContain("max-width: var(--container-lg)");
  });

  it("still exposes DS spacing through the space-* names", () => {
    const css = build("p-space-md", "gap-space-lg");

    expect(css).toContain("var(--spacing-space-md)");
    expect(css).toContain("var(--spacing-space-lg)");
  });
});

describe("built CSS keeps the classes shadcn/ui components use", () => {
  it.each([
    "rounded-xs",
    "rounded-sm",
    "rounded-md",
    "rounded-lg",
    "rounded-xl",
    "shadow-xs",
    "shadow-sm",
    "shadow-md",
    "shadow-lg",
    "bg-black/50",
    "bg-white",
    "bg-primary",
    "text-primary-foreground",
    "border-input",
    "ring-ring/50",
  ])("%s generates CSS", (className) => {
    const selector = className.replace(/[/:]/g, (char) => "\\" + char);

    expect(build(className), className).toContain(`.${selector}`);
  });

  it("maps the missing radius and shadow steps onto DS values", () => {
    const css = build("rounded-xl", "shadow-lg");

    expect(css).toMatch(/--radius-xl: 8px/);
    // Tailwind는 그림자 값을 유틸리티 안에 직접 넣는다.
    expect(css).toMatch(/\.shadow-lg \{ --tw-shadow: -8px 0 24px/);
  });
});
