import { readFileSync } from "node:fs";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import tokens from "./tokens.json";
import { buildThemeCss, parseDeclarations, type DesignTokens } from "./theme";

const css = buildThemeCss(tokens as DesignTokens);
const declarations = parseDeclarations(css);

describe("buildThemeCss: DS tokens.json -> Tailwind theme", () => {
  it("resets Tailwind default palette, radius, shadow and font so only DS tokens exist", () => {
    expect(css).toContain("--color-*: initial;");
    expect(css).toContain("--radius-*: initial;");
    expect(css).toContain("--shadow-*: initial;");
    expect(css).toContain("--font-*: initial;");
  });

  it("emits every DS color token and resolves aliases to literal values", () => {
    expect(tokens.color.tokens).toHaveLength(52);
    for (const token of tokens.color.tokens) {
      expect(declarations.has(`--color-${token.name}`), token.name).toBe(true);
    }
    expect(declarations.get("--color-slate-50")).toBe("#f8fafc");
    expect(declarations.get("--color-background")).toBe("#f8fafc");
    expect(declarations.get("--color-primary")).toBe("#2563eb");
    expect(declarations.get("--color-primary-hover")).toBe("#1d4ed8");
    expect(declarations.get("--color-citation-pdf-highlight")).toBe("#dbeafe");
    expect(declarations.get("--color-scrim")).toBe("rgba(15, 23, 42, 0.4)");
  });

  it("adds shadcn/ui semantic color aliases pointing at DS tokens", () => {
    expect(declarations.get("--color-foreground")).toBe("#1e293b");
    expect(declarations.get("--color-card")).toBe("#ffffff");
    expect(declarations.get("--color-card-foreground")).toBe("#1e293b");
    expect(declarations.get("--color-popover")).toBe("#ffffff");
    expect(declarations.get("--color-primary-foreground")).toBe("#ffffff");
    expect(declarations.get("--color-secondary")).toBe("#ffffff");
    expect(declarations.get("--color-secondary-foreground")).toBe("#1e293b");
    expect(declarations.get("--color-muted")).toBe("#eaeff3");
    // surface-muted 위 글자는 text-muted(4.11:1)가 아니라 text-secondary여야 한다(DS 사용 규칙).
    expect(declarations.get("--color-muted-foreground")).toBe("#475569");
    expect(declarations.get("--color-accent")).toBe("#eaeff3");
    expect(declarations.get("--color-accent-foreground")).toBe("#1e293b");
    expect(declarations.get("--color-destructive")).toBe("#dc2626");
    expect(declarations.get("--color-input")).toBe("#64748b");
    expect(declarations.get("--color-ring")).toBe("#2563eb");
  });

  it("maps radius, spacing and shadow tokens", () => {
    expect(declarations.get("--radius-sm")).toBe("4px");
    expect(declarations.get("--radius-md")).toBe("6px");
    expect(declarations.get("--radius-lg")).toBe("8px");
    expect(declarations.get("--spacing-space-xs")).toBe("4px");
    expect(declarations.get("--spacing-space-2xl")).toBe("48px");
    expect(declarations.get("--shadow-raised")).toBe("0 1px 2px rgba(15, 23, 42, 0.06)");
    expect(declarations.get("--shadow-sheet")).toBe("-8px 0 24px rgba(15, 23, 42, 0.18)");
    expect(declarations.get("--shadow-drawer")).toBe("8px 0 24px rgba(15, 23, 42, 0.18)");
  });

  it("never emits a --spacing-* name that Tailwind also uses as a container size (max-w-lg, w-md ...)", () => {
    const containerNames = ["3xs", "2xs", "xs", "sm", "md", "lg", "xl", "2xl", "3xl", "4xl", "5xl", "6xl", "7xl"];
    for (const name of containerNames) {
      expect(declarations.has(`--spacing-${name}`), `--spacing-${name}`).toBe(false);
    }
  });

  it("keeps Tailwind-standard radius and shadow steps that shadcn/ui uses, mapped to the nearest DS value", () => {
    expect(declarations.get("--radius-xs")).toBe("4px");
    expect(declarations.get("--radius-xl")).toBe("8px");
    expect(declarations.get("--radius-2xl")).toBe("8px");
    expect(declarations.get("--shadow-2xs")).toBe("0 1px 2px rgba(15, 23, 42, 0.06)");
    expect(declarations.get("--shadow-xs")).toBe("0 1px 2px rgba(15, 23, 42, 0.06)");
    expect(declarations.get("--shadow-sm")).toBe("0 1px 2px rgba(15, 23, 42, 0.06)");
    expect(declarations.get("--shadow-md")).toBe("0 1px 2px rgba(15, 23, 42, 0.06)");
    expect(declarations.get("--shadow-lg")).toBe("-8px 0 24px rgba(15, 23, 42, 0.18)");
    expect(declarations.get("--shadow-xl")).toBe("-8px 0 24px rgba(15, 23, 42, 0.18)");
    expect(declarations.get("--shadow-2xl")).toBe("-8px 0 24px rgba(15, 23, 42, 0.18)");
  });

  it("adds black next to the DS white (bg-black/50 overlays)", () => {
    expect(declarations.get("--color-black")).toBe("#000000");
    expect(declarations.get("--color-white")).toBe("#ffffff");
  });

  it("does not claim the default palette is gone when it only keeps the DS-aligned parts", () => {
    expect(css).not.toContain("DS 토큰만 쓴다");
  });

  it("maps all size tokens including the five new explorer tokens", () => {
    expect(declarations.get("--spacing-tree-width")).toBe("280px");
    expect(declarations.get("--spacing-tree-collapsed-width")).toBe("56px");
    expect(declarations.get("--spacing-tree-row-height")).toBe("32px");
    expect(declarations.get("--spacing-tree-row-height-touch")).toBe("44px");
    expect(declarations.get("--spacing-sidebar-width")).toBe("256px");
    expect(declarations.get("--spacing-panel-width")).toBe("400px");
    expect(declarations.get("--spacing-touch-target")).toBe("44px");
    expect(declarations.get("--spacing-touch-target-dense")).toBe("32px");
  });

  it("maps font families including the new mono family", () => {
    expect(declarations.get("--font-sans")).toBe('"Noto Sans KR", sans-serif');
    expect(declarations.get("--font-head")).toBe('Lexend, "Noto Sans KR", sans-serif');
    expect(declarations.get("--font-mono")).toBe('D2Coding, "Noto Sans KR", monospace');
  });

  it("maps type styles to Tailwind text-* theme variables, including the code style", () => {
    expect(declarations.get("--text-display")).toBe("28px");
    expect(declarations.get("--text-display--line-height")).toBe("1.3");
    expect(declarations.get("--text-display--font-weight")).toBe("600");
    expect(declarations.get("--text-display--letter-spacing")).toBe("-0.01em");
    expect(declarations.get("--text-body")).toBe("15px");
    expect(declarations.get("--text-code")).toBe("13px");
    expect(declarations.get("--text-code--line-height")).toBe("1.7");
    expect(declarations.get("--text-code--font-weight")).toBe("400");
    expect(declarations.has("--text-body--letter-spacing")).toBe(false);
  });

  it("throws when a color alias points at a token that does not exist", () => {
    const broken = structuredClone(tokens) as DesignTokens;
    broken.color.tokens.push({ name: "broken", value: "{no-such-token}", usage: "" });

    expect(() => buildThemeCss(broken)).toThrow(/no-such-token/);
  });

  it("is the same text as the committed src/app/tokens.css (run `npm run theme` after changing tokens.json)", () => {
    const committed = readFileSync(join(process.cwd(), "src/app/tokens.css"), "utf8");

    expect(committed).toBe(css);
  });
});
