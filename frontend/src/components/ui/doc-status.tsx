import { cn } from "@/lib/utils";
import { Icon, type IconName } from "./icon";

export type JobState = "QUEUED" | "RUNNING" | "READY" | "FAILED";

const JOB: Record<JobState, { text: string; icon: IconName; color: string }> = {
  QUEUED: { text: "대기", icon: "clock", color: "text-text-secondary" },
  RUNNING: { text: "처리 중", icon: "loader-circle", color: "text-text-secondary" },
  READY: { text: "완료", icon: "circle-check", color: "text-success" },
  FAILED: { text: "실패", icon: "circle-x", color: "text-danger-text font-medium" },
};

type Props = { kind: "active"; version: number | null } | { kind: "job"; version: number; state: JobState };

/** 문서 버전·작업 상태 두 칸(DS DocStatus, DR13·DR27): 문구와 아이콘을 늘 함께 쓰고 파랑은 쓰지 않는다. */
export function DocStatus(props: Props) {
  if (props.kind === "active") {
    return <span className="inline-flex items-center gap-1.5 text-[14px] whitespace-nowrap text-text-secondary tabular-nums">{props.version === null ? "검색 버전 없음" : `검색 중: v${props.version}`}</span>;
  }
  const job = JOB[props.state];
  return (
    <span className={cn("inline-flex items-center gap-1.5 text-[14px] whitespace-nowrap tabular-nums", job.color)}>
      <Icon name={job.icon} spin={props.state === "RUNNING"} />
      {`새 버전: v${props.version} · ${job.text}`}
    </span>
  );
}
