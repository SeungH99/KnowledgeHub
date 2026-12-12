import {
  Check,
  ChevronDown,
  ChevronLeft,
  ChevronRight,
  ChevronsUpDown,
  CircleCheck,
  CircleX,
  Clock,
  Ellipsis,
  ExternalLink,
  File,
  FileCode,
  FilePenLine,
  FileSpreadsheet,
  FileText,
  FileType,
  Files,
  Folder,
  FolderOpen,
  Info,
  LoaderCircle,
  LogOut,
  Menu,
  MessageSquare,
  PanelLeft,
  PanelLeftClose,
  PencilLine,
  Plus,
  Presentation,
  RotateCw,
  Sheet,
  ShieldCheck,
  SquarePen,
  Trash2,
  TriangleAlert,
  Upload,
  X,
  type LucideIcon,
} from "lucide-react";
import { cn } from "@/lib/utils";

// DS Icon 카드 "이름 대응" 표의 Lucide 이름만 둔다(DR30, DR45). 새 아이콘은 먼저 DS 표에 자리를 더한다.
const ICONS = {
  "message-square": MessageSquare,
  files: Files,
  "shield-check": ShieldCheck,
  "square-pen": SquarePen,
  upload: Upload,
  "file-text": FileText,
  "rotate-cw": RotateCw,
  x: X,
  "chevron-left": ChevronLeft,
  "chevron-right": ChevronRight,
  "trash-2": Trash2,
  menu: Menu,
  "panel-left": PanelLeft,
  "chevrons-up-down": ChevronsUpDown,
  "log-out": LogOut,
  "external-link": ExternalLink,
  check: Check,
  "circle-check": CircleCheck,
  clock: Clock,
  "loader-circle": LoaderCircle,
  "circle-x": CircleX,
  "triangle-alert": TriangleAlert,
  info: Info,
  "file-type": FileType,
  "file-pen-line": FilePenLine,
  file: File,
  "file-code": FileCode,
  "file-spreadsheet": FileSpreadsheet,
  sheet: Sheet,
  presentation: Presentation,
  folder: Folder,
  "folder-open": FolderOpen,
  "chevron-down": ChevronDown,
  "panel-left-close": PanelLeftClose,
  "pencil-line": PencilLine,
  plus: Plus,
  ellipsis: Ellipsis,
} satisfies Record<string, LucideIcon>;

export type IconName = keyof typeof ICONS;
export const ICON_NAMES = Object.keys(ICONS) as IconName[];

export type IconProps = {
  name: IconName;
  /** 기본 16px. 큰 자리(띠 경고, 안내)만 lg(20px). */
  size?: "md" | "lg";
  /** loader-circle 회전 800ms linear. 동작 줄이기에서는 돌지 않고 멈춘 호로 남는다. */
  spin?: boolean;
  className?: string;
};

/** 장식 아이콘: 글자와 함께 있으면 스크린리더가 읽지 않는다. 아이콘만 있는 버튼은 버튼에 aria-label을 단다. */
export function Icon({ name, size = "md", spin = false, className }: IconProps) {
  const Component = ICONS[name];
  return (
    <Component
      size={size === "lg" ? 20 : 16}
      strokeWidth={1.5}
      aria-hidden="true"
      focusable="false"
      className={cn("shrink-0", spin && "motion-safe:animate-spin", className)}
    />
  );
}

// DR45: 형식은 아이콘 모양과 이름의 확장자로 알리고 색으로 나누지 않는다. 키는 백엔드 형식 레지스트리 이름(library/formats/registry.py)이다.
const FORMAT_ICONS = {
  pdf: "file-text",
  docx: "file-type",
  md: "file-pen-line",
  txt: "file",
  html: "file-code",
  xlsx: "file-spreadsheet",
  csv: "sheet",
  pptx: "presentation",
  folder: "folder",
  "folder-open": "folder-open",
} as const satisfies Record<string, IconName>;

export type FormatIconKey = keyof typeof FORMAT_ICONS;
export const FORMAT_ICON_NAMES = Object.keys(FORMAT_ICONS) as FormatIconKey[];

export function FormatIcon({ format, className }: { format: FormatIconKey; className?: string }) {
  return <Icon name={FORMAT_ICONS[format]} className={className} />;
}
