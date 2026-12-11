import { describe, expect, it } from "vitest";
import { cn } from "./utils";

describe("cn", () => {
  it("joins class names and drops falsy values", () => {
    expect(cn("a", false && "b", undefined, "c")).toBe("a c");
  });

  it("lets the later Tailwind utility win a conflict", () => {
    expect(cn("p-2 text-sm", "p-4")).toBe("text-sm p-4");
  });
});

describe("cn knows the DS token names (tokens.json) so overrides really override", () => {
  it("a DS spacing step is overridden by a Tailwind padding, and the other way round", () => {
    expect(cn("px-space-base", "px-2.5")).toBe("px-2.5");
    expect(cn("px-2.5", "px-space-base")).toBe("px-space-base");
    expect(cn("gap-space-sm", "gap-1")).toBe("gap-1");
  });

  it("DS size tokens conflict with the same property (height 44px vs h-auto, width rail vs w-full)", () => {
    expect(cn("h-touch-target", "h-auto")).toBe("h-auto");
    expect(cn("w-sidebar-width", "w-full")).toBe("w-full");
    expect(cn("min-h-touch-target", "min-h-16")).toBe("min-h-16");
  });

  it("DS text styles are font sizes, so they do not clobber (or get clobbered by) text colors", () => {
    expect(cn("text-body", "text-text-secondary")).toBe("text-body text-text-secondary");
    expect(cn("text-caption text-text-muted")).toBe("text-caption text-text-muted");
    expect(cn("font-head text-title text-text")).toBe("font-head text-title text-text");
  });

  it("two DS text styles still conflict with each other", () => {
    expect(cn("text-body", "text-caption")).toBe("text-caption");
  });

  it("DS shadows conflict with each other", () => {
    expect(cn("shadow-drawer", "shadow-sheet")).toBe("shadow-sheet");
  });
});
