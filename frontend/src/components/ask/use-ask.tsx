"use client";

import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { createContext, useCallback, useContext, useEffect, useMemo, useRef, useState, type ReactNode, type RefObject } from "react";
import type { Role, Session } from "@/lib/api/auth";
import { ApiError } from "@/lib/api/client";
import { clearFolderCache } from "@/lib/api/folder-cache";
import { findFolderChain } from "@/lib/api/folder-path";
import { fetchFolders, type FolderItem } from "@/lib/api/library";
import { fetchConversation, fetchSeedQuestions, streamQuery, type QueryEvent, type QueryRequest, type QueryResult, type SeedQuestion, type StageKey } from "@/lib/api/queries";
import { askPath, landingPath } from "@/lib/routes";
import { useSession } from "@/lib/session";
import { usePolling } from "@/hooks/use-polling";
import {
  advanceStage,
  failureOfError,
  failureOfEvent,
  questionProblem,
  sourceCount,
  turnsFromConversation,
  type AskTurn,
  type QueryFailure,
  type TurnBody,
} from "./ask-model";
import type { OpenCitation } from "./answer-view";
import { askCopy } from "./copy";
import type { ScopeChoice } from "./scope-chip";

// 질의 화면(KH-S03)의 상태와 동작. 화면 코드(ask-screen.tsx)는 이 값을 그리기만 한다.
// 이 제공자는 /o/{orgId}/ 화면 틀 안에 있어 /ask 와 /ask/{conversationId} 두 주소가 같은 상태를 본다: 첫 질문으로 대화가 생기면 주소만 바꾸고
// 화면은 그대로 둔다(진행 중인 스트림이 끊기지 않는다). 주소가 다른 대화로 바뀌거나 질의 화면을 떠나면 진행 중 요청을 중단하고 상태를 비운다.

type Opening = "idle" | "loading" | "error" | "missing";

export type AskApi = {
  orgId: string;
  /** 지금 로그인한 사용자. 바뀌면(체험 계정 전환, 다른 사용자로 로그인) 앞 계정의 대화·초안·범위·폴더를 모두 버린다. */
  userId: string;
  isAdmin: boolean;
  /** 공개 시연 계정(체험 계정)이면 안내 띠를 보인다(DR14). */
  isDemo: boolean;
  turns: AskTurn[];
  /** 위 막대와 숨김 h1에 쓰는 대화 제목(첫 질문 앞부분). 새 대화면 null. */
  title: string | null;
  opening: Opening;
  /** 답변을 만드는 동안(보내는 중이거나 서버가 아직 쓰는 중인 턴이 있을 때) 입력을 잠근다. */
  locked: boolean;
  conversationId: string | null;
  draft: string;
  setDraft: (value: string) => void;
  inputError: string | null;
  scope: ScopeChoice | null;
  clearScope: () => void;
  setScopeFolder: (choice: ScopeChoice) => void;
  pickerOpen: boolean;
  openPicker: () => void;
  closePicker: () => void;
  seeds: readonly SeedQuestion[] | null;
  seedsFailed: boolean;
  folders: readonly FolderItem[] | null;
  noDocuments: boolean;
  /** 스크린리더 알림. polite는 단계와 답변 도착, alert는 실패. */
  polite: string;
  alertText: string;
  submit: () => void;
  chooseSeed: (seed: SeedQuestion) => void;
  chooseFolder: (folder: FolderItem) => void;
  retry: (turn: AskTurn) => void;
  widen: (turn: AskTurn) => void;
  reloadConversation: () => void;
  retryOpen: () => void;
  openCitation: OpenCitation;
  sessionDialogOpen: boolean;
  /** 제자리 로그인에 성공했다. 같은 사용자면 화면을 그대로 두고, 다른 사용자면 비우고 그 계정의 첫 화면으로 간다. */
  signedIn: (session: Session) => void;
  composerRef: RefObject<HTMLTextAreaElement | null>;
  /** 값이 바뀔 때마다 포커스를 옮긴다: 대화를 열면 제목, 새 대화로 돌아오면 입력창. */
  headingFocus: number;
  composerFocus: number;
};

