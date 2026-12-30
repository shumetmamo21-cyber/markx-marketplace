import { notFound } from "next/navigation";

import { BuyersPayForm } from "@/components/seller/BuyersPayForm";
import { NotAllowed } from "@/components/seller/NotAllowed";
import { serverApi } from "@/lib/api/server";
import { shownNumber } from "@/lib/digital-pay";
import { formatDateTime } from "@/lib/format";
import { fill, isLocale } from "@/lib/i18n";
import { getMessages } from "@/lib/messages";
import { getSignedIn } from "@/lib/session";
import { shopTitled } from "@/lib/title";
import { CARD } from "@/lib/ui";

export const generateMetadata = ({ params }: PageProps<"/[lang]/seller/[sellerId]/buyers-pay">) => shopTitled(params, (t) => t.digitalPay.title);

// Where the buyers of digital items pay this shop (D-132): the shop's owner
// only, as with the payout account, which this is not. Buyers see it on their
// own order once the shop has accepted it.
export default async function BuyersPayPage({ params }: PageProps<"/[lang]/seller/[sellerId]/buyers-pay">) {
  const { lang, sellerId } = await params;
  if (!isLocale(lang)) notFound();
  const t = await getMessages(lang);
  const api = await serverApi();
  const { data: now, response } = await api.GET("/api/v1/seller/{seller_id}/buyer-payment-account", { params: { path: { seller_id: sellerId } } });
  if (response.status === 403) return <NotAllowed lang={lang} sellerId={sellerId} t={t} />;
  if (!response.ok) notFound();
  const w = t.digitalPay;
  const proof = (await getSignedIn())?.step_proof_needed ?? "none";
  return (
    <div className="max-w-2xl space-y-4">
      <h1 className="text-2xl font-extrabold">{w.title}</h1>
      <p className="text-slate">{w.lead}</p>
      {now ? (
        <section className={`${CARD} space-y-1 p-4`} data-buyers-pay="">
          <h2 className="font-bold">{w.now}</h2>
          <p className="font-semibold">{now.kind === "bank" ? now.bank_name : w.kind_telebirr}</p>
          <p className="wrap-anywhere text-2xl font-extrabold">{shownNumber(now)}</p>
          <p className="wrap-anywhere">{fill(w.nameOnIt, { name: now.account_name })}</p>
          <p className="text-sm text-slate">{fill(w.changedAt, { date: formatDateTime(now.changed_at, lang) })}</p>
        </section>
      ) : <p className="font-semibold">{w.none} {w.needed}</p>}
      <section className={`${CARD} space-y-3 p-4`}>
        <h2 className="font-bold">{now ? w.change : w.write}</h2>
        <BuyersPayForm sellerId={sellerId} kind={now?.kind ?? "telebirr"} proof={proof} signIn={`/${lang}/sign-in?next=${encodeURIComponent(`/${lang}/seller/${sellerId}/buyers-pay`)}`} t={{ digitalPay: w, seller: { saved: t.seller.saved }, apiErrors: t.apiErrors, moneyProof: t.moneyProof }} />
        <p className="text-sm text-slate">{w.keepsOld} {w.told}</p>
      </section>
    </div>
  );
}
