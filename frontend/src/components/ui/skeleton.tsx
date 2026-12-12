import { cn } from "@/lib/utils";

/** 로딩 골격 막대. 읽을 내용이 없으므로 스크린리더는 건너뛴다(상주 알림 영역이 "불러오는 중"을 말한다). 동작 줄이기면 멈춘 면이다. */
export function Skeleton({ className }: { className?: string }) {
  return <div aria-hidden="true" className={cn("h-3.5 rounded-sm bg-surface-muted motion-safe:animate-skeleton", className)} />;
}
