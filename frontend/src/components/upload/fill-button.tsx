"use client";

import { useRef } from "react";
import { Button } from "@/components/ui/button";
import { Icon } from "@/components/ui/icon";
import { uploadCopy } from "./copy";
import { useUploads } from "./use-uploads";

/**
 * [파일 채우기](세부 확정 17, 화면정의서 "문서 상태 표기"): 파일 선택 창을 열고, 고른 파일이 문서와 같은 형식인지 검사한 뒤
 * 올리기 트레이에 한 줄을 더한다. 다르면 FORMAT_MISMATCH 문구를 단추 아래에 보인다.
 */
export function FillButton({ document, name }: { document: { id: string; title: string; format: string; folderId: string }; name: string }) {
  const uploads = useUploads();
  const input = useRef<HTMLInputElement>(null);
  const error = uploads.fillError?.documentId === document.id ? uploads.fillError : null;
  const errorId = `fill-error-${document.id}`;
  return (
    <div className="flex flex-col items-start gap-space-xs">
      <Button variant="secondary" aria-label={`${name} ${uploadCopy.fillFile.label}`} aria-describedby={error ? errorId : undefined} onClick={() => input.current?.click()}>
        <Icon name="upload" />
        {uploadCopy.fillFile.label}
      </Button>
      <input
        ref={input}
        type="file"
        hidden
        tabIndex={-1}
        aria-label={uploadCopy.fillFile.pickerLabel}
        data-testid={`fill-input-${document.id}`}
        onChange={(event) => {
          const file = event.target.files?.[0];
          if (file) uploads.fill(document, file);
          event.target.value = "";
        }}
      />
      {error ? (
        <p id={errorId} role="alert" className="m-0 flex max-w-72 items-start gap-1.5 text-caption text-danger-text">
          <Icon name="triangle-alert" />
          {error.lines[0]}
        </p>
      ) : null}
    </div>
  );
}
