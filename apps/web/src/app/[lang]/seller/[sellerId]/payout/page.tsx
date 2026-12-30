import { notFound, redirect } from "next/navigation";

import { NotAllowed } from "@/components/seller/NotAllowed";
import { PayoutForm } from "@/components/seller/ApplicationForms";
import { Mark } from "@/components/StatusBadge";
import { allowed } from "@/lib/api/found";
import { serverApi } from "@/lib/api/server";
import { formatDateTime } from "@/lib/format";
import { fill, isLocale } from "@/lib/i18n";
import { codeLabel } from "@/lib/labels";
import { getMessages } from "@/lib/messages";
import { getMe, getSignedIn } from "@/lib/session";
import { mayChangeApplication } from "@/lib/shops";
import { payoutSellerWords } from "@/lib/shop-form-words";
import { shopTitled } from "@/lib/title";
import { CARD } from "@/lib/ui";

export const generateMetadata = ({ params }: PageProps<"/[lang]/seller/[sellerId]/payout">) => shopTitled(params, (t) => t.seller.payoutTitle);

// Where the shop is paid (blueprint S-13, owner only). The API keeps the
// number encrypted and shows its last four digits; a change waits out a
// cooling-off period before it replaces the account in use.
export default async function SellerPayoutPage({ params }: PageProps<"/[lang]/seller/[sellerId]/payout">) {
  const { lang, sellerId } = await params;
  if (!isLocale(lang)) notFound();
  const t = await getMessages(lang);
  const api = await serverApi();
  const accounts = allowed(await api.GET("/api/v1/seller/{seller_id}/payout-accounts", { params: { path: { seller_id: sellerId } } }));
  if (!accounts) return <NotAllowed lang={lang} sellerId={sellerId} t={t} />;
  // While the shop applies, the account has its box on the page of the application (D-156).
  const shop = (await getMe())?.sellers.find((mine) => mine.seller_id === sellerId);
  if (shop?.status === "applied" && mayChangeApplication(shop.review_state)) redirect(`/${lang}/seller/${sellerId}#missing`);
  const s = t.seller;
  // The first account of an application changes nothing yet (D-133).
  const proof = accounts.length === 0 ? "none" : ((await getSignedIn())?.step_proof_needed ?? "none");
  return (
    <div className="max-w-2xl space-y-4">
      <h1 className="text-2xl font-extrabold">{s.payoutTitle}</h1>
      <p className="text-slate">{s.payoutLead}</p>
      {accounts.length === 0 ? <p>{s.payoutNone}</p> : null}
      <ul className="space-y-2">
        {accounts.map((account) => (
          <li key={account.id} className={`${CARD} flex flex-wrap items-center justify-between gap-2 p-4`}>
            <span className="min-w-0">
              <span className="block font-semibold">{account.provider_name} · {codeLabel(t, "payoutKind", account.kind)}</span>
              <span className="block text-sm">{account.account_name} · {fill(s.payoutEnding, { last4: account.account_last4 })}</span>
              <span className="block text-sm text-slate">{fill(s.payoutFrom, { date: formatDateTime(account.effective_from, lang) })}</span>
            </span>
            <Mark>{codeLabel(t, "payoutStatus", account.status)}</Mark>
          </li>
        ))}
      </ul>
      <section className={`${CARD} p-4`}>
        <PayoutForm sellerId={sellerId} proof={proof} signIn={`/${lang}/sign-in?next=${encodeURIComponent(`/${lang}/seller/${sellerId}/payout`)}`} t={{ seller: payoutSellerWords(t), apiErrors: t.apiErrors, moneyProof: t.moneyProof, applying: t.applying }} kinds={t.labels.payoutKind} />
      </section>
    </div>
  );
}
