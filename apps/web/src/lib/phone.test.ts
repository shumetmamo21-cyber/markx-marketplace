import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";

import { describe, expect, it } from "vitest";

import { looksLikeMobile, MOBILE, refusedNumber } from "./phone";

describe("a mobile number, before the API has seen it", () => {
  it("is read in the ways the API reads one", () => {
    const api = readFileSync(fileURLToPath(new URL("../../../api/markx/core/phone.py", import.meta.url)), "utf8");
    expect(/_NATIONAL = re\.compile\(r"(.+)"\)/.exec(api)?.[1]).toBe(MOBILE.source);
  });
  it("has the shape of one, however it is spaced", () => {
    for (const typed of ["0911234567", " 0911 234 567 ", "+251 91 123 4567", "00251911234567", "251-911-234567", "0711234567", "911234567", "(0911) 23.45.67", "٠٩١١٢٣٤٥٦٧"]) {
      expect(looksLikeMobile(typed), typed).toBe(true);
    }
  });
  it("is not one while it is half typed, or is something else", () => {
    for (const typed of ["", "12", "091123456", "09112345678", "0111234567", "+44 911234567", "abc", "0911 234 56x", "٠٩١١"]) {
      expect(looksLikeMobile(typed), typed).toBe(false);
    }
  });
  it("is named as the reason when it is too short for the API to have read it, and only then", () => {
    expect(refusedNumber("validation_failed", "12")).toBe("phone_invalid");
    expect(refusedNumber("validation_failed", "0911 234 567")).toBe("validation_failed");
    expect(refusedNumber("out_of_stock", "12")).toBe("out_of_stock");
  });
});
