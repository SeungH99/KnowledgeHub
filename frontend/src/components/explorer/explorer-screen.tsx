"use client";

import { UploadDialog } from "@/components/upload/upload-dialog";
import { UploadProvider } from "@/components/upload/use-uploads";
import { DeleteDialog, MoveDialog, RefusalDialog } from "./explorer-dialogs";
import { ExplorerMain } from "./explorer-main";
import { ExplorerPanel } from "./explorer-panel";

/** 트리 칸과 본문과 대화상자를 한 자리에 모은 것(시험용 조합). 실제 화면은 앱 셸이 트리 칸을 따로 배치한다. */
export function ExplorerScreen() {
  return (
    <UploadProvider>
      <div className="flex">
        <div className="w-tree-width">
          <ExplorerPanel />
        </div>
        <ExplorerMain />
        <DeleteDialog />
        <RefusalDialog />
        <MoveDialog />
        <UploadDialog />
      </div>
    </UploadProvider>
  );
}
