// D-211: a page that never comes is opened by the browser itself.
import { afterEach, beforeEach, expect, it, vi } from "vitest";

import { goOn, NOT_COMING_MS } from "./go-on";

const page = { href: "https://shop.example/en/register", assign: vi.fn() };
beforeEach(() => {
  vi.useFakeTimers();
  page.href = "https://shop.example/en/register";
  page.assign.mockClear();
  vi.stubGlobal("location", page);
});
afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

it("opens the next page itself when its answer never comes, and only then", () => {
  const router = { replace: vi.fn(), refresh: vi.fn() };
  goOn(router, "/en/account");
  expect(router.replace).toHaveBeenCalledWith("/en/account");
  expect(router.refresh).toHaveBeenCalledOnce();
  vi.advanceTimersByTime(NOT_COMING_MS - 1);
  expect(page.assign).not.toHaveBeenCalled();
  vi.advanceTimersByTime(1);
  expect(page.assign).toHaveBeenCalledWith("/en/account");
});

it("leaves alone whoever is there, or went somewhere else", () => {
  const router = { replace: vi.fn((to: string) => void (page.href = `https://shop.example${to}`)), refresh: vi.fn() };
  goOn(router, "/en/account");
  vi.advanceTimersByTime(NOT_COMING_MS * 2);
  expect(page.assign).not.toHaveBeenCalled();
});
