import { useId, type ComponentProps } from "react";
import { cn } from "@/lib/utils";
import { Icon } from "./icon";

export type FieldProps = Omit<ComponentProps<"input">, "id"> & {
  label: string;
  help?: string;
  error?: string;
};

// DS Field 카드: 보이는 라벨 + 입력(44px, border-control, radius-lg) + 도움말 + 오류. placeholder로 라벨을 대신하지 않는다.
export function Field({ label, help, error, required, className, ...props }: FieldProps) {
  const id = useId();
  const helpId = `${id}-help`;
  const errorId = `${id}-error`;
  const describedBy = [props["aria-describedby"], help ? helpId : undefined, error ? errorId : undefined].filter(Boolean).join(" ");

  return (
    <div className="flex flex-col gap-1.5">
      <label htmlFor={id} className="text-label text-text">
        {label}
        {required ? <span className="ml-space-xs font-normal text-text-muted">(필수)</span> : null}
      </label>
      <input
        {...props}
        id={id}
        required={required}
        aria-invalid={error ? true : undefined}
        aria-describedby={describedBy || undefined}
        className={cn(
          "h-touch-target w-full rounded-lg border border-border-control bg-surface px-space-md font-sans text-body text-text",
          "placeholder:text-text-muted aria-invalid:border-danger-text",
          className,
        )}
      />
      {help ? (
        <p id={helpId} className="m-0 text-caption text-text-muted">
          {help}
        </p>
      ) : null}
      {error ? (
        <p id={errorId} role="alert" className="m-0 flex items-center gap-1.5 text-caption text-danger-text">
          <Icon name="triangle-alert" />
          {error}
        </p>
      ) : null}
    </div>
  );
}
