"use client";

import { defaultKeymap, history, historyKeymap } from "@codemirror/commands";
import { Compartment, EditorState } from "@codemirror/state";
import { EditorView, keymap, lineNumbers } from "@codemirror/view";
import { useEffect, useRef } from "react";
import "./editor-font.css";
import { sourceExtensions, type SourceShape } from "./source-text";

// 원문 평문 편집기(KH-S09, DR44): CodeMirror 6, font-mono 13px 줄 간격 1.7, 줄 번호. 저장본은 원문 그대로라 서식도 정화도 없다.
// 줄바꿈(CRLF 등)은 파일의 것을 지킨다(source-text.ts). 읽기 전용은 편집만 막고 포커스·선택·스크롤은 남긴다(화면 읽기 프로그램이 읽을 수 있게).

export type CodeEditorProps = {
  /** 편집 글자(BOM 뗀 것). `docKey`가 바뀔 때만 읽는다. */
  value: string;
  /** 바뀌면 편집기를 새 내용으로 다시 만든다(충돌 뒤 최신 버전 열기). 되돌리기 기록도 비운다. */
  docKey: string | number;
  shape: SourceShape;
  readOnly: boolean;
  /** 접근 이름 "{문서 이름} 원문". */
  label: string;
  /** 사용자의 변경마다 전체 글자를 알린다. 바꿔 끼운 내용은 알리지 않는다. */
  onChange: (text: string) => void;
  onReady?: (view: EditorView) => void;
  /** 처음 만들 때 포커스를 받는다(세부 확정 18). */
  autoFocus?: boolean;
};

const theme = EditorView.theme({
  "&": { height: "100%", fontFamily: "var(--font-mono)", fontSize: "13px", color: "var(--color-text)", backgroundColor: "var(--color-surface)" },
  "&.cm-focused": { outline: "2px solid var(--color-focus)", outlineOffset: "-2px" },
  ".cm-scroller": { fontFamily: "inherit", lineHeight: "1.7", overflow: "auto" },
  ".cm-content": { padding: "12px 14px 12px 8px", caretColor: "var(--color-text)" },
  ".cm-line": { padding: "0" },
  ".cm-gutters": { backgroundColor: "var(--color-background)", color: "var(--color-text-muted)", borderRight: "1px solid var(--color-border)" },
  ".cm-lineNumbers .cm-gutterElement": { padding: "0 8px", minWidth: "2.5em" },
  ".cm-cursor": { borderLeftColor: "var(--color-text)" },
  "&.cm-focused > .cm-scroller > .cm-selectionLayer .cm-selectionBackground, .cm-selectionBackground": { backgroundColor: "var(--color-info-bg)" },
});

export function CodeEditor({ value, docKey, shape, readOnly, label, onChange, onReady, autoFocus = false }: CodeEditorProps) {
  const host = useRef<HTMLDivElement>(null);
  const view = useRef<EditorView | null>(null);
  const mode = useRef(new Compartment());
  const latest = useRef({ value, shape, readOnly, label, onChange, onReady, autoFocus });
  latest.current = { value, shape, readOnly, label, onChange, onReady, autoFocus };

  const modeExtensions = (isReadOnly: boolean, name: string) => [
    EditorState.readOnly.of(isReadOnly),
    EditorView.contentAttributes.of({ "aria-label": name, "aria-multiline": "true", ...(isReadOnly ? { "aria-readonly": "true" } : {}) }),
  ];

  useEffect(() => {
    const { value: initial, shape: initialShape, readOnly: isReadOnly, label: name } = latest.current;
    const state = EditorState.create({
      doc: initial,
      extensions: [
        sourceExtensions(initialShape),
        history(),
        keymap.of([...defaultKeymap, ...historyKeymap]),
        lineNumbers(),
        EditorView.lineWrapping,
        EditorView.editorAttributes.of({ class: "kh-code-editor" }),
        theme,
        mode.current.of(modeExtensions(isReadOnly, name)),
        EditorView.updateListener.of((update) => {
          if (update.docChanged) latest.current.onChange(update.state.sliceDoc(0, update.state.doc.length));
        }),
      ],
    });
    const created = new EditorView({ state, parent: host.current! });
    view.current = created;
    latest.current.onReady?.(created);
    if (latest.current.autoFocus) created.focus();
    return () => {
      created.destroy();
      if (view.current === created) view.current = null;
    };
  }, [docKey]);

  useEffect(() => {
    view.current?.dispatch({ effects: mode.current.reconfigure(modeExtensions(readOnly, label)) });
  }, [readOnly, label, docKey]);

  return <div ref={host} className="h-full min-h-0 min-w-0" />;
}
