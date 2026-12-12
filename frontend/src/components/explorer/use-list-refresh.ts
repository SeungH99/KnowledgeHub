"use client";

import { useEffect, useRef } from "react";
import { useUploads } from "@/components/upload/use-uploads";
import { uploadCopy } from "@/components/upload/copy";
import { usePolling } from "@/hooks/use-polling";
import type { DocumentItem } from "@/lib/api/library";
import { useExplorer } from "./use-explorer";

const live = (document: DocumentItem) => document.target_job?.status === "QUEUED" || document.target_job?.status === "RUNNING";

/**
 * 목록 5초 갱신(DR12, DR43): 대기·처리 중인 작업이 있을 때만 다시 읽고, 탭이 가려지면 멈춘다.
 * 올리기가 진행 중이면 파일 대기 문서도 곧 바뀌므로 함께 읽는다. 색인이 끝난 수는 묶음 단위로 한 번 알린다(올리기 트레이가 알리는 중이면 건너뛴다).
 */
export function useListRefresh(documents: readonly DocumentItem[], ready: boolean) {
  const explorer = useExplorer();
  const uploads = useUploads();
  const pendingNow = uploads.active && documents.some((document) => document.lifecycle === "UPLOAD_PENDING");
  const enabled = ready && (documents.some(live) || pendingNow);
  usePolling(() => explorer.refreshList(), enabled);

  const previous = useRef<Set<string>>(new Set());
  const { announce } = explorer;
  const trayBusy = uploads.batches.length > 0;
  useEffect(() => {
    if (!ready) return;
    const current = new Set(documents.filter(live).map((document) => document.id));
    const finished = documents.filter((document) => previous.current.has(document.id) && !current.has(document.id) && document.target_job?.status === "READY");
    if (finished.length > 0 && !trayBusy) announce(uploadCopy.announce.listIndexed(finished.length));
    previous.current = current;
  }, [documents, ready, announce, trayBusy]);
}
