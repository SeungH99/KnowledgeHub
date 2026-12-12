"use client";

import { useEffect, useRef, useState } from "react";
import { useOrg } from "@/components/app-shell/org-shell";
import { RestrictedScreen } from "@/components/admin/restricted-screen";
import { Button } from "@/components/ui/button";
import { Combobox, type ComboOption } from "@/components/ui/combobox";
import { Icon } from "@/components/ui/icon";
import { InlineAlert } from "@/components/ui/inline-alert";
import { Skeleton } from "@/components/ui/skeleton";
import { useFocusOnMount } from "@/hooks/use-focus-on-mount";
import { fetchAccessCheck, searchAccessDocuments, searchAccessUsers, type AccessVerdict } from "@/lib/api/access-check";
import { ApiError } from "@/lib/api/client";
import { accessCopy } from "./copy";

// KH-S07 접근 판정 확인(ADMIN 전용). 대상은 서버가 목록에 주는 멤버와 관리 범위 안 문서뿐이다. 범위 밖 대상은 이름도 개수도 보이지 않는다.

type Outcome = { status: "idle" } | { status: "judging" } | { status: "result"; verdict: AccessVerdict } | { status: "outOfScope" } | { status: "failed" };

const decided = (iso: string) => new Intl.DateTimeFormat("sv-SE", { dateStyle: "short", timeStyle: "short" }).format(new Date(iso));

export function AccessCheckScreen() {
  const { org } = useOrg();
  if (org.role !== "ADMIN") return <RestrictedScreen role={org.role === "DEMO" ? "DEMO" : "MEMBER"} orgId={org.id} />;
  return <AdminAccessCheck orgId={org.id} />;
}

