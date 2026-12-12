import type { FolderItem, FormatItem } from "@/lib/api/library";
import { CREATABLE_GRADES, copy } from "./copy";

// 탐색기의 순수 규칙: 정렬(DR54), 이름 검사(API 명세서 3절 폴더·문서 이름). 화면 문구는 copy.ts 한 곳이다.

const collator = new Intl.Collator("ko", { numeric: true, sensitivity: "base" });
export const compareNames = (a: string, b: string) => collator.compare(a, b);

/** 한글 자연 정렬(숫자는 크기순). 서버는 DB 정렬 순으로 주므로 화면이 다시 정렬한다. */
export function sortFolders(folders: readonly FolderItem[]): FolderItem[] {
  return [...folders].sort((a, b) => compareNames(a.name, b.name) || a.id.localeCompare(b.id));
}

export type ListRow = { kind: "folder" | "document"; id: string; name: string; updatedAt: string | null };
export type SortState = { key: "name" | "updated"; direction: "asc" | "desc" };

const time = (value: string | null) => (value ? Date.parse(value) : 0);

/** 폴더가 위, 그 안은 이름 가나다순(DR54). 수정 정렬은 문서에만 걸리고 폴더는 수정 시각이 없어 이름순을 지킨다. 같은 이름은 수정이 최근인 것이 먼저. */
export function sortRows(rows: readonly ListRow[], sort: SortState): ListRow[] {
  const sign = sort.direction === "asc" ? 1 : -1;
  const nameOrder = (direction: number) => (a: ListRow, b: ListRow) =>
    direction * compareNames(a.name, b.name) || time(b.updatedAt) - time(a.updatedAt) || a.id.localeCompare(b.id);
  const byName = nameOrder(sign);
  const folders = rows.filter((row) => row.kind === "folder").sort(sort.key === "name" ? byName : nameOrder(1));
  const documents = rows
    .filter((row) => row.kind === "document")
    .sort(sort.key === "updated" ? (a, b) => sign * (time(a.updatedAt) - time(b.updatedAt)) || byName(a, b) : byName);
  return [...folders, ...documents];
}

export type NameCheck<T = object> = ({ ok: true; value: string } & T) | { ok: false; message: string };

// 서버와 같은 금지 범주: 제어(Cc), 서식(Cf), 줄·문단 구분(Zl, Zp). 조용히 지우지 않고 알린다.
const FORBIDDEN = /[\p{Cc}\p{Cf}\p{Zl}\p{Zp}]/u;
const FOLDER_NAME_MAX = 200;
const TITLE_MAX = 255;

/** 폴더 이름 검사(API 명세서 3절 POST folders/). 공백을 다듬은 값을 돌려준다. */
export function checkFolderName(raw: string): NameCheck {
  const value = raw.trim();
  if (!value) return { ok: false, message: copy.nameEmpty };
  if (value.includes("/")) return { ok: false, message: copy.nameSlash };
  if (FORBIDDEN.test(value)) return { ok: false, message: copy.nameForbidden };
  if ([...value].length > FOLDER_NAME_MAX) return { ok: false, message: copy.nameTooLong };
  return { ok: true, value };
}

/** 새 문서로 만들 수 있는 형식: 형식 표(이 배포에 켜진 것)에서 편집기가 구현된 등급만. */
export function creatableFormats(formats: readonly FormatItem[]): FormatItem[] {
  return formats.filter((item) => CREATABLE_GRADES.includes(item.edit_grade));
}

/** 새 문서 이름 검사. 확장자가 만들 수 있는 형식의 것이어야 하고, 아니면 형식 표의 확장자를 나열해 알린다. */
export function checkDocumentName(raw: string, formats: readonly FormatItem[]): NameCheck<{ format: string }> {
  const value = raw.trim();
  if (!value) return { ok: false, message: copy.nameEmpty };
  if (value.includes("/")) return { ok: false, message: copy.nameSlash };
  if (value.includes("\\") || FORBIDDEN.test(value)) return { ok: false, message: copy.nameForbidden };
  if ([...value].length > TITLE_MAX) return { ok: false, message: copy.nameTooLong };
  const creatable = creatableFormats(formats);
  const dot = value.lastIndexOf(".");
  const extension = dot > 0 ? value.slice(dot).toLowerCase() : "";
  const match = creatable.find((item) => item.extensions.includes(extension));
  if (!match) return { ok: false, message: copy.documentFormat(creatable.flatMap((item) => item.extensions).join(", ")) };
  return { ok: true, value, format: match.format };
}

/** "새 문서.md"처럼 첫 형식의 첫 확장자를 붙인 제안 이름과, 처음 선택해 둘 확장자 앞부분 길이(DR38). */
export function defaultDocumentName(format: FormatItem): { name: string; baseLength: number } {
  const base = copy.defaultDocumentBase;
  return { name: `${base}${format.extensions[0]}`, baseLength: base.length };
}

/** 파일 이름에서 아이콘을 고르는 형식 이름. 모르는 확장자는 null. */
export function formatOfName(name: string, formats: readonly FormatItem[]): FormatItem | null {
  const dot = name.lastIndexOf(".");
  const extension = dot > 0 ? name.slice(dot).toLowerCase() : "";
  return formats.find((item) => item.extensions.includes(extension)) ?? null;
}
