import { clsx, type ClassValue } from "clsx";
import { extendTailwindMerge } from "tailwind-merge";
import tokens from "@/design/tokens.json";

// tailwind-merge는 Tailwind 기본 단계만 안다. DS 토큰 이름(px-space-base, h-touch-target, text-caption, shadow-drawer)을 모르면
// 같은 속성의 덮어쓰기가 안 되고, text-caption 같은 글자 스타일을 글자색으로 보고 지워 버린다. 이름은 tokens.json에서 읽는다.
const twMerge = extendTailwindMerge({
  extend: {
    theme: {
      spacing: [...tokens.spacing.tokens, ...tokens.size.tokens].map((token) => token.name),
      text: tokens.type.groups.flatMap((group) => group.styles.map((style) => style.name)),
      shadow: tokens.shadow.tokens.map((token) => token.name.replace(/^shadow-/, "")),
    },
  },
});

export function cn(...inputs: ClassValue[]) {
  return twMerge(clsx(inputs));
}
