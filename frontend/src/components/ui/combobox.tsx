"use client";

import { useEffect, useId, useRef, useState, type KeyboardEvent } from "react";
import { cn } from "@/lib/utils";
import { Icon } from "./icon";

export type ComboOption = { id: string; label: string };

type Props = {
  /** 보이는 라벨. 입력과 목록의 이름이 된다. */
  label: string;
  value: ComboOption | null;
  onChange: (value: ComboOption | null) => void;
  /** 입력한 글자로 목록을 읽는다(빈 글자는 처음 목록). */
  search: (query: string, signal: AbortSignal) => Promise<ComboOption[]>;
  messages: { loading: string; empty: string; failed: string; count: (count: number) => string };
  disabled?: boolean;
};

/**
 * 글자를 쳐서 목록을 거르고 하나를 고르는 입력(DS Combobox, WAI-ARIA APG editable combobox with list autocomplete).
 * 초점은 늘 입력에 있고 선택지는 aria-activedescendant로 가리킨다. 선택은 체크 아이콘과 굵기로도 알린다(면 색만으로 알리지 않는다).
 */
export function Combobox({ label, value, onChange, search, messages, disabled = false }: Props) {
  const id = useId();
  const listId = `${id}-list`;
  const [text, setText] = useState(value?.label ?? "");
  const [open, setOpen] = useState(false);
  const [options, setOptions] = useState<ComboOption[]>([]);
  const [state, setState] = useState<"idle" | "loading" | "ready" | "failed">("idle");
  const [active, setActive] = useState(-1);
  const searchRef = useRef(search);
  searchRef.current = search;

  // 부모가 값을 바꾸면(선택, 비움) 입력 글자도 맞춘다.
  useEffect(() => {
    if (value) setText(value.label);
  }, [value]);

  // 목록을 연 동안 입력이 바뀔 때마다 다시 읽는다. 앞 요청은 취소한다.
  useEffect(() => {
    if (!open) return;
    const controller = new AbortController();
    setState("loading");
    searchRef.current(value && text === value.label ? "" : text, controller.signal).then(
      (found) => {
        if (controller.signal.aborted) return;
        setOptions(found);
        setState("ready");
        setActive(-1);
      },
      () => {
        if (!controller.signal.aborted) setState("failed");
      },
    );
    return () => controller.abort();
  }, [open, text, value]);

  function choose(option: ComboOption) {
    setText(option.label);
    onChange(option);
    setOpen(false);
    setActive(-1);
  }

  function onKeyDown(event: KeyboardEvent<HTMLInputElement>) {
    if (event.key === "ArrowDown") {
      event.preventDefault();
      if (!open) {
        setOpen(true);
        if (!event.altKey) setActive(0);
        return;
      }
      if (!event.altKey && options.length > 0) setActive((index) => Math.min(index + 1, options.length - 1));
    } else if (event.key === "ArrowUp") {
      if (!open) return;
      event.preventDefault();
      setActive((index) => Math.max(index - 1, 0));
    } else if (event.key === "Enter") {
      if (!open) return;
      event.preventDefault(); // 폼을 제출하지 않는다.
      if (active >= 0 && options[active]) choose(options[active]);
    } else if (event.key === "Escape") {
      if (open) {
        event.preventDefault();
        event.stopPropagation();
        setOpen(false);
      } else if (text !== "") {
        setText("");
        onChange(null);
      }
    }
  }

  const activeId = open && active >= 0 && options[active] ? `${id}-option-${active}` : undefined;
  const message = state === "loading" ? messages.loading : state === "failed" ? messages.failed : state === "ready" && options.length === 0 ? messages.empty : null;

  return (
    <div className="relative flex flex-col gap-1.5">
      <label htmlFor={id} className="text-label text-text">
        {label}
      </label>
      <div className="relative">
        <input
          id={id}
          role="combobox"
          type="text"
          autoComplete="off"
          aria-expanded={open}
          aria-controls={listId}
          aria-autocomplete="list"
          aria-activedescendant={activeId}
          disabled={disabled}
          value={text}
          onChange={(event) => {
            setText(event.target.value);
            if (value) onChange(null);
            setOpen(true);
          }}
          onClick={() => setOpen(true)}
          onKeyDown={onKeyDown}
          onBlur={() => setOpen(false)}
          className="h-touch-target w-full rounded-lg border border-border-control bg-surface pr-10 pl-space-md font-sans text-body text-text"
        />
        <span className="pointer-events-none absolute inset-y-0 right-space-md flex items-center text-text-secondary">
          <Icon name="chevron-down" className={open ? "rotate-180" : ""} />
        </span>
      </div>
      <div
        hidden={!open}
        className="absolute top-full left-0 z-20 mt-1 w-full rounded-md border border-border-control bg-surface shadow-raised"
        // 목록을 눌러도 입력이 포커스를 잃어 닫히지 않게 한다.
        onMouseDown={(event) => event.preventDefault()}
      >
        {message ? (
          <p role="status" className="m-0 flex items-center gap-space-sm p-space-md text-body text-text-secondary">
            {state === "loading" ? <Icon name="loader-circle" spin /> : null}
            {message}
          </p>
        ) : null}
        <ul id={listId} role="listbox" aria-label={label} className="m-0 max-h-[236px] list-none overflow-y-auto p-0">
          {options.map((option, index) => {
            const selected = value?.id === option.id;
            return (
              <li
                key={option.id}
                id={`${id}-option-${index}`}
                role="option"
                aria-selected={selected}
                onClick={() => choose(option)}
                className={cn(
                  "flex min-h-touch-target cursor-pointer items-center justify-between gap-space-sm px-space-md text-body text-text",
                  selected && "font-semibold",
                  (selected || index === active) && "bg-surface-muted",
                  index === active && "outline-2 -outline-offset-2 outline-focus",
                )}
              >
                <span>{option.label}</span>
                {selected ? <Icon name="check" /> : null}
              </li>
            );
          })}
        </ul>
      </div>
      <span role="status" className="sr-only">
        {open && state === "ready" && options.length > 0 ? messages.count(options.length) : ""}
      </span>
    </div>
  );
}
