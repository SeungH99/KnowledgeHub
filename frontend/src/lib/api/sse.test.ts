import { describe, expect, it } from "vitest";
import { createSseParser, type SseEvent } from "./sse";

const encode = (text: string) => new TextEncoder().encode(text);

function parse(...chunks: Uint8Array[]): SseEvent[] {
  const events: SseEvent[] = [];
  const parser = createSseParser((event) => events.push(event));
  for (const chunk of chunks) parser.push(chunk);
  parser.finish();
  return events;
}

// WHATWG HTML Living Standard 9.2 "Server-sent events" 해석 규칙(https://html.spec.whatwg.org/multipage/server-sent-events.html#event-stream-interpretation).
describe("createSseParser (text/event-stream 해석)", () => {
  it("dispatches one event named by `event:` with its `data:` on the blank line", () => {
    expect(parse(encode('event: turn\ndata: {"a":1}\n\n'))).toEqual([{ event: "turn", data: '{"a":1}', id: null }]);
  });

  it("names an event without `event:` 'message'", () => {
    expect(parse(encode("data: hi\n\n"))).toEqual([{ event: "message", data: "hi", id: null }]);
  });

  it("joins several data lines with a newline", () => {
    expect(parse(encode("event: x\ndata: 첫째 줄\ndata: 둘째 줄\n\n"))[0].data).toBe("첫째 줄\n둘째 줄");
  });

  it("understands CRLF and bare CR line endings", () => {
    expect(parse(encode("event: a\r\ndata: 1\r\n\r\nevent: b\rdata: 2\r\r"))).toEqual([
      { event: "a", data: "1", id: null },
      { event: "b", data: "2", id: null },
    ]);
  });

  it("treats a CRLF split across two chunks as one line ending, not two", () => {
    // 가운데 줄 끝 \r\n이 두 조각에 걸쳐도 빈 줄로 읽히면 안 된다(이벤트가 둘로 쪼개진다).
    const events = parse(encode("event: a\r"), encode("\ndata: 1\r\n\r\n"));
    expect(events).toEqual([{ event: "a", data: "1", id: null }]);
  });

  it("reassembles a line split in the middle and an event split across many chunks", () => {
    const whole = encode('event: result\ndata: {"status":"answered"}\n\n');
    const events = parse(...Array.from(whole, (byte) => Uint8Array.of(byte)));
    expect(events).toEqual([{ event: "result", data: '{"status":"answered"}', id: null }]);
  });

  it("decodes a Korean character whose UTF-8 bytes are split between chunks", () => {
    const whole = encode("event: stage\ndata: 근거 검색\n\n");
    // '근'(3바이트)의 가운데에서 자른다.
    const at = whole.indexOf(0xea) + 1;
    expect(parse(whole.slice(0, at), whole.slice(at))[0].data).toBe("근거 검색");
  });

  it("ignores comment lines (heartbeat) and dispatches nothing for them", () => {
    expect(parse(encode(": heartbeat\n\n"))).toEqual([]);
    expect(parse(encode(": heartbeat\nevent: a\ndata: 1\n\n"))).toEqual([{ event: "a", data: "1", id: null }]);
  });

  it("strips exactly one leading space after the colon and keeps the rest", () => {
    expect(parse(encode("data:  두 칸\n\n"))[0].data).toBe(" 두 칸");
    expect(parse(encode("data:없음\n\n"))[0].data).toBe("없음");
  });

  it("treats a line without a colon as a field name with an empty value", () => {
    expect(parse(encode("data\ndata: x\n\n"))[0].data).toBe("\nx");
  });

  it("keeps the last event id, and does not reset it between events", () => {
    expect(parse(encode("id: 7\ndata: a\n\ndata: b\n\n"))).toEqual([
      { event: "message", data: "a", id: "7" },
      { event: "message", data: "b", id: "7" },
    ]);
  });

  it("resets the event name after each dispatch", () => {
    expect(parse(encode("event: a\ndata: 1\n\ndata: 2\n\n")).map((event) => event.event)).toEqual(["a", "message"]);
  });

  it("does not dispatch an event with no data", () => {
    expect(parse(encode("event: a\n\ndata: x\n\n"))).toEqual([{ event: "message", data: "x", id: null }]);
  });

  it("skips a leading byte order mark", () => {
    expect(parse(Uint8Array.of(0xef, 0xbb, 0xbf), encode("data: x\n\n"))).toEqual([{ event: "message", data: "x", id: null }]);
  });

  it("discards an event that was never ended by a blank line when the stream closes", () => {
    expect(parse(encode("event: result\ndata: {}\n"))).toEqual([]);
  });

  it("ignores unknown fields such as retry", () => {
    expect(parse(encode("retry: 3000\nfoo: bar\ndata: x\n\n"))).toEqual([{ event: "message", data: "x", id: null }]);
  });
});
