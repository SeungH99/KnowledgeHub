// text/event-stream 해석기(WHATWG HTML 9.2 "Server-sent events", https://html.spec.whatwg.org/multipage/server-sent-events.html#event-stream-interpretation).
// 질의는 POST라 EventSource를 쓸 수 없어 fetch 응답 본문(ReadableStream)을 직접 읽는다(API 명세서 4절). 바이트 조각을 그대로 받는다:
// 줄이 조각 가운데에서 끊겨도, CRLF의 CR과 LF가 서로 다른 조각이어도, UTF-8 한글이 조각 사이에서 잘려도 같은 결과여야 한다.

export type SseEvent = { event: string; data: string; id: string | null };

export type SseParser = {
  push: (chunk: Uint8Array) => void;
  /** 스트림이 닫혔다. 빈 줄로 끝나지 않은 이벤트는 버린다(규격). */
  finish: () => void;
};

export function createSseParser(onEvent: (event: SseEvent) => void): SseParser {
  // stream: true라야 조각 끝에서 잘린 다바이트 문자를 다음 조각과 이어 디코딩한다. BOM은 직접 떼므로 무시하지 않는다.
  const decoder = new TextDecoder("utf-8", { ignoreBOM: true });
  let started = false;
  let line = "";
  let sawCarriageReturn = false;
  let eventName = "";
  let dataLines: string[] = [];
  let lastId: string | null = null;

  function dispatch() {
    const name = eventName || "message";
    const lines = dataLines;
    eventName = "";
    dataLines = [];
    if (lines.length === 0) return;
    onEvent({ event: name, data: lines.join("\n"), id: lastId });
  }

  function endLine() {
    const current = line;
    line = "";
    if (current === "") return dispatch();
    if (current.startsWith(":")) return;
    const colon = current.indexOf(":");
    const field = colon === -1 ? current : current.slice(0, colon);
    let value = colon === -1 ? "" : current.slice(colon + 1);
    if (value.startsWith(" ")) value = value.slice(1);
    if (field === "event") eventName = value;
    else if (field === "data") dataLines.push(value);
    else if (field === "id" && !value.includes("\0")) lastId = value;
    // retry와 모르는 필드는 무시한다.
  }

  return {
    push(chunk) {
      let text = decoder.decode(chunk, { stream: true });
      if (!started && text.length > 0) {
        started = true;
        if (text.startsWith("﻿")) text = text.slice(1);
      }
      for (const char of text) {
        if (sawCarriageReturn) {
          sawCarriageReturn = false;
          // CR LF는 줄 끝 하나다. CR에서 이미 줄을 끝냈으니 이 LF는 삼킨다.
          if (char === "\n") continue;
        }
        if (char === "\r") {
          sawCarriageReturn = true;
          endLine();
        } else if (char === "\n") endLine();
        else line += char;
      }
    },
    finish() {
      decoder.decode();
      line = "";
      eventName = "";
      dataLines = [];
    },
  };
}
