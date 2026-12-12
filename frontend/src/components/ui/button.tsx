import { cva, type VariantProps } from "class-variance-authority";
import type { ButtonHTMLAttributes, MouseEvent, Ref } from "react";
import { cn } from "@/lib/utils";
import { Icon } from "./icon";

// DS Button 카드: 높이 44px, 반경 6px, 글자 15/500. 화면마다 primary는 하나. :active 색은 hover와 같다(DR29).
const variants = cva(
  [
    "inline-flex h-touch-target cursor-pointer items-center justify-center gap-space-sm whitespace-nowrap rounded-md border border-transparent px-space-base",
    "text-body leading-none font-medium no-underline",
    "motion-safe:transition-colors motion-safe:duration-120 motion-safe:ease-ui-out",
    "disabled:cursor-not-allowed disabled:opacity-45 aria-busy:cursor-progress",
  ],
  {
    variants: {
      variant: {
        primary: "bg-primary text-on-primary hover:bg-primary-hover active:bg-primary-hover",
        secondary: "border-border-control bg-surface text-text hover:bg-background active:bg-background",
        ghost: "bg-transparent text-text-secondary hover:bg-surface-muted hover:text-text active:bg-surface-muted active:text-text",
        danger: "border-danger bg-surface text-danger-text hover:bg-danger-bg active:bg-danger-bg",
      },
      size: {
        default: "",
        // 아이콘만 있는 버튼. 호출하는 쪽이 aria-label을 단다.
        icon: "w-touch-target px-0",
      },
    },
    defaultVariants: { variant: "primary", size: "default" },
  },
);

// 변형이 기본 border-transparent를 덮어써야 하므로 cn(twMerge)을 한 번 거친다. 링크(a)에 직접 쓸 때도 같은 결과다.
export const buttonVariants = (props?: VariantProps<typeof variants>) => cn(variants(props));

export type ButtonProps = ButtonHTMLAttributes<HTMLButtonElement> &
  VariantProps<typeof variants> & {
    /** 처리 중: 스피너와 aria-busy. 포커스를 잃지 않도록 disabled 대신 클릭만 막는다(같은 동작의 중복 제출 방지). */
    busy?: boolean;
    /** React 19: ref는 일반 속성이다. 포커스를 코드로 옮겨야 하는 버튼이 쓴다. */
    ref?: Ref<HTMLButtonElement>;
  };

export function Button({ className, variant, size, busy = false, type = "button", onClick, children, ...props }: ButtonProps) {
  function handleClick(event: MouseEvent<HTMLButtonElement>) {
    if (busy) {
      event.preventDefault();
      return;
    }
    onClick?.(event);
  }

  return (
    <button
      type={type}
      className={cn(buttonVariants({ variant, size }), className)}
      aria-busy={busy || undefined}
      onClick={handleClick}
      {...props}
    >
      {busy ? <Icon name="loader-circle" spin /> : null}
      {children}
    </button>
  );
}
