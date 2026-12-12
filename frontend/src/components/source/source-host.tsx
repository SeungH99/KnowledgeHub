"use client";

import { useEffect, useId, useMemo, useRef, useState } from "react";
import { Overlay } from "@/components/app-shell/overlay";
import { useAsk } from "@/components/ask/use-ask";
import { useMediaQuery } from "@/hooks/use-media-query";
import { prefersReducedMotion } from "@/lib/motion";
import { sourceCopy } from "./copy";
import { resolveSource, type ResolvedSource } from "./source-model";
import { SourcePanel } from "./source-panel";
import { useSourceController } from "./source-provider";

const EXIT_MS = 260;

/** 닫은 뒤 포커스: 연 번호 표식이나 출처 목록 항목, 사라졌으면 남아 있는 결과 제목(화면 제목 h1). */
function restoreFocus(trigger: HTMLElement | null) {
  if (trigger?.isConnected) trigger.focus();
  else document.querySelector<HTMLElement>("main h1[tabindex='-1']")?.focus();
}

/**
 * 출처 패널의 자리(DR21, DR28): 1280px 이상은 대화 옆 `aside`(complementary, 400px, 폭 변화는 즉시), 미만은 덮는 오른쪽 시트(1024)나 전체 화면(390)이고
 * 둘 다 `role="dialog"` + `aria-modal` + 제목 연결, 뒤는 inert, Esc·막·[닫기]·뒤로 가기로 닫는다. 무엇을 보일지는 주소의 `source`와 대화로 푼다.
 */
export function SourcePanelHost() {
  const ask = useAsk();
  const source = useSourceController();
  const wide = useMediaQuery("(min-width: 1280px)");
  const titleRef = useRef<HTMLHeadingElement>(null);
  const titleId = useId();
  const resolved = useMemo(() => resolveSource(ask.turns, source.current), [ask.turns, source.current]);
  const open = resolved !== null;

  // 시트가 닫히는 250ms 동안은 마지막으로 보이던 내용을 그대로 두고, 그 뒤에는 근거를 DOM에서도 치운다(닫은 패널에 근거 글이 남지 않게).
  const [shown, setShown] = useState<ResolvedSource | null>(resolved);
  if (resolved && resolved !== shown) setShown(resolved);
  useEffect(() => {
    if (open || !shown) return;
    const timer = setTimeout(() => setShown(null), wide || prefersReducedMotion() ? 0 : EXIT_MS);
    return () => clearTimeout(timer);
  }, [open, shown, wide]);

  // 풀 수 없는 주소 값은 패널을 열지 않고 쿼리만 지운다: 없는 턴, 답변이 없거나(작성 중·실패) 다시 열 때 가려진 답, 모르는 인용(eng 3회차 D22).
  // 대화를 여는 동안과 아직 비어 있는 동안은 기다린다(대화가 오면 풀린다).
  const settled = ask.opening === "missing" || (ask.opening === "idle" && ask.turns.length > 0);
  useEffect(() => {
    if (source.current && !resolved && settled) source.clearInvalid();
  }, [source, resolved, settled]);

  // 열면 제목으로(시트는 Overlay가 getInitialFocus로), 닫으면 연 표식으로 돌아간다.
  const wasOpen = useRef(false);
  useEffect(() => {
    if (open && !wasOpen.current && wide) titleRef.current?.focus();
    if (!open && wasOpen.current) restoreFocus(source.trigger.current);
    wasOpen.current = open;
  }, [open, wide, source.trigger]);

  // 이미 열린 패널에서 다른 번호 표식을 눌러도 제목으로 옮긴다(표식에 남은 미리보기도 함께 사라진다). [이전]·[다음]은 눌린 단추에 포커스를 둔다.
  useEffect(() => {
    if (source.opens > 0 && open && wide) titleRef.current?.focus();
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [source.opens]);

  const panel = shown ? (
    <SourcePanel
      orgId={ask.orgId}
      source={shown}
      nonce={source.nonce}
      onGo={(citation) => source.go(shown.turnId, citation)}
      onClose={source.close}
      onAvailability={(available) => source.report(shown.turnId, shown.citation.id, available)}
      titleRef={titleRef}
      titleId={titleId}
    />
  ) : null;

  if (wide) {
    if (!shown) return null;
    return (
      <aside
        aria-label={sourceCopy.panelLabel}
        onKeyDown={(event) => {
          if (event.key === "Escape" && !event.defaultPrevented) {
            event.preventDefault();
            source.close();
          }
        }}
        className="flex w-panel-width shrink-0 flex-col border-l border-border bg-surface"
      >
        {panel}
      </aside>
    );
  }

  return (
    <Overlay
      open={open}
      onClose={source.close}
      side="right"
      labelledBy={titleId}
      panelClassName="max-md:w-full"
      getInertTargets={() => Array.from(document.querySelector("[data-shell-root]")?.children ?? [])}
      getInitialFocus={() => titleRef.current}
    >
      {panel}
    </Overlay>
  );
}
