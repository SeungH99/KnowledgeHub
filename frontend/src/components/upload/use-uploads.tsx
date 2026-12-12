"use client";

import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { useOrg } from "@/components/app-shell/org-shell";
import { useExplorer } from "@/components/explorer/use-explorer";
import { formatOfName } from "@/components/explorer/tree-model";
import { ApiError } from "@/lib/api/client";
import { retryHint } from "@/lib/api/failure";
import type { FolderScope } from "@/lib/api/library";
import type { PickedFile } from "./collect";
import { uploadCopy } from "./copy";
import { planUpload, type UploadPlan } from "./plan";
import { trayView } from "./tray-state";
import { UploadManager, type UploadBatch } from "./upload-manager";
import { UploadSessionProvider, useUploadSession } from "./upload-session";

// 올리기 상태(DR36, DR41, DR43)를 탐색기 위에 얹는다. 전송과 묶음 복구는 UploadManager가 하고, 이 컨텍스트는 확인 대화상자 상태, 5초 조회,
// 묶음 단위 알림, 올린 뒤 탐색기 새로 읽기를 맡는다.

export type ScopeOption = { value: "default" | "org"; label: string; scope: FolderScope };
export type Review = {
  folder: { id: string; name: string };
  plan: UploadPlan;
  options: ScopeOption[];
  choice: ScopeOption["value"];
  submitting: boolean;
  error: string | null;
};
export type FillError = { documentId: string; lines: string[] };

type UploadsApi = {
  /** 올리기 단추와 끌어다 놓기 표적을 보일 수 있는가(ADMIN이고 관리 범위가 있다). */
  canUpload: boolean;
  batches: readonly UploadBatch[];
  active: boolean;
  review: Review | null;
  fillError: FillError | null;
  trayFailure: { batchId: string; lines: string[] } | null;
  begin: (picked: PickedFile[]) => void;
  chooseScope: (value: ScopeOption["value"]) => void;
  closeReview: () => void;
  confirm: () => Promise<void>;
  resendFailed: (batchId: string) => void;
  cancelRemaining: (batchId: string) => Promise<void>;
  dismiss: (batchId: string) => void;
  retryLoad: () => void;
  /** [파일 채우기]: 같은 형식인지 확인하고 보낸다. 다르면 FORMAT_MISMATCH 문구를 fillError로 둔다. */
  fill: (document: { id: string; title: string; format: string; folderId: string }, file: File) => void;
  /** 한 파일 보내기가 실패한 이유를 사용자 문구로 바꾸는 데 쓰는 형식 정보. */
  supportedExtensions: string[];
  limitMbOf: (fileName: string) => number | null;
};

const UploadsContext = createContext<UploadsApi | null>(null);

export function useUploads(): UploadsApi {
  const value = useContext(UploadsContext);
  if (!value) throw new Error("useUploads는 UploadProvider 안에서만 쓸 수 있습니다.");
  return value;
}

const MIB = 1024 * 1024;
// 올리기 세션의 관리자가 만들어지기 전 첫 렌더용. 저장소도 서버도 건드리지 않는다.
const PENDING_MANAGER = new UploadManager({ orgId: "", userId: "", storage: null });

function reviewError(error: unknown): string {
  if (error instanceof ApiError && error.code === "LIMIT_EXCEEDED") return uploadCopy.confirm.limit;
  if (error instanceof ApiError && (error.code === "SCOPE_NOT_ALLOWED" || error.code === "ROLE_REQUIRED")) return uploadCopy.confirm.forbidden;
  return `${uploadCopy.confirm.failed}\n${retryHint(error)}`;
}

/** 탐색기 위의 올리기 상태. 전송과 조회는 위의 올리기 세션(OrgShell)이 들고 있고, 여기는 확인 대화상자와 탐색기 연결을 맡는다. 세션이 없으면(시험) 스스로 둔다. */
export function UploadProvider({ children }: { children: ReactNode }) {
  const outer = useUploadSession();
  if (!outer) {
    return (
      <UploadSessionProvider>
        <UploadProviderInner>{children}</UploadProviderInner>
      </UploadSessionProvider>
    );
  }
  return <UploadProviderInner>{children}</UploadProviderInner>;
}

