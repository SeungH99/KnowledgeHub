"use client";

import { createContext, useContext } from "react";

/**
 * 출처 패널이 답에 알려 주는 것: 지금 열린 출처와 "확인 불가"로 바뀐 출처(화면정의서 KH-S06 "권한 또는 버전 변경", DR9).
 * 열린 출처의 번호 표식은 눌린 모양이 되고, 확인 불가 출처의 번호 표식과 출처 목록 항목은 문서명을 지우고 "확인 불가"로 바뀐다.
 * 같은 대화의 이전 답도 같은 규칙이다(키는 턴 ID와 인용 ID).
 */
export type SourceStatus = {
  isActive: (turnId: string | null, citationId: string) => boolean;
  isUnavailable: (turnId: string | null, citationId: string) => boolean;
};

const NONE: SourceStatus = { isActive: () => false, isUnavailable: () => false };

export const SourceStatusContext = createContext<SourceStatus>(NONE);
export const useSourceStatus = () => useContext(SourceStatusContext);
