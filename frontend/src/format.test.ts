import { describe, expect, it } from "vitest";
import { money, overUnder, pct, signedMoney, times } from "./format";

describe("format", () => {
  it("formats money with a real minus sign", () => {
    expect(money(12345.6)).toBe("$12,346");
    expect(money(-900)).toBe("−$900");
    expect(money(-0.2)).toBe("$0");
    expect(money(null)).toBe("–");
  });
  it("signs changes", () => {
    expect(signedMoney(1200)).toBe("+$1,200");
    expect(signedMoney(-1200)).toBe("−$1,200");
    expect(signedMoney(0)).toBe("$0");
  });
  it("formats shares and ratios", () => {
    expect(pct(0.224)).toBe("22%");
    expect(pct(-0.031, 1)).toBe("−3.1%");
    expect(pct(undefined)).toBe("–");
    expect(times(1.3)).toBe("1.30×");
  });
  it("describes a ratio against the estimate", () => {
    expect(overUnder(1.3)).toBe("30% over");
    expect(overUnder(0.9)).toBe("10% under");
    expect(overUnder(1.001)).toBe("on estimate");
  });
});
