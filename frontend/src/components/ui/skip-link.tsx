/** 첫 Tab이 닿는 "본문으로 건너뛰기". 늘 숨어 있다가 초점을 받으면 왼쪽 위에 focus 링과 함께 보인다(층 70). */
export function SkipLink({ targetId = "main" }: { targetId?: string }) {
  return (
    <a
      href={`#${targetId}`}
      className="sr-only focus:not-sr-only focus:fixed focus:top-space-sm focus:left-space-sm focus:z-70 focus:inline-flex focus:min-h-touch-target focus:items-center focus:rounded-md focus:border focus:border-border-control focus:bg-surface focus:px-space-base focus:font-medium focus:text-text focus:no-underline focus:shadow-raised"
    >
      본문으로 건너뛰기
    </a>
  );
}
