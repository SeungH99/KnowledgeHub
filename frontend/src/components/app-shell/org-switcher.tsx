"use client";

import Link from "next/link";
import { useEffect, useRef, useState, type KeyboardEvent } from "react";
import { DEMO_ACCOUNTS, demoAccountOf, type Organization, type Session } from "@/lib/api/auth";
import { retryHint } from "@/lib/api/failure";
import { Icon } from "@/components/ui/icon";
import { InlineAlert } from "@/components/ui/inline-alert";
import { cn } from "@/lib/utils";

type Props = {
  session: Session;
  org: Organization;
  /** 체험 계정을 바꾼다(체험 로그인 + 새 계정의 첫 화면). */
  onSwitchDemo: (account: string) => Promise<void>;
};

const SWITCHER = "group flex min-h-[52px] w-full items-center justify-between gap-space-sm rounded-md px-2.5 py-1.5 text-left leading-tight text-text no-underline";
const SWITCHER_INTERACTIVE = "cursor-pointer border border-transparent bg-transparent hover:bg-surface-muted";

function Identity({ org, chevron }: { org: Organization; chevron: boolean }) {
  return (
    <>
      <span className="flex min-w-0 flex-col gap-0.5">
        <span className="truncate font-medium">{org.name}</span>
        {/* hover 면(surface-muted) 위 text-muted는 4.11:1이라 text-secondary로 올린다(a11y 검토). */}
        <span className="text-caption text-text-muted group-hover:text-text-secondary">{org.role}</span>
      </span>
      {chevron ? <Icon name="chevrons-up-down" /> : null}
    </>
  );
}

/** 사이드바 아래 조직 전환(DR1): 조직명과 역할을 함께 보인다. 체험 계정 전환은 이 버튼이 여는 메뉴 안 목록이다(DR29). */
export function OrgSwitcher({ session, org, onSwitchDemo }: Props) {
  if (org.role === "DEMO") return <DemoSwitcher session={session} org={org} onSwitchDemo={onSwitchDemo} />;

  if (session.organizations.length > 1) {
    return (
      <Link href={`/organizations?from=switch&current=${org.id}`} aria-label={`${org.name} ${org.role}, 조직 전환`} className={cn(SWITCHER, SWITCHER_INTERACTIVE)}>
        <Identity org={org} chevron />
      </Link>
    );
  }

  return (
    <div className={SWITCHER}>
      <Identity org={org} chevron={false} />
    </div>
  );
}

function DemoSwitcher({ session, org, onSwitchDemo }: Props) {
  const [open, setOpen] = useState(false);
  const [pending, setPending] = useState(false);
  const [failure, setFailure] = useState<string | null>(null);
  const trigger = useRef<HTMLButtonElement>(null);
  const menu = useRef<HTMLDivElement>(null);
  const current = demoAccountOf(session);
  const choosing = useRef(false);

  // 메뉴 밖을 누르면 닫는다. blur로 닫으면 macOS Safari·Firefox의 mousedown에서 relatedTarget이 null이라 click 전에 메뉴가 사라진다.
  useEffect(() => {
    if (!open) return;
    function onPointerDown(event: PointerEvent) {
      const target = event.target as Node;
      if (!menu.current?.contains(target) && !trigger.current?.contains(target)) setOpen(false);
    }
    document.addEventListener("pointerdown", onPointerDown);
    return () => document.removeEventListener("pointerdown", onPointerDown);
  }, [open]);

  function close(restoreFocus: boolean) {
    setOpen(false);
    if (restoreFocus) trigger.current?.focus();
  }

  function items() {
    return Array.from(menu.current?.querySelectorAll<HTMLElement>("[role=menuitemradio]") ?? []);
  }

  function onMenuKeyDown(event: KeyboardEvent) {
    const rows = items();
    const index = rows.indexOf(document.activeElement as HTMLElement);
    const move = (next: number) => {
      event.preventDefault();
      rows[(next + rows.length) % rows.length]?.focus();
    };
    if (event.key === "ArrowDown") move(index + 1);
    else if (event.key === "ArrowUp") move(index - 1);
    else if (event.key === "Home") move(0);
    else if (event.key === "End") move(rows.length - 1);
    else if (event.key === "Escape") {
      event.preventDefault();
      close(true);
    } else if (event.key === "Tab") setOpen(false);
  }

  async function choose(account: string) {
    if (choosing.current) return;
    if (account === current?.account) return close(true);
    choosing.current = true;
    setPending(true);
    setFailure(null);
    try {
      await onSwitchDemo(account);
    } catch (error) {
      setFailure(retryHint(error));
    } finally {
      choosing.current = false;
      setPending(false);
      setOpen(false);
    }
  }

  return (
    <div className="relative">
      {failure ? (
        <InlineAlert variant="danger" title="체험 계정을 바꾸지 못했습니다." className="mb-space-xs">
          {failure}
        </InlineAlert>
      ) : null}
      <button
        ref={trigger}
        type="button"
        aria-label={`${org.name} ${org.role}, 체험 계정 전환`}
        aria-haspopup="menu"
        aria-expanded={open}
        aria-busy={pending || undefined}
        onClick={() => {
          setOpen((value) => !value);
          // 열리면 현재 계정(없으면 첫 항목)으로 포커스를 옮긴다.
          queueMicrotask(() => (items().find((row) => row.getAttribute("aria-checked") === "true") ?? items()[0])?.focus());
        }}
        className={cn(SWITCHER, SWITCHER_INTERACTIVE)}
      >
        <Identity org={org} chevron />
      </button>
      {open ? (
        <div
          ref={menu}
          role="menu"
          aria-label="체험 계정"
          onKeyDown={onMenuKeyDown}
          className="absolute right-0 bottom-full left-0 z-20 mb-space-xs flex flex-col gap-0.5 rounded-md border border-border-control bg-surface p-space-xs shadow-raised"
        >
          {DEMO_ACCOUNTS.map((account) => {
            const checked = account.account === current?.account;
            return (
              <button
                key={account.account}
                type="button"
                role="menuitemradio"
                aria-checked={checked}
                tabIndex={-1}
                onClick={() => void choose(account.account)}
                className={cn(
                  "flex min-h-touch-target w-full cursor-pointer items-center gap-space-sm rounded-sm border-0 bg-transparent px-2.5 text-left text-body text-text hover:bg-background",
                  checked && "bg-surface-muted font-semibold",
                )}
              >
                {checked ? <Icon name="check" /> : <span className="w-4 shrink-0" aria-hidden="true" />}
                {account.label}
              </button>
            );
          })}
        </div>
      ) : null}
    </div>
  );
}
