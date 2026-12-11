import { useId } from "react";
import { cn } from "@/lib/utils";
import { Icon } from "./icon";

export type RadioOption = { value: string; label: string; description?: string };

type Props = {
  legend: string;
  name: string;
  options: RadioOption[];
  value: string | null;
  onChange: (value: string) => void;
  error?: string;
  disabled?: boolean;
};

/** fieldset + legend 라디오 묶음(DS RadioGroup). 선택 표시는 text 색 2px 테두리와 안쪽 점(파랑 아님), 줄 전체가 44px 누름 영역이다. */
export function RadioGroup({ legend, name, options, value, onChange, error, disabled }: Props) {
  const id = useId();
  const errorId = `${id}-error`;
  return (
    <fieldset aria-describedby={error ? errorId : undefined} className="m-0 flex min-w-0 flex-col border-0 p-0">
      <legend className="pb-1.5 text-label text-text">{legend}</legend>
      {error ? (
        <p id={errorId} role="alert" className="m-0 mb-space-xs flex items-center gap-1.5 text-caption text-danger-text">
          <Icon name="triangle-alert" />
          {error}
        </p>
      ) : null}
      {options.map((option, index) => {
        const descriptionId = `${id}-${index}-description`;
        return (
          <label key={option.value} className="flex min-h-touch-target cursor-pointer items-center gap-space-md">
            <input
              type="radio"
              name={name}
              value={option.value}
              checked={value === option.value}
              disabled={disabled}
              aria-invalid={error ? true : undefined}
              aria-describedby={option.description ? descriptionId : undefined}
              onChange={() => onChange(option.value)}
              className={cn(
                "m-0 grid size-5 shrink-0 cursor-pointer appearance-none place-content-center rounded-full border border-border-control bg-surface",
                "before:size-2.5 before:scale-0 before:rounded-full before:bg-text before:content-[''] checked:border-2 checked:border-text checked:before:scale-100",
                "aria-invalid:border-danger-text disabled:cursor-not-allowed disabled:opacity-45",
              )}
            />
            <span className="flex flex-col gap-0.5 py-space-sm">
              <span className="text-body text-text">{option.label}</span>
              {option.description ? (
                <span id={descriptionId} className="text-caption text-text-muted">
                  {option.description}
                </span>
              ) : null}
            </span>
          </label>
        );
      })}
    </fieldset>
  );
}
