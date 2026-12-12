import type { StageKey } from "@/lib/api/queries";
import { Icon } from "@/components/ui/icon";
import { Skeleton } from "@/components/ui/skeleton";
import { cn } from "@/lib/utils";
import { STAGES, stageStates } from "./ask-model";
import { askCopy } from "./copy";

/**
 * 답을 기다리는 동안 서버가 알려 주는 실제 단계(DS StageIndicator, DR6). 완료는 체크, 진행 중은 스피너와 굵은 글자, 대기는 빈 원이고
 * 색 말고도 숨김 글자("완료", "진행 중", "대기")로 구분한다. 알림은 화면 `main`의 상주 polite 영역이 맡아서 이 목록 자체에는 live 역할이 없다.
 */
export function StageIndicator({ stage }: { stage: StageKey | null }) {
  const states = stageStates(stage);
  return (
    <div className="flex flex-col gap-space-md">
      <ol aria-label={askCopy.stagesLabel} className="m-0 flex list-none flex-wrap gap-x-5 gap-y-2 p-0 text-body">
        {STAGES.map((key) => {
          const state = states[key];
          return (
            <li
              key={key}
              aria-current={state === "current" ? "step" : undefined}
              className={cn("flex items-center gap-space-sm", state === "done" && "text-text-secondary", state === "current" && "font-medium text-text", state === "waiting" && "text-text-muted")}
            >
              {state === "done" ? <Icon name="check" className="text-success" /> : null}
              {state === "current" ? <Icon name="loader-circle" spin /> : null}
              {state === "waiting" ? <span aria-hidden="true" className="size-4 shrink-0 rounded-full border border-text-muted" /> : null}
              {askCopy.stage[key]}
              <span className="sr-only">{askCopy.stageState[state]}</span>
            </li>
          );
        })}
      </ol>
      <div aria-hidden="true" className="flex flex-col gap-3">
        <Skeleton className="w-full" />
        <Skeleton className="w-11/12" />
        <Skeleton className="w-2/3" />
      </div>
    </div>
  );
}
