import { cleanup, configure } from "@testing-library/react";
import { afterEach } from "vitest";

// 시험이 많아져 파일을 나란히 돌리면 jsdom이 느려진다. 비동기 기다림(findBy, waitFor)의 기본 1초가 부하에서 간헐 실패를 냈다.
configure({ asyncUtilTimeout: 4000 });

afterEach(() => cleanup());