function AdminAccessCheck({ orgId }: { orgId: string }) {
  const title = useFocusOnMount<HTMLHeadingElement>(true);
  const [user, setUser] = useState<ComboOption | null>(null);
  const [document, setDocument] = useState<ComboOption | null>(null);
  const [outcome, setOutcome] = useState<Outcome>({ status: "idle" });
  const [announcement, setAnnouncement] = useState("");
  const resultTitle = useRef<HTMLHeadingElement>(null);
  const noteTitle = useRef<HTMLDivElement>(null);
  const inFlight = useRef(false);

  const ready = user !== null && document !== null;

  async function judge() {
    if (!user || !document || inFlight.current) return;
    inFlight.current = true;
    setOutcome({ status: "judging" });
    setAnnouncement(accessCopy.judging);
    try {
      const verdict = await fetchAccessCheck(orgId, user.id, document.id);
      setOutcome({ status: "result", verdict });
      setAnnouncement(accessCopy.result.announce(verdict.allowed));
    } catch (error) {
      if (error instanceof ApiError && [400, 403, 404].includes(error.status)) setOutcome({ status: "outOfScope" });
      else setOutcome({ status: "failed" });
      setAnnouncement("");
    } finally {
      inFlight.current = false;
    }
  }

  function changed<T>(set: (value: T) => void) {
    return (value: T) => {
      set(value);
      // 고른 대상이 바뀌면 앞의 판정을 치운다. 옛 답이 새 선택 옆에 남지 않게 한다.
      setOutcome({ status: "idle" });
    };
  }

  // 결과(또는 중립 오류)가 그려진 뒤 그 제목으로 포커스를 옮긴다. 판정 단추가 busy에서 풀리는 렌더와 겹치지 않도록 효과로 한다.
  useEffect(() => {
    if (outcome.status === "result") resultTitle.current?.focus();
    else if (outcome.status === "outOfScope") noteTitle.current?.focus();
  }, [outcome]);

  const judging = outcome.status === "judging";
  return (
    <div className="flex max-w-answer-max flex-col gap-space-lg p-space-base md:p-space-lg">
      <h1 ref={title} tabIndex={-1} className="m-0 font-head text-heading text-text outline-none">
        {accessCopy.title}
      </h1>
      <p role="status" className="sr-only">
        {announcement}
      </p>

      <form
        className="flex flex-col gap-space-md md:flex-row md:items-end"
        onSubmit={(event) => {
          event.preventDefault();
          void judge();
        }}
      >
        <div className="min-w-0 flex-1">
          <Combobox
            label={accessCopy.user}
            value={user}
            onChange={changed(setUser)}
            disabled={judging}
            search={async (query, signal) => (await searchAccessUsers(orgId, query, signal)).map((item) => ({ id: item.id, label: item.display_name }))}
            messages={{ loading: accessCopy.combo.loading, empty: accessCopy.combo.noUser, failed: accessCopy.combo.failed, count: accessCopy.combo.userCount }}
          />
        </div>
        <div className="min-w-0 flex-1">
          <Combobox
            label={accessCopy.document}
            value={document}
            onChange={changed(setDocument)}
            disabled={judging}
            search={async (query, signal) => (await searchAccessDocuments(orgId, query, signal)).map((item) => ({ id: item.id, label: item.title }))}
            messages={{ loading: accessCopy.combo.loading, empty: accessCopy.combo.noDocument, failed: accessCopy.combo.failed, count: accessCopy.combo.documentCount }}
          />
        </div>
        <Button
          type="submit"
          busy={judging}
          aria-disabled={!ready || undefined}
          className={!ready ? "opacity-45 cursor-not-allowed" : undefined}
          onClick={(event) => {
            if (!ready) event.preventDefault();
          }}
        >
          {judging ? accessCopy.judging : accessCopy.judge}
        </Button>
      </form>

      <div aria-busy={judging}>
        {outcome.status === "idle" ? (
          <section aria-labelledby="result-empty" className="flex flex-col gap-space-sm rounded-md border border-border p-space-lg">
            <h2 id="result-empty" className="m-0 text-label text-text">
              {accessCopy.result.title}
            </h2>
            <p className="m-0 text-text-secondary">{accessCopy.empty}</p>
          </section>
        ) : null}
        {outcome.status === "judging" ? (
          <div aria-hidden="true" className="flex flex-col gap-space-md rounded-md border border-border p-space-lg">
            <Skeleton className="h-5 w-1/4" />
            <Skeleton className="h-4 w-full" />
            <Skeleton className="h-4 w-full" />
          </div>
        ) : null}
        {outcome.status === "outOfScope" ? (
          <div ref={noteTitle} tabIndex={-1} className="outline-none">
            <InlineAlert variant="info" title={accessCopy.outOfScope.title}>
              {accessCopy.outOfScope.body}
            </InlineAlert>
          </div>
        ) : null}
        {outcome.status === "failed" ? (
          <div className="flex flex-col items-start gap-space-md">
            <InlineAlert variant="danger" title={accessCopy.failed.title}>
              {accessCopy.failed.body}
            </InlineAlert>
            <Button variant="secondary" onClick={() => void judge()}>
              <Icon name="rotate-cw" />
              {accessCopy.failed.retry}
            </Button>
          </div>
        ) : null}
        {outcome.status === "result" ? (
          <section aria-labelledby="result-title" className="flex flex-col gap-space-md rounded-md border border-border p-space-lg">
            <h2 id="result-title" ref={resultTitle} tabIndex={-1} className="m-0 font-head text-title text-text outline-none">
              {accessCopy.result.title}
            </h2>
            <p className="m-0 flex flex-wrap items-center gap-space-md">
              <strong className="inline-flex items-center gap-1.5 text-title font-semibold text-text">
                <Icon name={outcome.verdict.allowed ? "circle-check" : "circle-x"} size="lg" />
                {outcome.verdict.allowed ? accessCopy.result.allowed : accessCopy.result.denied}
              </strong>
              <span className="text-caption text-text-secondary tabular-nums">{accessCopy.result.decidedAt(decided(outcome.verdict.decided_at))}</span>
            </p>
            <div className="overflow-x-auto">
              <table className="w-full border-collapse text-body">
                <thead>
                  <tr className="border-b border-border">
                    <th scope="col" className="px-space-md py-space-sm text-left text-label">
                      {accessCopy.result.columns.reason}
                    </th>
                    <th scope="col" className="px-space-md py-space-sm text-left text-label">
                      {accessCopy.result.columns.verdict}
                    </th>
                    <th scope="col" className="px-space-md py-space-sm text-left text-label">
                      {accessCopy.result.columns.detail}
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {outcome.verdict.reasons.map((reason) => {
                    const text = accessCopy.reasons[reason.code as keyof typeof accessCopy.reasons] ?? accessCopy.otherReason;
                    return (
                      <tr key={reason.code} className="border-b border-border">
                        <th scope="row" className="px-space-md py-space-sm text-left font-normal whitespace-nowrap text-text">
                          {text.label}
                        </th>
                        <td className="px-space-md py-space-sm whitespace-nowrap">{reason.passed ? accessCopy.result.allowed : accessCopy.result.denied}</td>
                        <td className="px-space-md py-space-sm text-text-secondary">{reason.passed ? text.passed : text.failed}</td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          </section>
        ) : null}
      </div>
    </div>
  );
}
