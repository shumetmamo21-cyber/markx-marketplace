import { NextResponse, type NextRequest } from "next/server";

import { DEFAULT_LOCALE, isLocale } from "@/lib/i18n";
import { type MyPlace, placeCookie, readPlace } from "@/lib/my-place";
import { asMine } from "@/lib/places";
import { safeNext } from "@/lib/safe-next";

/** Remembers in this browser where the goods should go (D-180), and leads back. A plain form sends it,
 * so it works without a script. Another site's form changes nothing. */
export async function POST(request: NextRequest, { params }: { params: Promise<{ lang: string }> }) {
  const { lang: asked } = await params;
  const lang = isLocale(asked) ? asked : DEFAULT_LOCALE;
  const form = await request.formData();
  const text = (name: string) => String(form.get(name) ?? "");
  const next = safeNext(text("next"), `/${lang}`);
  const from = request.headers.get("sec-fetch-site");
  let place: MyPlace | null = readPlace(text("to"));
  const typed = text("typed").trim().slice(0, 80);
  let lead = next;
  if (place && (typed || place.zone.startsWith("other_"))) {
    // A town that is not on the list has the name that was typed; without one it is not chosen yet.
    if (typed.length < 2) lead = `/${lang}/deliver-to?other=1&next=${encodeURIComponent(next)}`;
    place = typed.length < 2 ? null : asMine({ zone: place.zone, area_id: place.area, name_en: place.en, name_am: place.am }, typed);
  }
  // The address of the answer is this site's own, whatever stands before it (a proxy).
  const answer = new NextResponse(null, { status: 303, headers: { Location: lead, "Cache-Control": "no-store" } });
  const ours = from === null || from === "same-origin" || from === "none";
  const secure = (request.headers.get("x-forwarded-proto") ?? request.nextUrl.protocol).startsWith("https");
  if (ours && (place || text("forget") === "1")) answer.headers.append("Set-Cookie", placeCookie(place, secure));
  return answer;
}
