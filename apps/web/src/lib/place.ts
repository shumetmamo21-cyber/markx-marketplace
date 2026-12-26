// The point on the map that goes with an address (D-164). The phone is asked for it only after a
// press, and nobody types or reads its numbers.

export type Place = { latitude: number; longitude: number };

/** PROVISIONAL (P-164-1): how far off, in metres, a point may be by the phone's own word. A phone
 * that is asked indoors, or that gives only the part of the town, may be two kilometres off: a
 * wrong point sends the rider to a wrong door, and no point does not. */
export const EXACT_ENOUGH_M = 150;
/** So long the phone may look for a better answer. */
const PATIENCE_MS = 20_000;

/** Where the phone is now, or why there is no point: it gave none, or not exactly enough. The
 * first answer is often a rough one, so it is asked until one is good enough or the time is over. */
export function askThePhone(phone: Geolocation | undefined = navigator.geolocation): Promise<Place | "failed" | "inexact"> {
  return new Promise((answer) => {
    if (!phone) return answer("failed");
    let rough = false;
    const watch: { id?: number } = {};
    let over = false;
    const end = (what: Place | "failed" | "inexact") => {
      if (over) return;
      over = true;
      clearTimeout(late);
      if (watch.id !== undefined) phone.clearWatch(watch.id);
      answer(what);
    };
    const late = setTimeout(() => end(rough ? "inexact" : "failed"), PATIENCE_MS);
    watch.id = phone.watchPosition(
      ({ coords }) => {
        if (!(coords.accuracy <= EXACT_ENOUGH_M)) {
          rough = true;
          return;
        }
        end({ latitude: Number(coords.latitude.toFixed(6)), longitude: Number(coords.longitude.toFixed(6)) });
      },
      // Not allowed: asking on is of no use. Anything else may still come right.
      (error) => {
        if (error.code === 1) end("failed");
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
