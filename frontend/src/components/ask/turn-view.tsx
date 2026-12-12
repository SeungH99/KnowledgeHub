"use client";

import { useId } from "react";
import type { SeedQuestion } from "@/lib/api/queries";
import { type AskTurn, type ScopeView } from "./ask-model";
import { AnswerView, EvidenceExcerpts, type OpenCitation } from "./answer-view";
import { askCopy } from "./copy";
import { EvidenceBand, FailureBand, NoteBand, WithheldBand } from "./result-bands";
import { StageIndicator } from "./stage-indicator";

export type TurnHandlers = {
  seeds: readonly SeedQuestion[];
  onSeed: (seed: SeedQuestion) => void;
  onOpenCitation: OpenCitation;
  /** [다시 시도]: 검색 실패는 같은 자리에서, 일시 장애 띠는 새 답변 자리에서 같은 질문을 다시 보낸다. */
  onRetry: (turn: AskTurn) => void;
  /** [대화 다시 불러오기](연결이 끊겼을 때). */
  onReload: (turn: AskTurn) => void;
  /** [범위 넓혀 다시 묻기]: 범위를 지우고 같은 질문을 다시 보낸다(세부 확정 1). */
  onWiden: (turn: AskTurn) => void;
  /** 대화가 이미 만들어져 있어 다시 불러올 수 있는가. */
  canReload: boolean;
};

function ScopeLine({ scope }: { scope: ScopeView }) {
  if (scope.kind === "none") return null;
  // 지운·숨은 폴더는 이름도 ID도 없다. 있는 것처럼 보이지 않게 고정 문구만 쓴다(DR42, 확장 D56).
  const text = scope.kind === "folder" ? askCopy.scopeFoundIn(scope.name) : askCopy.scopeUnknown;
  return <p className="m-0 self-end text-[12px] leading-snug text-text-muted">{text}</p>;
}

/** 턴 하나: 오른쪽 작은 말풍선(질문) 아래 범위 표시, 그 아래 말풍선 없는 답 자리(DR19, DR42). */
export function TurnView({ turn, ...handlers }: { turn: AskTurn } & TurnHandlers) {
  const questionId = useId();
  const { body } = turn;
  const hadScope = turn.scope.kind !== "none";

  let content;
  if (body.kind === "generating") content = <StageIndicator stage={body.stage} />;
  else if (body.kind === "working") content = <NoteBand kind="working" />;
  else if (body.kind === "failed") content = <NoteBand kind="failed" />;
  else if (body.kind === "hidden") content = <NoteBand kind="hidden" />;
  else if (body.kind === "error") {
    content = (
      <FailureBand
        failure={body.failure}
        onRetry={() => handlers.onRetry(turn)}
        onReload={handlers.canReload ? () => handlers.onReload(turn) : undefined}
      />
    );
  } else {
    const { result } = body;
    if (result.status === "answered") content = <AnswerView result={result} live={body.live} turnId={turn.turnId} onOpenCitation={handlers.onOpenCitation} />;
    else if (result.status === "evidence_only") {
      content = (
        <div className="flex flex-col gap-space-md">
          <EvidenceBand reason={result.reason} onRetry={() => handlers.onRetry(turn)} />
          <EvidenceExcerpts items={result.evidence} />
        </div>
      );
    } else content = <WithheldBand seeds={handlers.seeds} onSeed={handlers.onSeed} onWiden={hadScope ? () => handlers.onWiden(turn) : undefined} />;
  }

  return (
    <section data-turn className="flex flex-col gap-space-md">
      <h2 id={questionId} className="m-0 max-w-[80%] self-end rounded-lg bg-surface-muted px-3.5 py-2.5 text-body font-normal break-words whitespace-pre-wrap text-text">
        {turn.question}
      </h2>
      <ScopeLine scope={turn.scope} />
      <article aria-labelledby={questionId} className="flex flex-col gap-space-md">
        {content}
      </article>
    </section>
  );
}
