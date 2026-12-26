import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";

import { askThePhone, EXACT_ENOUGH_M, mapHref, placeOf } from "./place";

type Took = (position: { coords: { latitude: number; longitude: number; accuracy: number } }) => void;
/** A phone that answers when it is told to. */
function phone() {
  const cleared: number[] = [];
  let took: Took = () => undefined;
  let refused: (error: { code: number }) => void = () => undefined;
  return {
    cleared,
    says: (accuracy: number, latitude = 9.01234567, longitude = 38.76543219) => took({ coords: { latitude, longitude, accuracy } }),
    refuses: (code: number) => refused({ code }),
    is: { watchPosition: (one: Took, two: typeof refused) => { took = one; refused = two; return 7; }, clearWatch: (id: number) => cleared.push(id) } as unknown as Geolocation,
  };
}

const on = () => new AbortController().signal;

describe("the place where the phone is (D-164)", () => {
  beforeEach(() => vi.useFakeTimers());
  afterEach(() => vi.useRealTimers());

  it("is taken once it is exact enough, and the phone is not asked any longer", async () => {
    const one = phone();
    const answer = askThePhone(on(), one.is);
    one.says(EXACT_ENOUGH_M + 1);
    one.says(EXACT_ENOUGH_M, 9.01234567, 38.76543219);
    one.says(3, 1, 1);
    expect(await answer).toEqual({ latitude: 9.012346, longitude: 38.765432 });
    expect(one.cleared).toEqual([7]);
  });
  it("is not taken when the phone knows only the part of the town", async () => {
    const one = phone();
    const answer = askThePhone(on(), one.is);
    one.says(2_000);
    vi.advanceTimersByTime(20_000);
    expect(await answer).toBe("inexact");
    expect(one.cleared).toEqual([7]);
  });
  it("is not there when the phone may not or cannot say it", async () => {
    const forbidden = phone();
    const no = askThePhone(on(), forbidden.is);
    forbidden.refuses(1);
    expect(await no).toBe("failed");
    const lost = phone();
    const later = askThePhone(on(), lost.is);
    lost.refuses(2); // not now: it may still come
    lost.says(20);
    expect(await later).toEqual({ latitude: 9.012346, longitude: 38.765432 });
    const silent = askThePhone(on(), phone().is);
    vi.advanceTimersByTime(89_000);
    vi.advanceTimersByTime(1_000);
    expect(await silent).toBe("failed");
    expect(await askThePhone(on(), null as unknown as Geolocation)).toBe("failed");
  });
  it("has its time after its owner has read the question, and not before", async () => {
    const one = phone();
    const answer = askThePhone(on(), one.is);
    vi.advanceTimersByTime(60_000); // the question stands there
    one.says(900);
    vi.advanceTimersByTime(19_000);
    one.says(10);
    expect(await answer).toEqual({ latitude: 9.012346, longitude: 38.765432 });
    const late = phone();
    const none = askThePhone(on(), late.is);
    late.refuses(2); // switched off: the twenty seconds begin
    late.refuses(3); // by its own count, which leaves the question out
    expect(await none).toBe("failed");
    const off = phone();
    const never = askThePhone(on(), off.is);
    off.refuses(2);
    vi.advanceTimersByTime(20_000);
    expect(await never).toBe("failed");
  });
  it("is not looked for any more once somebody goes on without it", async () => {
    const one = phone();
    const goOn = new AbortController();
    const answer = askThePhone(goOn.signal, one.is);
    goOn.abort();
    one.says(5);
    expect(await answer).toBe("stopped");
    expect(one.cleared).toEqual([7]);
  });
  it("is read from an address only when it is whole", () => {
    expect(placeOf({ latitude: 0, longitude: 38 })).toEqual({ latitude: 0, longitude: 38 });
    for (const none of [null, undefined, {}, { latitude: null, longitude: null }, { latitude: 9 }]) expect(placeOf(none)).toBeUndefined();
  });
  it("opens in the phone's own map, and the name in it is words alone", () => {
    const place = { latitude: 9.5, longitude: 38.25 };
    expect(mapHref(place, "Mozilla/5.0 (Linux; Android 14; Pixel 7)", "x")).toBe("geo:9.5,38.25?q=9.5,38.25");
    for (const apple of ["iPhone; CPU iPhone OS 18_0", "iPad; CPU OS 17", "Macintosh; Intel Mac OS X"]) expect(mapHref(place, `Mozilla/5.0 (${apple})`, "የሚደርስበት ቦታ")).toBe(`https://maps.apple.com/?ll=9.5,38.25&q=${encodeURIComponent("የሚደርስበት ቦታ")}`);
    expect(mapHref(place, "", "x")).toBe("https://www.openstreetmap.org/?mlat=9.5&mlon=38.25#map=18/9.5/38.25");
  });
});
