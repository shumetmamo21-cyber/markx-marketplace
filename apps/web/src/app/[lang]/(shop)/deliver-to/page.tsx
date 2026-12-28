import { notFound } from "next/navigation";

import { PlaceFinder } from "@/components/PlaceFinder";
import { serverApi } from "@/lib/api/server";
import { one } from "@/lib/browse";
import { myPlace } from "@/lib/here";
import { fill, isLocale } from "@/lib/i18n";
import { getMessages } from "@/lib/messages";
import { placeName } from "@/lib/my-place";
import { safeNext } from "@/lib/safe-next";
import { titled } from "@/lib/title";
import { LINK } from "@/lib/ui";
import { finderWords } from "@/lib/place-words";

export const generateMetadata = ({ params }: PageProps<"/[lang]/deliver-to">) => titled(params, (t) => t.town.ask);

// Where the goods should go (D-180): said once, and remembered in this browser. The page works
// without a script: then the server looks for what was typed.
export default async function DeliverToPage({ params, searchParams }: PageProps<"/[lang]/deliver-to">) {
  const { lang } = await params;
  if (!isLocale(lang)) notFound();
  const [t, raw, place] = await Promise.all([getMessages(lang), searchParams, myPlace()]);
  const typed = one(raw.q).slice(0, 80);
  const other = one(raw.other) === "1";
  const next = safeNext(one(raw.next), `/${lang}`);
  const first = typed || other ? (await (await serverApi()).GET("/api/v1/delivery/places", {})).data : undefined;
  const w = t.town;
  return (
    <div className="mx-auto max-w-xl space-y-4">
      <h1 className="text-xl font-extrabold md:text-2xl">{w.ask}</h1>
      <p className="text-slate">{w.lead}</p>
      {place ? (
        <form method="post" action={`/${lang}/deliver-to/set`} className="flex flex-wrap items-center justify-between gap-x-3">
          <p className="font-semibold">{fill(w.chosen, { place: placeName(place, lang) })}</p>
          <input type="hidden" name="next" value={next} />
          <button type="submit" name="forget" value="1" className={LINK}>{w.forget}</button>
        </form>
      ) : null}
      <PlaceFinder key={`${typed} ${other}`} lang={lang} t={{ town: finderWords(w) }} next={next} first={first} typed={typed} other={other} />
      {/* With a script the way there stands under what was typed. */}
      {other ? null : <noscript><a href={`/${lang}/deliver-to?other=1&next=${encodeURIComponent(next)}`} className={LINK}>{w.notThere}</a></noscript>}
      {/* The licence of GeoNames asks for this line (D-180). */}
      <p className="text-xs text-slate">{w.sources}</p>
    </div>
  );
}
