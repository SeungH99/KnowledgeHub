import { describe, expect, it } from "vitest";
import { jamoOfKey, toJamo } from "./hangul";

describe("toJamo", () => {
  it("splits syllables into the jamo a two-set keyboard types, compound vowels and final consonants into their parts", () => {
    expect(toJamo("구")).toBe("ㄱㅜ");
    expect(toJamo("규정")).toBe("ㄱㅠㅈㅓㅇ");
    expect(toJamo("화")).toBe("ㅎㅗㅏ");
    expect(toJamo("값")).toBe("ㄱㅏㅂㅅ");
    expect(toJamo("읽")).toBe("ㅇㅣㄹㄱ");
  });
  it("lower-cases Latin letters and keeps digits and spaces", () => {
    expect(toJamo("2026 Zeta")).toBe("2026 zeta");
  });
  it("keeps a lone compatibility jamo as it is", () => {
    expect(toJamo("ㄱ")).toBe("ㄱ");
  });
});

describe("jamoOfKey", () => {
  it("maps the physical keys of a Korean two-set layout, shift for the double consonants", () => {
    expect(jamoOfKey("KeyR", false)).toBe("ㄱ");
    expect(jamoOfKey("KeyN", false)).toBe("ㅜ");
    expect(jamoOfKey("KeyR", true)).toBe("ㄲ");
    expect(jamoOfKey("KeyO", true)).toBe("ㅒ");
  });
  it("knows nothing about keys that are not letters", () => {
    expect(jamoOfKey("Digit1", false)).toBeNull();
    expect(jamoOfKey("Enter", false)).toBeNull();
  });
});
