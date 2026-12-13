"use client";

import { useRouter } from "next/navigation";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { usePolling } from "@/hooks/use-polling";
import { ApiError } from "@/lib/api/client";
import { fetchDocument, type DocumentDetail } from "@/lib/api/documents";
import {
  convertToConflictCopy,
  putDraft,
  readConflictCopy,
  saveDocument,
  startEditing,
  type DraftBody,
  type EditSession,
} from "@/lib/api/editing";
import { retryHint } from "@/lib/api/failure";
import { WriteIntent } from "@/lib/api/idempotency";
import { fetchFormats, type FolderScope } from "@/lib/api/library";
import { registerLeaveGuard } from "@/lib/leave-guard";
import { documentsPath } from "@/lib/routes";
import { Autosaver, type AutosaveState } from "./autosave";
import { editorCopy } from "./copy";
import { editorKind } from "./editor-kinds";
import { closeSource, openSource, type SourceShape } from "./source-text";

// 원문 편집기(KH-S09)의 상태와 동작: 편집 시작(임대), 자동 저장, 잠금 풀림, 저장과 충돌, 첫 저장 범위, 닫기. 화면(editor-screen)은 이 모델을 그리기만 한다.
// 내 내용이 우선이다: 어떤 실패에도 편집기의 글자는 바꾸지 않고(잠금이 풀려도, 저장이 거절돼도), 글자를 바꿔 끼우는 것은 사용자가 고른 충돌 전환과
// 한 번도 고치지 않은 읽기 전용 화면이 최신 내용을 받을 때뿐이다.

export type Open =
  | { kind: "loading" }
  | { kind: "unavailable" }
  | { kind: "unsupported" }
  | { kind: "narrow" }
  | { kind: "failed"; lines: string[]; retryable: boolean }
  | { kind: "ready" };

export type Mode = "editing" | "locked" | "lost";
export type ScopeChoice = "default" | "org";
export type ScopeOption = { value: ScopeChoice; label: string; scope: FolderScope };
export type Conflict = { existing: { id: string; updated_at: string } | null; busy: boolean; failure: string[] | null };
export type PreviousPanel = { status: "loading" } | { status: "ready"; draft: DraftBody } | { status: "failed" };
export type ScopeDialogState = { purpose: "first" | "change" };

type Lease = { draftId: string; baseVersionId: string | null; leaseToken: string };

function limitOrSchema(error: unknown): string[] | null {
  if (!(error instanceof ApiError)) return null;
  if (error.status === 413 && error.code === "LIMIT_EXCEEDED") return [editorCopy.tooLarge];
  if (error.status === 422 && error.code === "EDITOR_SCHEMA_VIOLATION") return [...editorCopy.schemaViolation];
  return null;
}

function openFailure(error: unknown): Open {
  if (error instanceof ApiError) {
    if (error.status === 413 && error.code === "LIMIT_EXCEEDED") return { kind: "failed", lines: [...editorCopy.openFailed.tooLarge], retryable: false };
    if (error.status === 422 && error.code === "EDITOR_SCHEMA_VIOLATION") return { kind: "failed", lines: [...editorCopy.openFailed.unreadable], retryable: false };
    if (error.status === 404 || error.status === 403) return { kind: "unavailable" };
    if (error.status === 409 && error.code === "DOCUMENT_STATE_CONFLICT") return { kind: "failed", lines: [...editorCopy.openFailed.unsupported], retryable: false };
  }
  return { kind: "failed", lines: [editorCopy.openFailed.title, retryHint(error)], retryable: true };
}

