import type { ChunkBlock } from "@/lib/api/viewer";

// 근거 부분(DR33): 인용된 부분만 형식별로 보인다. 모든 형식의 강조는 `citation-passage` 한 색 면 + 1px `citation-marker` 테두리다(세부 확정 7).
// 위치 종류(locator.kind)로 가른다: page(PDF 쪽)와 heading(문서 절)은 문단, line(텍스트 줄 범위)은 줄 번호와 함께, 그 밖(sheet_range, slide: 2단계 형식)은
// 표·슬라이드 모양이 생기기 전까지 문단으로 보인다(나중에 이 분기에 한 줄씩 더한다).

const PASSAGE = "m-0 flex flex-col gap-space-sm rounded-md border border-citation-marker bg-citation-passage px-4 py-3.5 text-body text-text";

function lineStart(block: ChunkBlock): number | null {
  const start = block.locator.start;
  return typeof start === "number" && Number.isInteger(start) && start >= 1 ? start : null;
}

/** 줄 범위: 인용된 줄만 본문 서체로, 줄 번호만 font-mono 13px(DR44). 텍스트 블록은 줄마다 \n으로 이어져 있어 시작 줄부터 번호를 매긴다. */
function LineRange({ blocks }: { blocks: readonly ChunkBlock[] }) {
  return (
    <blockquote className={PASSAGE}>
      {blocks.map((block) => {
        const start = lineStart(block);
        return (
          <div key={block.block_index} className="flex flex-col">
            {block.text.split("\n").map((line, index) => (
              <div key={index} className="flex gap-space-md">
                <span data-gutter aria-hidden={start === null ? "true" : undefined} className="w-8 shrink-0 text-right font-mono text-code text-text-muted select-none">
                  {start === null ? "" : start + index}
                </span>
                <span className="min-w-0 whitespace-pre-wrap">{line}</span>
              </div>
            ))}
          </div>
        );
      })}
    </blockquote>
  );
}

function Paragraphs({ blocks }: { blocks: readonly ChunkBlock[] }) {
  return (
    <blockquote className={PASSAGE}>
      {blocks.map((block) => (
        <p key={block.block_index} className="m-0 whitespace-pre-wrap">
          {block.text}
        </p>
      ))}
    </blockquote>
  );
}

export function EvidencePart({ blocks, kind }: { blocks: readonly ChunkBlock[]; kind: string }) {
  if (kind === "line") return <LineRange blocks={blocks} />;
  return <Paragraphs blocks={blocks} />;
}
