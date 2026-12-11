// WCAG 2.x 상대 휘도 대비. DS 대비표(ColorContrast 카드)와 DESIGN.md 접근성 수치를 토큰에서 다시 계산하는 데 쓴다.
import { resolveColors, type DesignTokens } from "./theme";

/** 별칭을 풀어 토큰 이름 -> 값(소문자 hex, 또는 scrim 같은 rgba)을 만든다. */
export function resolveColorTokens(tokens: DesignTokens): Map<string, string> {
  return resolveColors(tokens.color.tokens);
}

const HEX = /^#([0-9a-f]{6})$/i;

function channel(value: number): number {
  const scaled = value / 255;
  return scaled <= 0.03928 ? scaled / 12.92 : ((scaled + 0.055) / 1.055) ** 2.4;
}

export function relativeLuminance(hex: string): number {
  const match = HEX.exec(hex);
  if (!match) throw new Error(`Expected a 6-digit hex color, got "${hex}"`);
  const [red, green, blue] = [0, 2, 4].map((offset) => channel(parseInt(match[1].slice(offset, offset + 2), 16)));
  return 0.2126 * red + 0.7152 * green + 0.0722 * blue;
}

export function contrastRatio(foreground: string, background: string): number {
  const [lighter, darker] = [relativeLuminance(foreground), relativeLuminance(background)].sort((a, b) => b - a);
  return (lighter + 0.05) / (darker + 0.05);
}
