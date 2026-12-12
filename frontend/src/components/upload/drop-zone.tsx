"use client";

import { useRef, useState, type DragEvent, type ReactNode } from "react";
import { useExplorer } from "@/components/explorer/use-explorer";
import { cn } from "@/lib/utils";
import { fromDataTransfer } from "./collect";
import { uploadCopy } from "./copy";
import { useUploads } from "./use-uploads";

const hasFiles = (event: DragEvent) => Array.from(event.dataTransfer?.types ?? []).includes("Files");

/**
 * 바깥 파일 끌기 표적(DR49): 목록 전체에 점선 `border-control` 테두리와 "{폴더 이름}에 놓기"가 즉시 나타난다(DR50, 세부 확정 28).
 * 올리기 권한이 없으면(MEMBER, DEMO, 관리 범위 없는 ADMIN) 표적을 두지 않는다.
 */
export function DropZone({ children }: { children: ReactNode }) {
  const uploads = useUploads();
  const { current } = useExplorer();
  const [dragging, setDragging] = useState(false);
  // dragenter/leave는 자식 요소마다 되풀이되므로 들어간 횟수를 센다.
  const depth = useRef(0);

  if (!uploads.canUpload || !current) return <div data-drop-zone>{children}</div>;

  return (
    <div
      data-drop-zone
      className="relative"
      onDragEnter={(event) => {
        if (!hasFiles(event)) return;
        event.preventDefault();
        depth.current += 1;
        setDragging(true);
      }}
      onDragOver={(event) => {
        if (!hasFiles(event)) return;
        event.preventDefault();
        event.dataTransfer.dropEffect = "copy";
      }}
      onDragLeave={(event) => {
        if (!hasFiles(event)) return;
        depth.current = Math.max(0, depth.current - 1);
        if (depth.current === 0) setDragging(false);
      }}
      onDrop={(event) => {
        if (!hasFiles(event)) return;
        event.preventDefault();
        depth.current = 0;
        setDragging(false);
        void fromDataTransfer(event.dataTransfer).then(uploads.begin);
      }}
    >
      {children}
      {dragging ? (
        <div data-testid="drop-target" className={cn("pointer-events-none absolute inset-0 z-10 flex items-center justify-center rounded-lg border-2 border-dashed border-border-control bg-surface/80")}>
          <span className="sticky top-1/2 rounded-md border border-border-control bg-surface px-space-base py-space-sm text-body font-medium text-text">{uploadCopy.dropTarget(current.name)}</span>
        </div>
      ) : null}
    </div>
  );
}
