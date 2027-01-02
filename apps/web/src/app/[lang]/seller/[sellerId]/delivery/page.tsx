import { notFound } from "next/navigation";

import { Note } from "@/components/Note";
import { DeliveryForm } from "@/components/seller/DeliveryForm";
import { NotAllowed } from "@/components/seller/NotAllowed";
import { SendThemToo } from "@/components/seller/SendThemToo";
import { WhereToPay } from "@/components/seller/WhereToPay";
import { ShopDelivery, whereItStands } from "@/components/ShopDelivery";
import { allowed } from "@/lib/api/found";
import { serverApi } from "@/lib/api/server";
import { fill, isLocale } from "@/lib/i18n";
import { placeName } from "@/lib/my-place";
import { getMessages } from "@/lib/messages";
import { DELIVERY_ERRORS, withErrors } from "@/lib/page-errors";
import { shopRefuses } from "@/lib/session";
import { shopTitled } from "@/lib/title";
import { HEADING } from "@/lib/ui";
import { finderWords, sendTooWords } from "@/lib/place-words";

export const generateMetadata = ({ params }: PageProps<"/[lang]/seller/[sellerId]/delivery">) => shopTitled(params, (t) => t.sending.title);

// Where the shop stands and where it sends (D-180): what its buyers read, and the form for it.
export default async function SellerDeliveryPage({ params }: PageProps<"/[lang]/seller/[sellerId]/delivery">) {
  const { lang, sellerId } = await params;
  if (!isLocale(lang)) notFound();
  const all = await getMessages(lang);
  const t = withErrors(all, DELIVERY_ERRORS);
  // And what the field for a price says by itself (`BirrField`).
  const { amount_unclear, amount_least } = all.apiErrors;
  const refused = await shopRefuses(sellerId, "edit_store");
  if (refused) return <NotAllowed lang={lang} sellerId={sellerId} t={t} why={refused} />;
  const said = allowed(await (await serverApi()).GET("/api/v1/seller/{seller_id}/delivery", { params: { path: { seller_id: sellerId } } }));
  if (!said) return <NotAllowed lang={lang} sellerId={sellerId} t={t} />;
  const writesWhereToPay = !(await shopRefuses(sellerId, "change_payout_account"));
  const w = t.sending;
  return (
    <div className="max-w-2xl space-y-4">
      <header className="space-y-1">
        <h1 className="text-2xl font-extrabold">{w.title}</h1>
        <p className="font-semibold">{fill(w.stands, { town: whereItStands(said, lang, t) })}</p>
        <p className="text-slate">{w.lead}</p>
      </header>
      <Note tone={said.too_dear || said.markx_gone ? "problem" : said.said ? "plain" : "ask"} as="section" aria-labelledby="now" className="space-y-2 text-sm">
        <h2 id="now" className={HEADING}>{w.now}</h2>
        {said.too_dear ? <p className="font-semibold text-clay">{w.tooDear}</p> : null}
        {said.markx_gone ? <p className="font-semibold text-clay">{fill(w.markxGone, { town: placeName({ en: said.town_name_en, am: said.town_name_am }, lang) })}</p> : null}
        <ShopDelivery said={said.buyers} lang={lang} t={t} />
      </Note>
      {writesWhereToPay ? <WhereToPay said={said} base={`/${lang}/seller/${sellerId}`} t={t} /> : null}
      {/* Without a key of what was said: after "Save" the page is read again, and "Saved" has to stay. */}
      <DeliveryForm sellerId={sellerId} said={said} lang={lang} t={{ sending: w, town: finderWords(t.town), apiErrors: { ...t.apiErrors, amount_unclear, amount_least } }} />
      {/* Right below "Save": it is asked when the shop has just said where it sends (D-182). */}
      <SendThemToo sellerId={sellerId} count={said.pick_up_only ?? 0} lang={lang} t={{ sending: sendTooWords(w), apiErrors: t.apiErrors }} />
    </div>
  );
}
