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

// shadcn/ui가 쓰는 Tailwind 표준 단계 중 DS에 없는 것은 가장 가까운 DS 값으로 잇는다. 기본값을 끄면 rounded-xl, shadow-lg 같은 클래스가 조용히 사라진다.
// 그림자: xs~md는 가벼운 입력창·팝업 그림자(raised), lg 이상은 대화상자·시트 그림자(sheet)다(DS shadow 사용처).
const RADIUS_ALIASES: Record<string, string> = { xs: "radius-sm", xl: "radius-lg", "2xl": "radius-lg", "3xl": "radius-lg" };
const SHADOW_ALIASES: Record<string, string> = {
  "2xs": "shadow-raised",
  xs: "shadow-raised",
  sm: "shadow-raised",
  md: "shadow-raised",
  lg: "shadow-sheet",
  xl: "shadow-sheet",
  "2xl": "shadow-sheet",
};
// DS에 없는 순수 검정. 대화상자 배경막(bg-black/50) 같은 shadcn 클래스가 쓴다.
const BLACK = "#000000";

const ALIAS =/^\{([^}]+)\}$/;

export function resolveColors(tokens: NamedValue[]): Map<string, string> {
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

function mustGet(map: Map<string, string>, name: string): string {
  const value = map.get(name);
  if (value === undefined) throw new Error(`Unknown DS token "${name}" in alias table`);
  return value;
}

export function buildThemeCss(tokens: DesignTokens): string {
  const colors = resolveColors(tokens.color.tokens);
  const lines: string[] = [];
  const decl = (name: string, value: string | number) => lines.push(`  ${name}: ${value};`);

  lines.push("  /* 기본 팔레트, 모서리, 그림자, 서체 기본값은 끄고 DS 값으로 채운다. DS에 없는 표준 단계(rounded-xl, shadow-lg 등)는 가장 가까운 DS 값으로 잇는다. */");
  lines.push("  /* 글자 크기와 container 크기(max-w-lg 등) 기본값은 shadcn/ui가 쓰므로 그대로 둔다. */");
  decl("--color-*", "initial");
  decl("--radius-*", "initial");
  decl("--shadow-*", "initial");
  decl("--font-*", "initial");

  lines.push("", "  /* 색 */");
  for (const [name, value] of colors) decl(`--color-${name}`, value);

  decl("--color-black", BLACK);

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

  // --spacing-lg 같은 이름은 Tailwind가 max-w-lg, w-md 등을 찾을 때 container 크기보다 먼저 잡힌다. DS 토큰 이름 그대로 space- 접두를 둔다.
  lines.push("", "  /* 간격: p-space-md, gap-space-lg 등 */");
  for (const token of tokens.spacing.tokens) decl(`--spacing-${token.name}`, token.value);

  lines.push("", "  /* 크기: w-tree-width, h-tree-row-height, min-h-touch-target 등 */");
  for (const token of tokens.size.tokens) decl(`--spacing-${token.name}`, token.value);

  lines.push("", "  /* 모서리 */");
  for (const token of tokens.radius.tokens) decl(`--${token.name}`, token.value);
  const radii = new Map(tokens.radius.tokens.map((token) => [token.name, token.value]));
  for (const [step, target] of Object.entries(RADIUS_ALIASES)) decl(`--radius-${step}`, mustGet(radii, target));

  lines.push("", "  /* 그림자 */");
  for (const token of tokens.shadow.tokens) decl(`--${token.name}`, token.value);
  const shadows = new Map(tokens.shadow.tokens.map((token) => [token.name, token.value]));
  for (const [step, target] of Object.entries(SHADOW_ALIASES)) decl(`--shadow-${step}`, mustGet(shadows, target));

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
