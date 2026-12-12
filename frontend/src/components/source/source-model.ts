import { citationNumbers, type AskTurn } from "@/components/ask/ask-model";
import type { CitationItem } from "@/lib/api/queries";

// 출처 패널(KH-S06)의 화면 모델. 패널이 무엇을 보이는지는 주소의 `source`(턴 ID와 인용 ID)와 화면이 가진 대화로 정한다.
// 서버가 인용을 다시 판정하므로(`GET chunks/`) 주소를 바꿔도 권한 밖 근거는 열리지 않는다. 여기는 "어느 인용인가"만 푼다.

export const SOURCE_PARAM = "source";

/** 한 인용의 이름: 턴 ID와 인용 ID(인용 ID는 답마다 c1, c2...라 턴 없이는 겹친다). 턴 ID는 UUID라 점이 없다. */
export const sourceParam = (turnId: string, citationId: string) => `${turnId}.${citationId}`;

export function parseSourceParam(value: string | null | undefined): { turnId: string; citationId: string } | null {
  if (!value || /\s/.test(value)) return null;
  const dot = value.indexOf(".");
  if (dot <= 0 || dot === value.length - 1) return null;
  return { turnId: value.slice(0, dot), citationId: value.slice(dot + 1) };
}

export type ResolvedSource = {
  turn: AskTurn;
  turnId: string;
  citation: CitationItem;
  /** 답 안 번호(1부터). */
  number: number;
  /** 이 답의 인용을 번호 순으로. */
  ordered: CitationItem[];
  total: number;
  previous: CitationItem | null;
  next: CitationItem | null;
  /** 이 인용이 받치는 답의 첫 블록 글(화면이 이미 가진 글). 없으면 빈 글. */
  sentence: string;
};

/** 주소의 값을 대화에서 푼다. 턴이 없거나, 답변이 없거나(작성 중·실패·가려짐), 인용이 아니면 null(패널을 열지 않고 쿼리만 지운다). */
export function resolveSource(turns: readonly AskTurn[], value: string | null | undefined): ResolvedSource | null {
  const parsed = parseSourceParam(value);
  if (!parsed) return null;
  const turn = turns.find((item) => item.turnId === parsed.turnId);
  if (!turn || turn.body.kind !== "done") return null;
  const result = turn.body.result;
  if (result.status !== "answered") return null;
  const citation = result.citations.find((item) => item.id === parsed.citationId);
  if (!citation) return null;
  const numbers = citationNumbers(result);
  const ordered = result.citations.slice().sort((a, b) => numbers[a.id] - numbers[b.id]);
  const index = ordered.findIndex((item) => item.id === citation.id);
  const block = result.answer?.blocks.find((item) => item.citation_ids.includes(citation.id));
  return {
    turn,
    turnId: parsed.turnId,
    citation,
    number: numbers[citation.id],
    ordered,
    total: ordered.length,
    previous: ordered[index - 1] ?? null,
    next: ordered[index + 1] ?? null,
    sentence: block?.text ?? "",
  };
}
