import type { ReactNode } from "react";
import type { SeedQuestion } from "@/lib/api/queries";
import { Button } from "@/components/ui/button";
import { Icon } from "@/components/ui/icon";
import { cn } from "@/lib/utils";
import { bandGroup, type QueryFailure } from "./ask-model";
import { askCopy } from "./copy";

// 답변 자리에 놓는 결과 상태 띠(DS ResultBand, 화면정의서 DR5, DR10, DR26). 답변처럼 보이는 문장형 표현을 쓰지 않는다.
// 띠 자체에는 live 역할을 달지 않는다. 처음 렌더 때 없던 영역에 내용이 들어오면 스크린리더가 놓치므로 알림은 화면 main의 상주 영역이 맡는다(a11y 검토 Critical).

const TONE = {
  evidence: "bg-evidence-only-bg text-evidence-only-text",
  withheld: "bg-withheld-bg text-withheld-text",
  danger: "bg-danger-bg text-danger-text",
} as const;

function Band({ tone, title, line, action }: { tone: keyof typeof TONE; title: string; line?: string; action?: ReactNode }) {
  return (
    <div className={cn("flex flex-wrap items-start gap-space-md rounded-md px-3.5 py-3", TONE[tone])}>
      {tone === "withheld" ? <Icon name="info" size="lg" className="mt-0.5" /> : <Icon name="triangle-alert" size="lg" className="mt-0.5" />}
      <div className="flex min-w-[12rem] flex-1 flex-col gap-0.5">
        <strong className="font-medium">{title}</strong>
        {line ? <span>{line}</span> : null}
      </div>
      {action}
    </div>
  );
}

function RetryButton({ onClick, label = askCopy.retry }: { onClick: () => void; label?: string }) {
  return (
    <Button variant="secondary" onClick={onClick}>
      <Icon name="rotate-cw" />
      {label}
    </Button>
  );
}

/** evidence_only: 첫 줄은 세 묶음 공통이고 둘째 줄과 행동은 묶음마다 다르다. [다시 시도]는 일시 장애 묶음에만. */
export function EvidenceBand({ reason, onRetry }: { reason: string; onRetry?: () => void }) {
  const group = bandGroup(reason);
  return <Band tone="evidence" title={askCopy.evidenceTitle} line={askCopy.evidenceLine[group]} action={group === "transient" && onRetry ? <RetryButton onClick={onRetry} /> : undefined} />;
}

/** withheld: 고정 문구 + "질문 바꾸기 · 예시 질문". 범위를 지정한 질문이면 [범위 넓혀 다시 묻기]를 더하고, 예시 질문은 띠 아래에 둔다. */
export function WithheldBand({ seeds, onSeed, onWiden }: { seeds: readonly SeedQuestion[]; onSeed: (seed: SeedQuestion) => void; onWiden?: () => void }) {
  return (
    <div className="flex flex-col gap-space-md">
      <Band
        tone="withheld"
        title={askCopy.withheldTitle}
        line={askCopy.withheldLine}
        action={
          onWiden ? (
            <Button variant="secondary" onClick={onWiden}>
              {askCopy.widenScope}
            </Button>
          ) : undefined
        }
      />
      {seeds.length > 0 ? (
        <div role="group" aria-label={askCopy.seedLabel} className="flex flex-wrap items-start gap-space-sm">
          {seeds.map((seed) => (
            <Button key={seed.id} variant="secondary" onClick={() => onSeed(seed)} className="h-auto min-h-touch-target whitespace-normal py-2 text-left">
              {seed.text}
            </Button>
          ))}
        </div>
      ) : null}
    </div>
  );
}

/**
 * 요청 실패(DR10 오류 표). 검색 실패만 [다시 시도]를 준다. 연결 끊김은 서버가 답을 끝까지 만들어 두므로 다시 보내면 질문이 겹친다(D9):
 * 대화가 있으면 [대화 다시 불러오기], 대화가 아직 만들어지지 않았으면(첫 질문이 서버에 닿았는지 알 수 없다) 다시 시도로 바꾼다.
 */
export function FailureBand({ failure, onRetry, onReload }: { failure: QueryFailure; onRetry?: () => void; onReload?: () => void }) {
  const text = askCopy.failure[failure];
  let action: ReactNode;
  let body = text.body;
  if (failure === "search" && onRetry) action = <RetryButton onClick={onRetry} />;
  else if (failure === "network") {
    if (onReload) action = <RetryButton onClick={onReload} label={askCopy.reload} />;
    else if (onRetry) {
      action = <RetryButton onClick={onRetry} />;
      body = askCopy.networkNoConversation;
    }
  }
  return <Band tone="danger" title={text.title} line={body} action={action} />;
}

/** 작성 중(다시 연 대화의 진행 중 턴), 처리 실패 턴, 가린 답변. 행동이 없다. */
export function NoteBand({ kind }: { kind: "working" | "failed" | "hidden" }) {
  if (kind === "working") {
    return (
      <p className="m-0 flex items-center gap-space-sm text-body text-text-secondary">
        <Icon name="loader-circle" spin />
        {askCopy.working}
      </p>
    );
  }
  return <Band tone="withheld" title={kind === "failed" ? askCopy.failedTurn : askCopy.hiddenAnswer} />;
}