export function useEditorSession(input: { orgId: string; documentId: string; userName: string; adminScope: "ORG_ALL" | "DEPARTMENT" | null; desktop: boolean }) {
  const { orgId, documentId, userName, adminScope, desktop } = input;
  const router = useRouter();

  const [detail, setDetail] = useState<DocumentDetail | null>(null);
  const [detailGone, setDetailGone] = useState(false);
  const [editorGrade, setEditorGrade] = useState<string | null | undefined>(undefined);
  const [formatsError, setFormatsError] = useState<unknown>(null);
  const [open, setOpen] = useState<Open>({ kind: "loading" });
  const [mode, setMode] = useState<Mode>("editing");
  const [holder, setHolder] = useState<string | null>(null);
  const [content, setContent] = useState("");
  const [initial, setInitial] = useState<{ text: string; key: number }>({ text: "", key: 0 });
  const [autosave, setAutosave] = useState<AutosaveState>({ kind: "saved", at: new Date() });
  const [alertLines, setAlertLines] = useState<string[] | null>(null);
  const [savedVersion, setSavedVersion] = useState<number | null>(null);
  const [notice, setNotice] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const [takingLease, setTakingLease] = useState(false);
  const [conflict, setConflict] = useState<Conflict | null>(null);
  const [previous, setPrevious] = useState<PreviousPanel | null>(null);
  const [hasCopy, setHasCopy] = useState(false);
  const [scopeDialog, setScopeDialog] = useState<ScopeDialogState | null>(null);
  const [choice, setChoice] = useState<ScopeChoice>("default");
  const [scopeConfirmed, setScopeConfirmed] = useState(false);
  const [firstSaved, setFirstSaved] = useState(false);
  const [leave, setLeave] = useState<{ href: string } | null>(null);
  const [focusSave, setFocusSave] = useState(0);

  const lease = useRef<Lease | null>(null);
  const shape = useRef<SourceShape>({ bom: false, separator: "\n" });
  const text = useRef("");
  const edited = useRef(false);
  const autosaver = useRef<Autosaver | null>(null);
  const lastAutosaveError = useRef<unknown>(null);
  const intents = useRef({ start: new WriteIntent(), put: new WriteIntent(), save: new WriteIntent(), convert: new WriteIntent() });
  const alive = useRef(true);
  const starting = useRef(false);
  const latest = useRef({ detail, mode, open });
  latest.current = { detail, mode, open };

  useEffect(() => {
    alive.current = true;
    return () => {
      alive.current = false;
      // 화면을 떠나는 길(트리, 뒤로 가기, 닫기)에서 2초를 기다리던 마지막 입력을 버리지 않는다: 편집 중이면 한 번 더 보내고 멈춘다.
      if (latest.current.mode === "editing") autosaver.current?.finish();
      else autosaver.current?.stop();
    };
  }, []);

  // ---- 문서 상세(머리, 5초 갱신, 잠금이 풀렸는지) ----
  const refresh = useCallback(async () => {
    try {
      const next = await fetchDocument(orgId, documentId);
      if (alive.current) setDetail(next);
      return next;
    } catch (error) {
      if (alive.current && error instanceof ApiError && (error.status === 404 || error.status === 403)) setDetailGone(true);
      return null;
    }
  }, [orgId, documentId]);

  useEffect(() => {
    setDetail(null);
    setDetailGone(false);
    setEditorGrade(undefined);
    void refresh();
  }, [orgId, documentId, refresh]);

  // 형식 표에서 이 문서의 편집 등급을 찾는다(편집기 종류는 이 표가 정한다).
  const detailFormat = detail?.format;
  useEffect(() => {
    if (!detailFormat) return;
    const controller = new AbortController();
    fetchFormats(orgId, controller.signal).then(
      (formats) => !controller.signal.aborted && setEditorGrade(formats.find((item) => item.format === detailFormat)?.edit_grade ?? null),
      (error: unknown) => !controller.signal.aborted && (setEditorGrade("error"), setFormatsError(error)),
    );
    return () => controller.abort();
  }, [orgId, detailFormat]);

  const kind = editorGrade && editorGrade !== "error" ? editorKind(editorGrade) : null;
  const format = detail?.format ?? "md";

  // ---- 열람 범위 ----
  const scopeOptions = useMemo<ScopeOption[]>(() => {
    if (!detail) return [];
    const base: FolderScope = { visibility: detail.visibility.type, department_ids: detail.visibility.departments.map((item) => item.id) };
    const label = detail.visibility.type === "ORG" ? editorCopy.scopeOrg : detail.visibility.departments.map((item) => item.name).join(", ") || editorCopy.scopeDepartments;
    const options: ScopeOption[] = [{ value: "default", label, scope: base }];
    // 조직 전체는 ORG_ALL 관리자만 고를 수 있다(DEPARTMENT 관리자는 자기 부서 범위만).
    if (base.visibility === "DEPARTMENTS" && adminScope === "ORG_ALL") options.push({ value: "org", label: editorCopy.scopeOrg, scope: { visibility: "ORG", department_ids: [] } });
    return options;
  }, [detail, adminScope]);
  const isFirstSave = detail?.lifecycle === "DRAFT" && !firstSaved;
  const chosen = scopeOptions.find((item) => item.value === choice) ?? scopeOptions[0] ?? null;
  const scopeLabel = isFirstSave ? (chosen?.label ?? "") : detail ? (detail.visibility.type === "ORG" ? editorCopy.scopeOrg : detail.visibility.departments.map((item) => item.name).join(", ") || editorCopy.scopeDepartments) : "";

  // ---- 자동 저장 ----
  const goLost = useCallback(() => {
    autosaver.current?.stop();
    setMode("lost");
    setTakingLease(false);
  }, []);

  const openConflict = useCallback(() => {
    setConflict((current) => current ?? { existing: null, busy: false, failure: null });
    readConflictCopy(orgId, documentId).then(
      (copy) => {
        if (!alive.current) return;
        setHasCopy(true);
        setConflict((current) => (current ? { ...current, existing: { id: copy.id, updated_at: copy.updated_at } } : current));
      },
      () => undefined,
    );
  }, [orgId, documentId]);

  /** 쓰기 요청의 거절을 화면 상태로 옮긴다. 처리했으면 true. */
  const handleRefusal = useCallback(
    (error: unknown): boolean => {
      if (error instanceof ApiError && error.status === 409 && error.code === "EDIT_LEASE_LOST") {
        goLost();
        return true;
      }
      if (error instanceof ApiError && error.status === 409 && error.code === "VERSION_CONFLICT") {
        openConflict();
        return true;
      }
      const lines = limitOrSchema(error);
      if (lines) {
        setAlertLines(lines);
        return true;
      }
      return false;
    },
    [goLost, openConflict],
  );

  const buildAutosaver = useCallback(
    (baseline: string) => {
      autosaver.current?.stop();
      const next = new Autosaver({
        baseline,
        onState: (state) => {
          if (!alive.current || autosaver.current !== next) return;
          if (state.kind === "failed") lastAutosaveError.current = state.error;
          if (state.kind === "saved") setAlertLines(null);
          setAutosave(state);
        },
        send: async (value, options) => {
          const current = lease.current;
          if (!current) throw new Error("no lease");
          const full = closeSource(value, shape.current);
          try {
            await intents.current.put.run(`${current.draftId}\n${current.baseVersionId}\n${full}`, (key) =>
              putDraft(orgId, documentId, { draftId: current.draftId, baseVersionId: current.baseVersionId, leaseToken: current.leaseToken, content: full }, key, { keepalive: options.keepalive }),
            );
          } catch (error) {
            handleRefusal(error);
            throw error;
          }
        },
      });
      autosaver.current = next;
      return next;
    },
    [orgId, documentId, handleRefusal],
  );

  // ---- 편집 시작 ----
  /** 서버의 편집 세션을 화면에 반영한다. replace면 편집기의 글자를 서버 내용으로 바꿔 끼운다. */
  const applySession = useCallback(
    (session: EditSession, replace: boolean) => {
      if (session.read_only || !session.lease || !session.draft) {
        lease.current = null;
        autosaver.current?.stop();
        setMode("locked");
        setHolder(session.locked_by?.display_name ?? null);
        if (replace) {
          const opened = openSource(session.draft?.content ?? session.source_content ?? "");
          shape.current = opened.shape;
          text.current = opened.text;
          setContent(opened.text);
          setInitial((previousInitial) => ({ text: opened.text, key: previousInitial.key + 1 }));
        }
        return;
      }
      lease.current = { draftId: session.draft.id, baseVersionId: session.draft.base_version_id, leaseToken: session.lease.token };
      setMode("editing");
      setHolder(null);
      const serverRaw = session.draft.content;
      const adopt = replace || !edited.current;
      if (adopt) {
        const opened = openSource(serverRaw);
        shape.current = opened.shape;
        text.current = opened.text;
        setContent(opened.text);
        setInitial((previousInitial) => ({ text: opened.text, key: previousInitial.key + 1 }));
        buildAutosaver(opened.text);
        setAutosave({ kind: "saved", at: new Date(session.draft.updated_at) });
      } else {
        // 내가 고친 글자는 그대로 두고 서버의 임시 저장 기준만 새 임대에 맞춘다. 다르면 바로 보낸다.
        const serverText = openSource(serverRaw).text;
        const saver = buildAutosaver(serverText);
        if (text.current !== serverText) saver.change(text.current);
        else setAutosave({ kind: "saved", at: new Date(session.draft.updated_at) });
      }
    },
    [buildAutosaver],
  );

  const begin = useCallback(async () => {
    if (starting.current) return;
    starting.current = true;
    setOpen({ kind: "loading" });
    try {
      const session = await intents.current.start.run(documentId, (key) => startEditing(orgId, documentId, key));
      if (!alive.current) return;
      applySession(session, true);
      setOpen({ kind: "ready" });
    } catch (error) {
      if (alive.current) setOpen(openFailure(error));
    } finally {
      starting.current = false;
    }
  }, [orgId, documentId, applySession]);

  // 문서와 형식 표를 읽은 뒤: 없는 문서, 편집기가 없는 형식, 좁은 화면(임대를 잡지 않는다), 아니면 편집 시작.
  const grade = editorGrade;
  useEffect(() => {
    if (detailGone) return setOpen({ kind: "unavailable" });
    if (!detail || grade === undefined) return;
    if (grade === "error") return setOpen(openFailure(formatsError));
    if (!kind) return setOpen({ kind: "unsupported" });
    if (!desktop) {
      if (latest.current.open.kind === "loading" || latest.current.open.kind === "narrow") setOpen({ kind: "narrow" });
      return;
    }
    if (latest.current.open.kind === "loading" || latest.current.open.kind === "narrow") void begin();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [detailGone, detail?.id, grade, kind, desktop]);

  // 잠금을 잃었거나 남이 쥔 상태에서 [편집 시작]. 내가 고친 글자는 그대로 둔다.
  const takeLease = useCallback(async () => {
    if (takingLease) return;
    setTakingLease(true);
    try {
      const session = await intents.current.start.run(documentId, (key) => startEditing(orgId, documentId, key));
      if (!alive.current) return;
      applySession(session, false);
    } catch (error) {
      if (alive.current) setAlertLines([editorCopy.openFailed.title, retryHint(error)]);
    } finally {
      if (alive.current) setTakingLease(false);
    }
  }, [orgId, documentId, takingLease, applySession]);

  // 5초마다 상세를 다시 읽는다(머리의 두 칸, 남의 잠금이 풀렸는지).
  usePolling(refresh, open.kind === "ready");

  // ---- 글자 변경 ----
  const onChange = useCallback((next: string) => {
    text.current = next;
    edited.current = true;
    setContent(next);
    setNotice(null);
    setSavedVersion(null);
    autosaver.current?.change(next);
  }, []);

  // ---- 저장 ----
  const adoptSaved = useCallback((result: { draft: { id: string; base_version_id: string }; version: { version_no: number } }) => {
    if (lease.current) lease.current = { ...lease.current, draftId: result.draft.id, baseVersionId: result.draft.base_version_id };
    autosaver.current?.reset(text.current);
    setAutosave({ kind: "saved", at: new Date() });
    setSavedVersion(result.version.version_no);
    setAlertLines(null);
  }, []);

  const doSave = useCallback(
    async (scope: FolderScope | null) => {
      setSaving(true);
      setAlertLines(null);
      setSavedVersion(null);
      try {
        const flushed = (await autosaver.current?.flush()) ?? true;
        if (!alive.current) return;
        if (!flushed) {
          // 임시 저장이 안 됐으면 새 버전을 만들지 않는다. 잠금 풀림·충돌·크기 거절은 이미 화면에 알렸다.
          if (latest.current.mode === "editing" && !conflictOpenRef.current && !limitOrSchema(lastAutosaveError.current)) setAlertLines([editorCopy.saveFailed, retryHint(lastAutosaveError.current)]);
          return;
        }
        const current = lease.current;
        if (!current) return;
        const result = await intents.current.save.run(`${current.draftId}\n${current.leaseToken}\n${scope ? JSON.stringify(scope) : ""}`, (key) =>
          saveDocument(orgId, documentId, { draftId: current.draftId, leaseToken: current.leaseToken, scope: scope ?? undefined }, key),
        );
        if (!alive.current) return;
        adoptSaved(result);
        if (scope) setFirstSaved(true);
        void refresh();
      } catch (error) {
        if (!alive.current) return;
        if (handleRefusal(error)) return;
        if (error instanceof ApiError && error.status === 403 && error.code === "SCOPE_NOT_ALLOWED") setAlertLines([...editorCopy.forbiddenScope]);
        else if (error instanceof ApiError && error.status === 400 && error.code === "INVALID_INPUT") setAlertLines([...editorCopy.empty]);
        else setAlertLines([editorCopy.saveFailed, retryHint(error)]);
      } finally {
        if (alive.current) setSaving(false);
      }
    },
    [orgId, documentId, adoptSaved, handleRefusal, refresh],
  );

  const conflictOpenRef = useRef(false);
  conflictOpenRef.current = conflict !== null;

  const save = useCallback(async () => {
    if (saving || mode !== "editing") return;
    if (text.current.length === 0) {
      setAlertLines([...editorCopy.empty]);
      return;
    }
    if (isFirstSave && !scopeConfirmed) {
      setScopeDialog({ purpose: "first" });
      return;
    }
    await doSave(isFirstSave ? (chosen?.scope ?? null) : null);
  }, [saving, mode, isFirstSave, scopeConfirmed, chosen, doSave]);

  const confirmScope = useCallback(async () => {
    const purpose = scopeDialog?.purpose;
    setScopeDialog(null);
    setScopeConfirmed(purpose === "first");
    if (purpose === "first") await doSave(chosen?.scope ?? null);
  }, [scopeDialog, chosen, doSave]);

  const cancelScope = useCallback(() => {
    setScopeDialog(null);
    setFocusSave((value) => value + 1);
  }, []);

  // ---- 충돌 ----
  const closeConflict = useCallback(() => {
    if (conflict?.busy) return;
    setConflict(null);
    setFocusSave((value) => value + 1);
  }, [conflict]);

  const convert = useCallback(async () => {
    if (!conflict || conflict.busy) return;
    const replaceExisting = conflict.existing !== null;
    setConflict({ ...conflict, busy: true, failure: null });
    const flushed = (await autosaver.current?.flush()) ?? true;
    if (!alive.current) return;
    const current = lease.current;
    if (!flushed || !current) {
      setConflict((value) => (value ? { ...value, busy: false, failure: [editorCopy.conflict.notSaved, retryHint(lastAutosaveError.current)] } : value));
      return;
    }
    try {
      const result = await intents.current.convert.run(`${current.draftId}\n${replaceExisting}`, (key) => convertToConflictCopy(orgId, documentId, { draftId: current.draftId, replaceExisting }, key));
      if (!alive.current) return;
      setHasCopy(true);
      edited.current = false;
      applySession(result, true);
      setConflict(null);
      setAlertLines(null);
      setNotice(result.read_only ? editorCopy.lock.openedLatest : editorCopy.lock.openedLatestEditable);
      void refresh();
    } catch (error) {
      if (!alive.current) return;
      const existing = error instanceof ApiError && error.status === 409 && error.code === "DOCUMENT_STATE_CONFLICT" ? (error.problem.existing_conflict_copy as { id: string; updated_at: string } | undefined) : undefined;
      if (existing) setConflict({ existing, busy: false, failure: null });
      else if (error instanceof ApiError && error.status === 409 && error.code === "EDIT_LEASE_LOST") {
        setConflict(null);
        goLost();
      } else setConflict((value) => (value ? { ...value, busy: false, failure: [editorCopy.conflict.failed, retryHint(error)] } : value));
    }
  }, [conflict, orgId, documentId, applySession, refresh, goLost]);

  const openPrevious = useCallback(() => {
    setConflict(null);
    setPrevious({ status: "loading" });
    readConflictCopy(orgId, documentId).then(
      (draft) => alive.current && setPrevious({ status: "ready", draft }),
      () => alive.current && setPrevious({ status: "failed" }),
    );
  }, [orgId, documentId]);

  const closePrevious = useCallback(() => {
    setPrevious(null);
    setFocusSave((value) => value + 1);
  }, []);

  // 보내지 못한 변경이 있는가. 잠금을 잃은 뒤에도 자동 저장기는 마지막 글자를 기억한다. 남이 쥔 읽기 전용은 내가 고친 적이 있을 때만 센다.
  const hasUnsaved = useCallback(() => {
    if (!(autosaver.current?.hasUnsaved() ?? false)) return false;
    return latest.current.mode !== "locked" || edited.current;
  }, []);

  /** 떠나도 되는가: 먼저 임시 저장을 비운다. 잠금을 잃었거나 저장이 안 되면 false(묻는다). */
  const settleBeforeLeaving = useCallback(async (): Promise<boolean> => {
    if (!hasUnsaved()) return true;
    if (latest.current.mode === "editing") {
      const ok = (await autosaver.current?.flush()) ?? true;
      if (ok) return true;
    }
    return !hasUnsaved();
  }, [hasUnsaved]);

  /** 이동 하나(링크, 트리의 폴더 단추). 보낼 것이 없으면 false, 있으면 비우고 가거나 묻는다(구현 결정 1). */
  const leaveVia = useCallback(
    (href: string, go: () => void): boolean => {
      if (!hasUnsaved()) return false;
      void settleBeforeLeaving().then((ok) => {
        if (!alive.current) return go();
        if (ok) go();
        else setLeave({ href });
      });
      return true;
    },
    [hasUnsaved, settleBeforeLeaving],
  );

  // ---- 닫기, 이동 ----
  const listPath = useCallback(
    (withRow: boolean) => {
      const folderId = latest.current.detail?.folder.id;
      const query = new URLSearchParams();
      if (folderId) query.set("folder", folderId);
      if (withRow) query.set("row", documentId);
      const text = query.toString();
      return `${documentsPath(orgId)}${text ? `?${text}` : ""}`;
    },
    [orgId, documentId],
  );

  const close = useCallback(async () => {
    const ok = await settleBeforeLeaving();
    if (!alive.current) return;
    if (!ok) {
      setLeave({ href: listPath(true) });
      return;
    }
    router.push(listPath(true));
  }, [router, listPath, settleBeforeLeaving]);

  const confirmLeave = useCallback(() => {
    const target = leave?.href;
    setLeave(null);
    if (target) router.push(target);
  }, [leave, router]);

  const stayEditing = useCallback(() => setLeave(null), []);

  // 저장되지 않은 변경이 있을 때만 다른 화면으로 가는 링크를 멈추고 묻는다(대화상자 표 "편집 중 이동"). 브라우저 닫기·새로고침은 브라우저 경고를 쓴다.
  useEffect(() => {
    if (open.kind !== "ready") return;
    function onClick(event: MouseEvent) {
      if (event.defaultPrevented || event.button !== 0 || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
      const anchor = event.target instanceof Element ? event.target.closest("a[href]") : null;
      if (!anchor || anchor.getAttribute("target") === "_blank" || anchor.hasAttribute("download")) return;
      if (!hasUnsaved()) return;
      const url = new URL(anchor.getAttribute("href") ?? "", window.location.href);
      if (url.origin !== window.location.origin) return;
      event.preventDefault();
      event.stopPropagation();
      const href = `${url.pathname}${url.search}${url.hash}`;
      leaveVia(href, () => router.push(href));
    }
    function onBeforeUnload(event: BeforeUnloadEvent) {
      if (hasUnsaved()) event.preventDefault();
    }
    function onPageHide() {
      autosaver.current?.flushOnHide();
    }
    document.addEventListener("click", onClick, true);
    window.addEventListener("beforeunload", onBeforeUnload);
    window.addEventListener("pagehide", onPageHide);
    const unregister = registerLeaveGuard((href, go) => leaveVia(href, go));
    return () => {
      document.removeEventListener("click", onClick, true);
      window.removeEventListener("beforeunload", onBeforeUnload);
      window.removeEventListener("pagehide", onPageHide);
      unregister();
    };
  }, [open.kind, hasUnsaved, leaveVia, router]);

  // ---- 남의 잠금 ----
  const editingBy = detail?.editing_by?.display_name ?? null;
  const otherHolds = mode === "locked" || mode === "lost" ? editingBy !== null && editingBy !== userName : false;
  const holderName = otherHolds ? editingBy : (holder ?? editingBy);
  const canTake = (mode === "locked" || mode === "lost") && !otherHolds && !saving;

  const changeScope = useCallback(() => setScopeDialog({ purpose: "change" }), []);

  return {
    detail,
    open,
    kind,
    format,
    mode,
    holderName,
    otherHolds,
    canTake,
    takingLease,
    initial,
    content,
    autosave,
    alertLines,
    savedVersion,
    notice,
    saving,
    conflict,
    previous,
    hasCopy,
    scopeDialog,
    scopeOptions,
    choice,
    setChoice,
    scopeLabel,
    isFirstSave,
    leave,
    focusSave,
    listPath,
    // 동작
    onChange,
    save,
    close,
    confirmLeave,
    stayEditing,
    takeLease,
    retryOpen: begin,
    retryAutosave: () => void autosaver.current?.retry(),
    changeScope,
    confirmScope,
    cancelScope,
    convert,
    closeConflict,
    openPrevious,
    closePrevious,
    shape: shape.current,
  };
}