const AskContext = createContext<AskApi | null>(null);

export function useAsk(): AskApi {
  const value = useContext(AskContext);
  if (!value) throw new Error("useAsk는 AskProvider 안에서만 쓸 수 있습니다.");
  return value;
}

const ASK_ROUTE = /^\/o\/([^/]+)\/ask(?:\/([^/?#]+))?\/?$/;
const SEED_LIMIT = 4;

type Props = {
  orgId: string;
  userId: string;
  role: Role;
  /** 사이드바의 지난 대화 목록을 다시 읽게 한다(새 대화, 순서). */
  conversations: { reload: () => void };
  /** 번호 표식과 출처 목록 항목을 눌렀을 때. 출처·원문 패널(KH-S06)이 붙을 자리이고 지금은 아무 일도 하지 않는다. */
  onOpenCitation?: OpenCitation;
  children: ReactNode;
};

export function AskProvider({ orgId, userId, role, conversations, onOpenCitation, children }: Props) {
  const pathname = usePathname() ?? "";
  const search = useSearchParams();
  const router = useRouter();
  const sessionApi = useSession();

  const match = ASK_ROUTE.exec(pathname);
  const isAskRoute = match !== null && match[1] === orgId;
  const routeId = isAskRoute ? (match[2] ?? null) : null;
  const folderParam = search?.get("folder") ?? null;

  const [turns, setTurns] = useState<AskTurn[]>([]);
  const [title, setTitle] = useState<string | null>(null);
  const [opening, setOpening] = useState<Opening>("idle");
  const [draft, setDraftState] = useState("");
  const [inputError, setInputError] = useState<string | null>(null);
  const [scope, setScope] = useState<ScopeChoice | null>(null);
  const [pickerOpen, setPickerOpen] = useState(false);
  const [polite, setPolite] = useState("");
  const [alertText, setAlertText] = useState("");
  const [sessionDialogOpen, setSessionDialogOpen] = useState(false);
  const [headingFocus, setHeadingFocus] = useState(0);
  const [composerFocus, setComposerFocus] = useState(0);
  const [seeds, setSeeds] = useState<readonly SeedQuestion[] | null>(null);
  const [seedsFailed, setSeedsFailed] = useState(false);
  const [folders, setFolders] = useState<readonly FolderItem[] | null>(null);
  const [noDocuments, setNoDocuments] = useState(false);

  /** 화면에 있는 대화의 ID. 주소가 이 값과 같으면 우리가 만든 주소라 아무것도 하지 않는다. */
  const own = useRef<string | null>(null);
  const controller = useRef<AbortController | null>(null);
  /** 대화를 여는 요청. 질의 요청(controller)과 따로 둬서 서로 중단하지 않는다. */
  const openController = useRef<AbortController | null>(null);
  /** 화면을 비울 때마다 올린다. 늦게 도착한 응답과 이벤트는 만든 때의 값과 다르면 버린다. */
  const epoch = useRef(0);
  const keyCounter = useRef(0);
  const seedChoice = useRef<SeedQuestion | null>(null);
  const composerRef = useRef<HTMLTextAreaElement | null>(null);
  const reloadList = useRef(conversations.reload);
  reloadList.current = conversations.reload;
  const turnsRef = useRef(turns);
  turnsRef.current = turns;

  const abortRunning = useCallback(() => {
    controller.current?.abort();
    controller.current = null;
  }, []);
  const abortOpening = useCallback(() => {
    openController.current?.abort();
    openController.current = null;
  }, []);

  const resetAll = useCallback(() => {
    epoch.current += 1;
    abortRunning();
    abortOpening();
    own.current = null;
    seedChoice.current = null;
    setTurns([]);
    setTitle(null);
    setOpening("idle");
    setDraftState("");
    setInputError(null);
    setScope(null);
    setPickerOpen(false);
    setPolite("");
    setAlertText("");
    setSessionDialogOpen(false);
  }, [abortRunning, abortOpening]);

  const setBody = useCallback((key: string, body: TurnBody) => {
    setTurns((previous) => previous.map((turn) => (turn.key === key ? { ...turn, body } : turn)));
  }, []);

  const announceFailure = useCallback((failure: QueryFailure) => {
    const text = askCopy.failure[failure];
    setAlertText(`${text.title} ${text.body}`);
  }, []);

  const announceResult = useCallback((result: QueryResult) => {
    if (result.status === "answered") setPolite(askCopy.arrived(sourceCount(result)));
    else setPolite(result.status === "evidence_only" ? askCopy.evidenceTitle : askCopy.withheldTitle);
  }, []);

  // 주소: 첫 질문으로 대화가 생기면 주소만 바꾼다. 화면을 다시 그리지도 요청을 다시 보내지도 않는다.
  const replaceUrl = useCallback(
    (conversationId: string) => {
      window.history.replaceState(null, "", `${askPath(orgId)}/${conversationId}`);
    },
    [orgId],
  );

  const openConversation = useCallback(
    async (id: string) => {
      const mine = epoch.current;
      const ctl = new AbortController();
      openController.current = ctl;
      own.current = id;
      setOpening("loading");
      try {
        const detail = await fetchConversation(orgId, id, ctl.signal);
        if (mine !== epoch.current) return;
        setTurns(turnsFromConversation(detail));
        setTitle(detail.title);
        setOpening("idle");
        setHeadingFocus((value) => value + 1);
      } catch (error) {
        if (mine !== epoch.current || ctl.signal.aborted) return;
        if (error instanceof ApiError && error.status === 404) {
          own.current = null;
          setOpening("missing");
        } else if (error instanceof ApiError && error.status === 401) {
          // 세션 만료: 공통 가드(OrgShell)가 로그인 화면으로 보낸다. 여기서는 오류를 그리지 않는다.
          setOpening("idle");
        } else setOpening("error");
      } finally {
        if (openController.current === ctl) openController.current = null;
      }
    },
    [orgId],
  );

  // 주소가 가리키는 대화가 화면의 대화와 다르면(사이드바에서 다른 대화를 열었거나 [새 대화]) 지금 것을 비운다. 질의 화면을 떠나도 비운다.
  useEffect(() => {
    if (!isAskRoute) {
      if (own.current !== null || turnsRef.current.length > 0) resetAll();
      return;
    }
    if (routeId === own.current) return;
    resetAll();
    if (routeId) void openConversation(routeId);
    else setComposerFocus((value) => value + 1);
  }, [isAskRoute, routeId, resetAll, openConversation]);

  useEffect(
    () => () => {
      epoch.current += 1;
      controller.current?.abort();
      openController.current?.abort();
      // 정리 뒤 다시 마운트되면(StrictMode, 개발 서버) 주소의 대화를 새로 열어야 한다. 중단한 열기를 연 것으로 기억하고 있으면 해골에서 멈춘다.
      own.current = null;
    },
    [],
  );

  // 첫 화면의 예시 질문과 볼 수 있는 최상위 폴더. 숨은 폴더는 서버가 주지 않는다.
  useEffect(() => {
    if (!isAskRoute) return;
    const ctl = new AbortController();
    setSeeds(null);
    setSeedsFailed(false);
    setFolders(null);
    setNoDocuments(false);
    fetchSeedQuestions(orgId, ctl.signal).then(
      (list) => !ctl.signal.aborted && setSeeds((list ?? []).slice(0, SEED_LIMIT)),
      () => !ctl.signal.aborted && setSeedsFailed(true),
    );
    (async () => {
      const [root] = await fetchFolders(orgId, null, ctl.signal);
      if (ctl.signal.aborted) return;
      if (!root) {
        setFolders([]);
        setNoDocuments(true);
        return;
      }
      const top = await fetchFolders(orgId, root.id, ctl.signal);
      if (!ctl.signal.aborted) setFolders(top);
    })().catch(() => undefined);
    return () => ctl.abort();
  }, [orgId, userId, isAskRoute]);

  // 같은 조직 안에서 계정이 바뀌면 앞 계정의 대화, 초안, 범위와 폴더 기억을 버린다(앞 계정이 본 폴더 이름이 새 계정에게 보이지 않게).
  const lastUser = useRef(userId);
  useEffect(() => {
    if (lastUser.current === userId) return;
    lastUser.current = userId;
    clearFolderCache(orgId);
    resetAll();
  }, [userId, orgId, resetAll]);

  // 탐색기의 [이 폴더에 질문]이 `?folder=`로 보낸다. 이름은 폴더 사슬에서 읽고, 지금 볼 수 없는 폴더면 무시한다(ID를 보이지 않는다).
  const appliedFolder = useRef<string | null>(null);
  useEffect(() => {
    if (!folderParam) {
      appliedFolder.current = null;
      return;
    }
    if (appliedFolder.current === folderParam) return;
    appliedFolder.current = folderParam;
    const ctl = new AbortController();
    findFolderChain(orgId, folderParam, ctl.signal).then(
      (found) => {
        const target = found?.chain[found.chain.length - 1];
        if (!ctl.signal.aborted && target) setScope({ folderId: target.id, name: target.name });
      },
      () => undefined,
    );
    return () => {
      ctl.abort();
      appliedFolder.current = null; // 중단한 조회를 적용한 것으로 기억하지 않는다(StrictMode)
    };
  }, [folderParam, orgId]);

  const run = useCallback(
    async (key: string, request: QueryRequest) => {
      abortRunning();
      const mine = epoch.current;
      const ctl = new AbortController();
      controller.current = ctl;
      const live = () => !ctl.signal.aborted && mine === epoch.current;
      let currentKey = key;
      let stage: StageKey | null = null;
      setBody(key, { kind: "generating", stage: null });

      const fail = (failure: QueryFailure) => {
        setBody(currentKey, { kind: "error", failure });
        announceFailure(failure);
      };

      const onEvent = (event: QueryEvent) => {
        if (!live()) return;
        if (event.type === "turn") {
          if (!request.conversationId && event.conversationId) {
            own.current = event.conversationId;
            replaceUrl(event.conversationId);
          }
          const previousKey = currentKey;
          currentKey = event.turnId || currentKey;
          setTurns((previous) => previous.map((turn) => (turn.key === previousKey ? { ...turn, key: currentKey, turnId: event.turnId || null } : turn)));
        } else if (event.type === "stage") {
          stage = advanceStage(stage, event.stage);
          if (stage) {
            setBody(currentKey, { kind: "generating", stage });
            setPolite(askCopy.stageAnnounce[stage]);
          }
        } else if (event.type === "result") {
          setBody(currentKey, { kind: "done", result: event.result, live: true });
          announceResult(event.result);
          reloadList.current();
        } else {
          fail(failureOfEvent(event.code));
          reloadList.current();
        }
      };

      try {
        const outcome = await streamQuery(orgId, request, { signal: ctl.signal, onEvent });
        if (live() && !outcome.terminal) {
          fail("network");
          reloadList.current();
        }
      } catch (error) {
        if (!live()) return;
        let failure = failureOfError(error, { conversation: Boolean(request.conversationId), seed: Boolean(request.seedQuestionId) });
        if (failure === "conversation_missing" && request.seedQuestionId && request.conversationId) {
          // 없는 대화와 없는 예시 질문이 같은 404다. 대화가 아직 열리면 없는 것은 예시 질문이다.
          const stillThere = await fetchConversation(orgId, request.conversationId).then(
            () => true,
            () => false,
          );
          if (!live()) return;
          if (stillThere) failure = "rejected";
        }
        if (failure === "session") {
          // 제자리 로그인: 보낸 질문은 입력창으로 돌려놓고 자동으로 다시 보내지 않는다(DR11).
          const question = turnsRef.current.find((turn) => turn.key === currentKey)?.question ?? "";
          setTurns((previous) => previous.filter((turn) => turn.key !== currentKey));
          setDraftState(question);
          setSessionDialogOpen(true);
          return;
        }
        if (failure === "conversation_missing") {
          const question = turnsRef.current.find((turn) => turn.key === currentKey)?.question ?? "";
          resetAll();
          setDraftState(question);
          setOpening("missing");
          window.history.replaceState(null, "", askPath(orgId));
          return;
        }
        fail(failure);
      } finally {
        if (controller.current === ctl) controller.current = null;
      }
    },
    [orgId, abortRunning, setBody, announceFailure, announceResult, replaceUrl, resetAll],
  );

  const send = useCallback(
    (input: { question: string; seedId?: string; scope: ScopeChoice | null }) => {
      keyCounter.current += 1;
      const key = `local-${keyCounter.current}`;
      const asked: AskTurn = {
        key,
        turnId: null,
        question: input.question,
        scope: input.scope ? { kind: "folder", folderId: input.scope.folderId, name: input.scope.name } : { kind: "none" },
        resend: input.seedId ? { seedQuestionId: input.seedId } : { question: input.question },
        scopeFolderId: input.scope?.folderId ?? null,
        body: { kind: "generating", stage: null },
      };
      setTurns((previous) => [...previous, asked]);
      setDraftState("");
      setInputError(null);
      setAlertText("");
      setPolite("");
      seedChoice.current = null;
      void run(key, { ...(input.seedId ? { seedQuestionId: input.seedId } : { question: input.question }), conversationId: own.current, scopeFolderId: input.scope?.folderId ?? null });
    },
    [run],
  );

  // 대화를 여는 동안과 여는 데 실패한 동안도 잠근다(그 사이 보낸 질문이 어느 대화에 붙는지 알 수 없다). 없는 대화(missing)는 첫 화면이라 잠그지 않는다.
  const locked = opening === "loading" || opening === "error" || turns.some((turn) => turn.body.kind === "generating" || turn.body.kind === "working");

  const submit = useCallback(() => {
    if (locked) return;
    const problem = questionProblem(draft);
    if (problem) {
      setInputError(problem.kind === "empty" ? askCopy.empty : askCopy.tooLong(problem.max, problem.length));
      return;
    }
    const question = draft.trim();
    const seed = seedChoice.current && seedChoice.current.text === question ? seedChoice.current : null;
    send({ question, seedId: seed?.id, scope });
  }, [locked, draft, scope, send]);

  const retry = useCallback(
    (turn: AskTurn) => {
      if (locked) return;
      const request: QueryRequest = { ...turn.resend, conversationId: own.current, scopeFolderId: turn.scopeFolderId };
      if (turn.body.kind === "error") {
        // 검색 실패나 닿지 못한 요청: 같은 자리에서 같은 질문을 다시 보낸다.
        setAlertText("");
        void run(turn.key, request);
        return;
      }
      // 일시 장애 띠: 새 답변 자리에 같은 질문과 같은 범위로 다시 묻는다.
      const sameScope = turn.scope.kind === "folder" ? { folderId: turn.scope.folderId, name: turn.scope.name } : null;
      send({ question: turn.question, seedId: turn.resend.seedQuestionId, scope: sameScope });
    },
    [locked, run, send],
  );

  const widen = useCallback(
    (turn: AskTurn) => {
      if (locked) return;
      setScope(null);
      send({ question: turn.question, scope: null });
    },
    [locked, send],
  );

  const refreshConversation = useCallback(
    async (silent: boolean) => {
      const id = own.current;
      if (!id) return;
      const mine = epoch.current;
      try {
        const detail = await fetchConversation(orgId, id);
        if (mine !== epoch.current) return;
        // 지금 이 화면에서 답을 만드는 중인 턴이 있으면 덮지 않는다(조용한 갱신만).
        if (silent && turnsRef.current.some((turn) => turn.body.kind === "generating")) return;
        const next = turnsFromConversation(detail);
        // 서버가 쓰는 중이던 턴이 끝났을 때만 사이드바 목록(순서, 제목)이 달라진다. 조용한 갱신은 그때만 다시 읽는다.
        const working = (list: AskTurn[]) => list.filter((turn) => turn.body.kind === "working").length;
        const changed = !silent || working(next) !== working(turnsRef.current);
        setTurns(next);
        setTitle(detail.title);
        setAlertText("");
        if (changed) reloadList.current();
      } catch (error) {
        if (mine !== epoch.current) return;
        if (error instanceof ApiError && error.status === 404) {
          resetAll();
          setOpening("missing");
          window.history.replaceState(null, "", askPath(orgId));
        } else if (!silent) setAlertText(`${askCopy.openFailed.title}`);
      }
    },
    [orgId, resetAll],
  );

  // 서버가 아직 쓰는 중인 턴("작성 중")은 5초마다 다시 읽어 끝났는지 본다(DR12).
  const hasWorking = own.current !== null && turns.some((turn) => turn.body.kind === "working");
  usePolling(() => refreshConversation(true), hasWorking);

  const chooseSeed = useCallback((seed: SeedQuestion) => {
    seedChoice.current = seed;
    setDraftState(seed.text);
    setInputError(null);
    setComposerFocus((value) => value + 1);
  }, []);

  const chooseFolder = useCallback((folder: FolderItem) => {
    setScope({ folderId: folder.id, name: folder.name });
    setComposerFocus((value) => value + 1);
  }, []);

  const signedIn = useCallback(
    (session: Session) => {
      sessionApi.signIn(session);
      setSessionDialogOpen(false);
      if (session.user_id === userId) {
        setComposerFocus((value) => value + 1);
        return;
      }
      resetAll();
      router.push(landingPath(session) ?? "/organizations");
    },
    [sessionApi, userId, resetAll, router],
  );

  const api = useMemo<AskApi>(
    () => ({
      orgId,
      userId,
      isAdmin: role === "ADMIN",
      isDemo: role === "DEMO",
      turns,
      title: title ?? (turns[0]?.question ?? null),
      opening,
      locked,
      conversationId: own.current,
      draft,
      setDraft: (value) => {
        setDraftState(value);
        if (seedChoice.current && seedChoice.current.text !== value.trim()) seedChoice.current = null;
        setInputError(null);
      },
      inputError,
      scope,
      clearScope: () => setScope(null),
      setScopeFolder: (choice) => {
        setScope(choice);
        setPickerOpen(false);
        setComposerFocus((value) => value + 1);
      },
      pickerOpen,
      openPicker: () => setPickerOpen(true),
      closePicker: () => setPickerOpen(false),
      seeds,
      seedsFailed,
      folders,
      noDocuments,
      polite,
      alertText,
      submit,
      chooseSeed,
      chooseFolder,
      retry,
      widen,
      reloadConversation: () => void refreshConversation(false),
      retryOpen: () => {
        if (routeId) {
          resetAll();
          void openConversation(routeId);
        }
      },
      openCitation: onOpenCitation ?? (() => undefined),
      sessionDialogOpen,
      signedIn,
      composerRef,
      headingFocus,
      composerFocus,
    }),
    [orgId, userId, role, turns, title, opening, locked, draft, inputError, scope, pickerOpen, seeds, seedsFailed, folders, noDocuments, polite, alertText, submit, chooseSeed, chooseFolder, retry, widen, refreshConversation, routeId, resetAll, openConversation, onOpenCitation, sessionDialogOpen, signedIn, headingFocus, composerFocus],
  );

  return <AskContext.Provider value={api}>{children}</AskContext.Provider>;
}
