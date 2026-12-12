import { describe, expect, it } from "vitest";
import type { AskTurn } from "@/components/ask/ask-model";
import type { QueryResult } from "@/lib/api/queries";
import { parseSourceParam, resolveSource, sourceParam } from "./source-model";

const cit = (id: string, title: string, label: string) => ({
  id,
  chunk_id: `k-${id}`,
  document: { id: `d-${id}`, title },
  version: { id: `v-${id}`, version_no: 1 },
  locator: {},
  location_label: label,
  paragraphs: [{ block_index: 0, text: "근거" }],
  file_url: "/f",
});
const RESULT: QueryResult = {
  query_id: "q",
  status: "answered",
  reason: "GENERATED",
  message: null,
  answer: {
    blocks: [
      { text: "첫 문장입니다.", citation_ids: ["c2"] },
      { text: "둘째 문장입니다.", citation_ids: ["c1", "c2"] },
    ],
  },
  citations: [cit("c1", "구매 승인 절차", "2쪽"), cit("c2", "견적 비교", "3쪽")],
  evidence: [],
};
const turn = (turnId: string | null, body: AskTurn["body"]): AskTurn => ({ key: turnId ?? "local", turnId, question: "q", scope: { kind: "none" }, resend: { question: "q" }, scopeFolderId: null, body });
const TURNS = [turn("t1", { kind: "done", result: RESULT, live: false }), turn("t2", { kind: "hidden" })];

describe("패널 주소 값 (화면정의서 DR21, eng 3회차 D22: ?source={turnId}.{citationId})", () => {
  it("joins and splits at the first dot", () => {
    expect(sourceParam("t1", "c1")).toBe("t1.c1");
    expect(parseSourceParam("t1.c1")).toEqual({ turnId: "t1", citationId: "c1" });
    expect(parseSourceParam("t1.c.1")).toEqual({ turnId: "t1", citationId: "c.1" });
  });

  it("rejects values of the wrong shape", () => {
    for (const bad of [null, "", "t1", ".c1", "t1.", "a b.c1"]) expect(parseSourceParam(bad)).toBeNull();
  });
});

describe("resolveSource", () => {
  it("finds the turn, the citation, its number in the answer order and the sentence it supports", () => {
    const found = resolveSource(TURNS, "t1.c1");
    expect(found?.number).toBe(2); // c2가 첫 블록에 먼저 나와 1번이다
    expect(found?.sentence).toBe("둘째 문장입니다.");
    expect(found?.total).toBe(2);
    expect(found?.citation.id).toBe("c1");
  });

  it("orders the sources by number so previous and next follow the answer", () => {
    const found = resolveSource(TURNS, "t1.c2");
    expect(found?.number).toBe(1);
    expect(found?.sentence).toBe("첫 문장입니다.");
    expect(found?.ordered.map((item) => item.id)).toEqual(["c2", "c1"]);
    expect(found?.previous).toBeNull();
    expect(found?.next?.id).toBe("c1");
  });

  it("is null when the turn is missing, hidden, not answered or the citation is not in it", () => {
    expect(resolveSource(TURNS, "nope.c1")).toBeNull();
    expect(resolveSource(TURNS, "t2.c1")).toBeNull();
    expect(resolveSource(TURNS, "t1.c9")).toBeNull();
    expect(resolveSource([turn("t3", { kind: "working" })], "t3.c1")).toBeNull();
    const evidence: QueryResult = { ...RESULT, status: "evidence_only", answer: null, citations: [], evidence: RESULT.citations };
    expect(resolveSource([turn("t4", { kind: "done", result: evidence, live: true })], "t4.c1")).toBeNull();
    expect(resolveSource(TURNS, null)).toBeNull();
  });

  it("falls back to an empty sentence when no block names the citation", () => {
    const lonely: QueryResult = { ...RESULT, answer: { blocks: [{ text: "문장", citation_ids: ["c1"] }] } };
    expect(resolveSource([turn("t5", { kind: "done", result: lonely, live: false })], "t5.c2")?.sentence).toBe("");
  });
});
