"use client";

import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { RadioGroup } from "@/components/ui/radio-group";
import { editorCopy } from "./copy";
import type { ScopeChoice, ScopeDialogState, ScopeOption } from "./use-editor-session";

/** 열람 범위 확인(DR53, DR41 모양): 처음 저장할 때 한 번, 그리고 머리 [바꾸기]. 같은 RadioGroup이고 제목과 단추만 다르다. 입력 칸이 있어 role=dialog다. */
export function ScopeDialog({
  state,
  options,
  choice,
  onChoose,
  onConfirm,
  onCancel,
}: {
  state: ScopeDialogState | null;
  options: ScopeOption[];
  choice: ScopeChoice;
  onChoose: (value: ScopeChoice) => void;
  onConfirm: () => void;
  onCancel: () => void;
}) {
  const first = state?.purpose !== "change";
  const copy = editorCopy.scopeDialog;
  return (
    <Dialog
      open={state !== null}
      role="dialog"
      onClose={onCancel}
      title={first ? copy.firstTitle : copy.changeTitle}
      actions={
        <>
          <Button variant="secondary" onClick={onCancel}>
            {copy.cancel}
          </Button>
          <Button onClick={onConfirm}>{first ? copy.firstConfirm : copy.changeConfirm}</Button>
        </>
      }
    >
      <div className="flex flex-col gap-space-md">
        <p className="m-0">{first ? copy.firstBody : copy.changeBody}</p>
        <RadioGroup
          legend={copy.legend}
          name="editor-scope"
          options={options.map((option) => ({ value: option.value, label: option.value === "default" ? copy.defaultOption(option.label) : option.label }))}
          value={choice}
          onChange={(value) => onChoose(value as ScopeChoice)}
        />
      </div>
    </Dialog>
  );
}
