import { tried } from "@/lib/api/found";
import { serverApi } from "@/lib/api/server";
import { formatDate } from "@/lib/format";
import { fill, type Locale, type Messages } from "@/lib/i18n";
import { acceptErrors } from "@/lib/rule-words";
import { HEADING, LINK } from "@/lib/ui";

import { Note } from "../Note";
import { PageLink } from "../PageLink";
import { AcceptRules } from "./AcceptRules";

/** The owner of a shop that is there already is asked to accept the terms for shops, on
 * every screen of the Seller centre until they do (D-153). The shop goes on selling
 * meanwhile (PROVISIONAL P-153-1). Nothing while none hold, or when MarkX does not answer. */
export async function AskForRules({ sellerId, selling, lang, t }: { sellerId: string; selling: boolean; lang: Locale; t: Messages }) {
  const { data } = await tried((await serverApi()).GET("/api/v1/seller/{seller_id}/rules", { params: { path: { seller_id: sellerId } } }));
  if (!data?.version || !data.holds_from) return null;
  const r = t.rules;
  return (
    <Note as="section" tone="ask" aria-labelledby="ask-rules" className="mb-4 space-y-2">
      <h2 id="ask-rules" className={HEADING}>{r.shopAskTitle}</h2>
      <p>{fill(r.shopAsk, { version: data.version, date: formatDate(data.holds_from, lang) })}{selling ? ` ${r.shopGoesOn}` : ""}</p>
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        <PageLink href={`/${lang}/rules/shops`} className={LINK}>{r.applyRead}</PageLink>
        <AcceptRules sellerId={sellerId} version={data.version} t={{ rules: { shopAccept: r.shopAccept }, apiErrors: acceptErrors(t) }} />
      </div>
    </Note>
  );
}
