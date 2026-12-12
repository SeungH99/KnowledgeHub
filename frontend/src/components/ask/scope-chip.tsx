import { Button } from "@/components/ui/button";
import { Icon } from "@/components/ui/icon";
import { askCopy } from "./copy";

export type ScopeChoice = { folderId: string; name: string };

/**
 * 입력창 바로 위 범위 칩(DR42, 세부 확정 3): "범위: 구매 규정 ×", 없으면 "범위: 볼 수 있는 모든 문서". 높이 44px, rounded.md(알약 아님).
 * 칩을 누르면 폴더 고르기 창이 열리고 ×는 범위를 지운다.
 */
export function ScopeChip({ scope, onOpenPicker, onClear }: { scope: ScopeChoice | null; onOpenPicker: () => void; onClear: () => void }) {
  return (
    <div className="inline-flex min-h-touch-target max-w-full items-center self-start rounded-md border border-border-control bg-surface">
      <Button variant="ghost" aria-haspopup="dialog" onClick={onOpenPicker} className="h-auto min-h-touch-target min-w-0 flex-1 justify-start whitespace-normal rounded-md py-1 text-left text-label">
        <Icon name="folder" />
        <span className="min-w-0 break-words">{scope ? askCopy.scopeOf(scope.name) : askCopy.scopeAll}</span>
      </Button>
      {scope ? (
        <Button variant="ghost" size="icon" aria-label={askCopy.scopeClear} onClick={onClear} className="rounded-md">
          <Icon name="x" />
        </Button>
      ) : null}
    </div>
  );
}
