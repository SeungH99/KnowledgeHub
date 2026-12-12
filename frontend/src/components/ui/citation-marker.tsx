import { cn } from "@/lib/utils";

type Props = {
  number: number;
  /** "구매 승인 절차 2쪽". 확인 불가면 없다(문서명을 알리지 않는다, DR9). */
  label?: string;
  active?: boolean;
  unavailable?: boolean;
  /** 눌린 단추를 넘긴다(패널을 닫을 때 포커스를 이 표식으로 돌려주려고). */
  onOpen: (trigger: HTMLButtonElement) => void;
};

/** 답 블록 끝 번호 표식(DS CitationMarker). 보이는 크기는 작게 두고 ::after로 누름 영역을 44px(1280px 이상 32px)로 넓힌다. */
export function CitationMarker({ number, label, active = false, unavailable = false, onOpen }: Props) {
  const name = unavailable ? `출처 ${number}, 확인 불가` : `출처 ${number}, ${label}`;
  return (
    <button
      type="button"
      aria-label={name}
      aria-pressed={unavailable ? undefined : active}
      onClick={(event) => onOpen(event.currentTarget)}
      className={cn(
        "relative cursor-pointer rounded-sm border px-1.5 py-[3px] align-[2px] font-head text-marker",
        "after:absolute after:top-1/2 after:left-1/2 after:h-touch-target after:w-[max(100%,var(--spacing-touch-target))] after:-translate-x-1/2 after:-translate-y-1/2 after:content-['']",
        "xl:after:h-touch-target-dense xl:after:w-[max(100%,var(--spacing-touch-target-dense))]",
        "[&+&]:ml-space-md",
        unavailable
          ? "border-border-control bg-surface font-sans font-medium text-text-muted"
          : active
            ? "border-citation-marker bg-citation-marker text-on-primary"
            : "border-citation-marker-idle-border bg-citation-marker-idle-bg text-citation-marker-idle-text",
      )}
    >
      {unavailable ? "확인 불가" : number}
    </button>
  );
}
