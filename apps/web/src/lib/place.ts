// The point on the map that goes with an address (D-164). The phone is asked for it only after a
// press, and nobody types or reads its numbers.

export type Place = { latitude: number; longitude: number };

/** PROVISIONAL (P-164-1): how far off, in metres, a point may be by the phone's own word. A phone
 * that is asked indoors, or that gives only the part of the town, may be two kilometres off: a
 * wrong point sends the rider to a wrong door, and no point does not. */
export const EXACT_ENOUGH_M = 150;
/** So long the phone may go on looking once it has said roughly where it is, or by its own count
 * (which leaves out the time in which its owner reads the question whether it may). */
const PATIENCE_MS = 20_000;
/** And at the most: some phones say nothing at all when they may not. */
const AT_MOST_MS = 90_000;

export type Answer = Place | "failed" | "inexact" | "stopped";

/** Where the phone is now, or why there is no point: it gave none, not exactly enough, or whoever
 * asked goes on without it (`stop`). The first answer is often a rough one, so it is asked until one
 * is good enough or the time is over. */
export function askThePhone(stop: AbortSignal, phone: Geolocation | undefined = navigator.geolocation): Promise<Answer> {
  return new Promise((answer) => {
    if (!phone) return answer("failed");
    const watch: { id?: number } = {};
    let over = false;
    let rough = false;
    const end = (what: Answer) => {
      if (over) return;
      over = true;
      clearTimeout(late);
      if (watch.id !== undefined) phone.clearWatch(watch.id);
      answer(what);
    };
    const tooLate = () => end(rough ? "inexact" : "failed");
    let late = setTimeout(tooLate, AT_MOST_MS);
    // The phone has said something, so its owner has answered the question.
    let began = false;
    const begins = () => {
      if (began || over) return;
      began = true;
      clearTimeout(late);
      late = setTimeout(tooLate, PATIENCE_MS);
    };
    stop.addEventListener("abort", () => end("stopped"), { once: true });
    watch.id = phone.watchPosition(
      ({ coords }) => {
        if (coords.accuracy <= EXACT_ENOUGH_M) return end({ latitude: Number(coords.latitude.toFixed(6)), longitude: Number(coords.longitude.toFixed(6)) });
        rough = true;
        begins();
      },
      // 1: it may not; 3: its time is over. Anything else (2: not now) may still come right.
      ({ code }) => {
        if (code === 1 || (code === 3 && !rough)) end("failed");
        else begins();
      },
      { enableHighAccuracy: true, timeout: PATIENCE_MS, maximumAge: 0 },
    );
    if (over) phone.clearWatch(watch.id);
  });
}

/** The address that opens the phone's own map at a point: on Android whatever map is set up there,
 * on an iPhone, an iPad and a Mac Apple's, elsewhere a page of OpenStreetMap, as for a shop. */
export function mapHref({ latitude, longitude }: Place, agent: string, name: string): string {
  const at = `${latitude},${longitude}`;
  if (/android/i.test(agent)) return `geo:${at}?q=${at}`;
  if (/iphone|ipad|ipod|macintosh/i.test(agent)) return `https://maps.apple.com/?ll=${at}&q=${encodeURIComponent(name)}`;
  return `https://www.openstreetmap.org/?mlat=${latitude}&mlon=${longitude}#map=18/${latitude}/${longitude}`;
}

/** The point of an address as the API gives it out; undefined without one. */
export function placeOf(address: { latitude?: unknown; longitude?: unknown } | null | undefined): Place | undefined {
  const { latitude, longitude } = address ?? {};
  return typeof latitude === "number" && typeof longitude === "number" ? { latitude, longitude } : undefined;
}
