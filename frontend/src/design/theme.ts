// DS tokens.json -> Tailwind v4 @theme 변환. 순수 함수만 둔다(Node 24의 타입 제거로 scripts/generate-theme.ts에서도 실행된다).
// 정본은 src/design/tokens.json(Design/ds/project/tokens.json 사본)이고, 결과는 src/app/tokens.css에 커밋한다.

export type NamedValue = { name: string; value: string; usage?: string };
export type TypeStyle = {
  name: string;
  fontSize: string;
  lineHeight: number;
  fontWeight: number;
  letterSpacing?: string;
};
export type DesignTokens = {
  color: { tokens: NamedValue[] };
  type: { families: Record<string, string>; groups: { styles: TypeStyle[] }[] };
  spacing: { tokens: NamedValue[] };
  radius: { tokens: NamedValue[] };
  shadow: { tokens: NamedValue[] };
  size: { tokens: NamedValue[] };
};

// shadcn/ui 컴포넌트가 쓰는 의미 색 이름 -> DS 토큰. surface-muted 위 글자는 text-secondary다(DS 사용 규칙).
export const SHADCN_COLOR_ALIASES: Record<string, string> = {
  foreground: "text",
  card: "surface",
  "card-foreground": "text",
  popover: "surface",
  "popover-foreground": "text",
  "primary-foreground": "on-primary",
  secondary: "surface",
  "secondary-foreground": "text",
  muted: "surface-muted",
  "muted-foreground": "text-secondary",
  accent: "surface-muted",
  "accent-foreground": "text",
  destructive: "danger",
  input: "border-control",
  ring: "focus",
};

const ALIAS = /^\{([^}]+)\}$/;

function resolveColors(tokens: NamedValue[]): Map<string, string> {
  const byName = new Map(tokens.map((token) => [token.name, token.value]));
  const resolved = new Map<string, string>();
  const resolve = (name: string, trail: string[]): string => {
    const cached = resolved.get(name);
    if (cached !== undefined) return cached;
    const raw = byName.get(name);
    if (raw === undefined) throw new Error(`Unknown color token "${name}" (referenced from ${trail.join(" -> ") || "root"})`);
    if (trail.includes(name)) throw new Error(`Color alias cycle: ${[...trail, name].join(" -> ")}`);
    const match = ALIAS.exec(raw);
    const value = match ? resolve(match[1], [...trail, name]) : raw;
    resolved.set(name, value);
    return value;
  };
  for (const token of tokens) resolve(token.name, []);
  return resolved;
}

function stripPrefix(name: string, prefix: string): string {
  return name.startsWith(prefix) ? name.slice(prefix.length) : name;
}

export function buildThemeCss(tokens: DesignTokens): string {
  const colors = resolveColors(tokens.color.tokens);
  const lines: string[] = [];
  const decl = (name: string, value: string | number) => lines.push(`  ${name}: ${value};`);

  lines.push("  /* 기본 팔레트, 모서리, 그림자, 서체는 끄고 DS 토큰만 쓴다. 글자 크기와 간격 기본값은 shadcn/ui가 쓰므로 둔다. */");
  decl("--color-*", "initial");
  decl("--radius-*", "initial");
  decl("--shadow-*", "initial");
  decl("--font-*", "initial");

  lines.push("", "  /* 색 */");
  for (const [name, value] of colors) decl(`--color-${name}`, value);

  lines.push("", "  /* shadcn/ui 의미 색 별칭 */");
  for (const [alias, target] of Object.entries(SHADCN_COLOR_ALIASES)) {
    const value = colors.get(target);
    if (value === undefined) throw new Error(`shadcn alias "${alias}" points at unknown DS token "${target}"`);
    decl(`--color-${alias}`, value);
  }

  lines.push("", "  /* 서체 */");
  for (const [family, stack] of Object.entries(tokens.type.families)) decl(`--font-${family}`, stack);

  lines.push("", "  /* 글자 스타일: text-display, text-body, text-code 등 */");
  for (const group of tokens.type.groups) {
    for (const style of group.styles) {
      decl(`--text-${style.name}`, style.fontSize);
      decl(`--text-${style.name}--line-height`, style.lineHeight);
      decl(`--text-${style.name}--font-weight`, style.fontWeight);
      if (style.letterSpacing) decl(`--text-${style.name}--letter-spacing`, style.letterSpacing);
    }
  }

  lines.push("", "  /* 간격: p-md, gap-lg 등 */");
  for (const token of tokens.spacing.tokens) decl(`--spacing-${stripPrefix(token.name, "space-")}`, token.value);

  lines.push("", "  /* 크기: w-tree-width, h-tree-row-height, min-h-touch-target 등 */");
  for (const token of tokens.size.tokens) decl(`--spacing-${token.name}`, token.value);

  lines.push("", "  /* 모서리 */");
  for (const token of tokens.radius.tokens) decl(`--${token.name}`, token.value);

  lines.push("", "  /* 그림자 */");
  for (const token of tokens.shadow.tokens) decl(`--${token.name}`, token.value);

  return [
    "/* 자동 생성 파일이다. 고치지 않는다. `npm run theme`이 src/design/tokens.json에서 만든다. */",
    "@theme {",
    ...lines,
    "}",
    "",
  ].join("\n");
}

// 시험용. `--name: value;` 한 줄 선언을 Map으로 읽는다.
export function parseDeclarations(css: string): Map<string, string> {
  const result = new Map<string, string>();
  for (const match of css.matchAll(/^\s*(--[\w*-]+):\s*(.+);\s*$/gm)) result.set(match[1], match[2]);
  return result;
}
