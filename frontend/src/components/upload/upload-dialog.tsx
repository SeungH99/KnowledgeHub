"use client";

import { useEffect, useRef, useState } from "react";
import { Button } from "@/components/ui/button";
import { Dialog } from "@/components/ui/dialog";
import { Icon } from "@/components/ui/icon";
import { InlineAlert } from "@/components/ui/inline-alert";
import { RadioGroup } from "@/components/ui/radio-group";
import { uploadCopy, skipReasonLine } from "./copy";
import type { SkippedPlan } from "./plan";
import { useUploads, type Review } from "./use-uploads";

/** 건너뛸 파일 한 줄씩: 지원하지 않는 형식은 확장자를 모아 한 줄, 크기 초과는 파일마다 한 줄(올리기 오류 문구 표). */
export function SkippedList({ skipped, extensions, supported }: { skipped: SkippedPlan[]; extensions: string[]; supported: string[] }) {
  const unsupported = skipped.filter((item) => item.reason === "FILE_UNSUPPORTED_TYPE");
  const large = skipped.filter((item) => item.reason === "FILE_TOO_LARGE");
  const empty = skipped.filter((item) => item.reason === "FILE_EMPTY");
  return (
    <ul className="m-0 flex list-none flex-col gap-space-xs p-0 text-caption text-text-secondary">
      {unsupported.length > 0 ? (
        <li>
          {extensions.length > 0 ? `${extensions.join(", ")}: ` : `${unsupported.map((item) => item.relativePath).join(", ")}: `}
          {skipReasonLine("FILE_UNSUPPORTED_TYPE", supported)}
        </li>
      ) : null}
      {empty.map((item) => (
        <li key={item.relativePath}>
          {`${item.relativePath}: `}
          {skipReasonLine("FILE_EMPTY", supported)}
        </li>
      ))}
      {large.map((item) => (
        <li key={item.relativePath}>
          {`${item.relativePath}: `}
          {skipReasonLine("FILE_TOO_LARGE", supported, item.limitMb)}
        </li>
      ))}
    </ul>
  );
}

/** 올리기 확인 대화상자(DR41, DR26): 폴더·파일 수, 건너뛸 파일과 이유, 열람 범위. 열면 제목에 포커스, 안에서 Enter 한 번이면 기본값으로 올린다(세부 확정 13, 33). */
export function UploadDialog() {
  const uploads = useUploads();
  const { review } = uploads;
  const last = useRef<Review | null>(null);
  if (review) last.current = review;
  const shown = review ?? last.current;
  const [skippedOpen, setSkippedOpen] = useState(false);
  const confirm = useRef(uploads.confirm);
  confirm.current = uploads.confirm;
  const isOpen = review !== null;

  useEffect(() => {
    if (!isOpen) return;
    setSkippedOpen(false);
    function onKeyDown(event: KeyboardEvent) {
      if (event.key !== "Enter" || event.isComposing || event.defaultPrevented) return;
      // 단추와 링크의 Enter는 그 자신의 동작이다. 제목, 라디오 같은 곳의 Enter가 기본값으로 올리기다.
      if (event.target instanceof Element && event.target.closest("button, a, summary")) return;
      event.preventDefault();
      void confirm.current();
    }
    document.addEventListener("keydown", onKeyDown);
    return () => document.removeEventListener("keydown", onKeyDown);
  }, [isOpen]);

  if (!shown) return null;
  const { plan } = shown;
  const [errorTitle, errorBody] = (shown.error ?? "").split("\n");

  return (
    <Dialog
      open={isOpen}
      role="dialog"
      onClose={uploads.closeReview}
      title={uploadCopy.confirm.title(shown.folder.name)}
      actions={
        <>
          <Button variant="secondary" onClick={uploads.closeReview} disabled={shown.submitting}>
            {uploadCopy.confirm.cancel}
          </Button>
          <Button onClick={() => void uploads.confirm()} busy={shown.submitting} disabled={plan.fileCount === 0}>
            {uploadCopy.confirm.submit}
          </Button>
        </>
      }
    >
      <div className="flex flex-col gap-space-md">
        <p className="m-0 text-text">{plan.fileCount > 0 ? uploadCopy.confirm.counts(plan.folderCount, plan.fileCount) : uploadCopy.confirm.nothing}</p>
        {plan.skipped.length > 0 ? (
          <div className="flex flex-col gap-space-xs">
            <button
              type="button"
              aria-expanded={skippedOpen}
              onClick={() => setSkippedOpen((value) => !value)}
              className="inline-flex min-h-touch-target w-fit cursor-pointer items-center gap-space-xs border-0 bg-transparent p-0 text-body text-text"
            >
              {uploadCopy.confirm.skipped(plan.skipped.length)}
              <Icon name="chevron-down" className={skippedOpen ? "rotate-180" : ""} />
            </button>
            {skippedOpen ? <SkippedList skipped={plan.skipped} extensions={plan.skippedExtensions} supported={plan.supportedExtensions} /> : null}
          </div>
        ) : null}
        <RadioGroup
          legend={uploadCopy.confirm.scopeLegend}
          name="upload-scope"
          options={shown.options.map((option) => ({ value: option.value, label: option.label }))}
          value={shown.choice}
          onChange={(value) => uploads.chooseScope(value as "default" | "org")}
          disabled={shown.submitting}
        />
        {shown.error ? (
          <InlineAlert variant="danger" title={errorTitle}>
            {errorBody}
          </InlineAlert>
        ) : null}
      </div>
    </Dialog>
  );
}