function UploadProviderInner({ children }: { children: ReactNode }) {
  const { org } = useOrg();
  const explorer = useExplorer();
  const { manager: sessionManager, batches } = useUploadSession()!;
  // 세션의 관리자가 아직 없는 첫 렌더에는 아무 일도 하지 않는 자리 표시용을 쓴다.
  const manager = sessionManager ?? PENDING_MANAGER;
  const [review, setReview] = useState<Review | null>(null);
  const [fillError, setFillError] = useState<FillError | null>(null);
  const [trayFailure, setTrayFailure] = useState<UploadsApi["trayFailure"]>(null);
  const canUpload = explorer.canCreate;
  const active = useUploadSession()!.active;

  // 관리자(조직, 사용자)가 바뀌면 열려 있던 확인 대화상자와 오류 줄을 치운다.
  useEffect(() => {
    setReview(null);
    setFillError(null);
    setTrayFailure(null);
  }, [sessionManager]);

  // 보낸 파일과 끝난 작업이 목록에 나타나도록 탐색기를 다시 읽는다(단계가 바뀔 때만).
  const { refreshList, announce } = explorer;
  const signature = batches.map((batch) => `${batch.id}:${batch.rows.map((row) => `${row.stage}.${row.send}`).join(",")}`).join("|");
  const seenSignature = useRef(signature);
  useEffect(() => {
    if (seenSignature.current === signature) return;
    seenSignature.current = signature;
    void refreshList();
  }, [signature, refreshList]);

  // 묶음 단위 알림(polite, DR43): 색인 완료 수가 늘 때, 끝났을 때, 취소됐을 때. 복구 직후의 첫 값은 알리지 않는다.
  const previous = useRef(new Map<string, { done: number; phase: string }>());
  useEffect(() => {
    const messages: string[] = [];
    for (const batch of batches) {
      const view = trayView(batch);
      const before = previous.current.get(batch.id);
      if (before) {
        if (view.phase !== before.phase && (view.phase === "settled" || view.phase === "cancelled")) {
          messages.push(view.phase === "cancelled" ? uploadCopy.announce.cancelled(view.sent, view.notUploaded) : uploadCopy.announce.finished(view.done, view.failedJobs.length + view.sendFailed.length));
        } else if (view.done > before.done) messages.push(uploadCopy.announce.indexed(view.done));
      }
      previous.current.set(batch.id, { done: view.done, phase: view.phase });
    }
    if (messages.length > 0) announce(messages.at(-1)!);
  }, [batches, announce]);

  const departmentNames = useMemo(() => {
    const names = new Map<string, string>();
    if (explorer.list.status === "ready") {
      for (const document of explorer.list.documents) for (const department of document.visibility?.departments ?? []) names.set(department.id, department.name);
    }
    return names;
  }, [explorer.list]);

  const begin = useCallback(
    (picked: PickedFile[]) => {
      const folder = explorer.current;
      if (!canUpload || !folder || picked.length === 0) return;
      const plan = planUpload(picked, explorer.formats, folder.name);
      const folderScope: FolderScope = folder.default_scope ?? { visibility: "ORG", department_ids: [] };
      const defaultLabel =
        folderScope.visibility === "ORG"
          ? uploadCopy.confirm.scopeOrg
          : (() => {
              const names = folderScope.department_ids.map((id) => departmentNames.get(id));
              return names.length > 0 && names.every(Boolean) ? names.join(", ") : uploadCopy.confirm.scopeDepartments;
            })();
      const options: ScopeOption[] = [{ value: "default", label: uploadCopy.confirm.defaultOption(defaultLabel), scope: folderScope }];
      // 조직 전체는 ORG_ALL 관리자만 고를 수 있다(DEPARTMENT 관리자는 자기 부서 범위만, API 명세서 3절).
      if (folderScope.visibility === "DEPARTMENTS" && org.admin_scope === "ORG_ALL") options.push({ value: "org", label: uploadCopy.confirm.scopeOrg, scope: { visibility: "ORG", department_ids: [] } });
      setReview({ folder: { id: folder.id, name: folder.name }, plan, options, choice: "default", submitting: false, error: null });
    },
    [canUpload, explorer.current, explorer.formats, departmentNames, org.admin_scope],
  );

  const confirm = useCallback(async () => {
    if (!review || review.submitting || review.plan.fileCount === 0) return;
    const option = review.options.find((item) => item.value === review.choice) ?? review.options[0];
    setReview({ ...review, submitting: true, error: null });
    try {
      await manager.start({ folder: review.folder, plan: review.plan, scope: option.scope });
    } catch (error) {
      setReview((open) => (open ? { ...open, submitting: false, error: reviewError(error) } : open));
      return;
    }
    setReview(null);
    announce(uploadCopy.announce.started(review.plan.fileCount));
    void explorer.reloadFolder(review.folder.id);
  }, [review, manager, explorer, announce]);

  const cancelRemaining = useCallback(
    async (batchId: string) => {
      setTrayFailure(null);
      try {
        await manager.cancelRemaining(batchId);
      } catch (error) {
        setTrayFailure({ batchId, lines: [uploadCopy.failed.cancel, retryHint(error)] });
      }
    },
    [manager],
  );

  const formats = explorer.formats;
  const api: UploadsApi = {
    canUpload,
    batches,
    active,
    review,
    fillError,
    trayFailure,
    begin,
    chooseScope: (value) => setReview((open) => (open ? { ...open, choice: value } : open)),
    closeReview: () => setReview((open) => (open?.submitting ? open : null)),
    confirm,
    resendFailed: (batchId) => manager.resendFailed(batchId),
    cancelRemaining,
    dismiss: (batchId) => manager.dismiss(batchId),
    retryLoad: () => void manager.poll(),
    fill: (document, file) => {
      // 형식 표를 읽지 못했으면(비어 있으면) 같은 형식인지 알 수 없다. 클라이언트가 거절하지 않고 서버(FORMAT_MISMATCH)가 판정하게 한다.
      const format = formatOfName(file.name, formats)?.format;
      if (formats.length > 0 && format !== document.format) {
        setFillError({ documentId: document.id, lines: [uploadCopy.sendError.formatMismatch] });
        return;
      }
      setFillError(null);
      manager.fillDocument({ id: document.id, title: document.title, folderId: document.folderId }, file);
    },
    supportedExtensions: formats.flatMap((format) => format.extensions),
    limitMbOf: (fileName) => {
      const extension = fileName.includes(".") ? fileName.slice(fileName.lastIndexOf(".")).toLowerCase() : "";
      const found = formats.find((format) => format.extensions.includes(extension));
      return found?.max_bytes ? Math.round((found.max_bytes / MIB) * 10) / 10 : null;
    },
  };
  return (
    <UploadsContext.Provider value={api}>{children}</UploadsContext.Provider>
  );
}
