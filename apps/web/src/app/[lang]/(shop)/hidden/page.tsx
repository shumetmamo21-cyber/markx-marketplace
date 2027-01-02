import { notFound } from "next/navigation";

import { BringBack, HiddenNews } from "@/components/BringBack";
import { EmptyState } from "@/components/EmptyState";
import { found } from "@/lib/api/found";
import { serverApi } from "@/lib/api/server";
import { formatDay } from "@/lib/format";
import { fill, isLocale } from "@/lib/i18n";
import { getMessages } from "@/lib/messages";
import { hideTexts } from "@/lib/report";
import { getMe } from "@/lib/session";
import { titled } from "@/lib/title";
import { CARD, HEADING } from "@/lib/ui";

export const generateMetadata = ({ params }: PageProps<"/[lang]/hidden">) => titled(params, (t) => t.hidden.title);

// The shops and the people whom this person does not want to see (D-216), to bring them back. Of a person it
// says only about which product they wrote.
export default async function HiddenPage({ params }: PageProps<"/[lang]/hidden">) {
  const { lang } = await params;
  if (!isLocale(lang)) notFound();
  const [t, api, me] = await Promise.all([getMessages(lang), serverApi(), getMe()]);
  const h = t.hidden;
  const { shops, people } = me?.session_kind === "staff" ? { shops: [], people: [] } : found(await api.GET("/api/v1/hidden", { params: { query: { lang } } }));
  const words = hideTexts(t);
  const lists = [
    { id: "hidden-shops", title: h.shops, rows: shops.map((one) => ({ id: one.id, name: one.store_name, at: one.hidden_at })) },
    { id: "hidden-people", title: h.people, rows: people.map((one) => ({ id: one.id, name: fill(h.somebody, { product: one.product_name }), at: one.hidden_at })) },
  ].filter((list) => list.rows.length);
  return (
    <div className="mx-auto max-w-2xl space-y-5">
      <h1 className="text-2xl font-extrabold">{h.title}</h1>
      <HiddenNews shopDone={h.shopDone} isBack={h.isBack} />
      <p className="text-slate">{h.lead}{me ? "" : ` ${h.inThisBrowser}`}</p>
      {lists.length ? lists.map((list) => (
        <section key={list.id} aria-labelledby={list.id} className="space-y-3">
          <h2 id={list.id} className={HEADING}>{list.title}</h2>
          <ul className="space-y-3">
            {list.rows.map((one) => (
              <li key={one.id} className={`${CARD} flex flex-wrap items-center justify-between gap-3 p-4`}>
                <p id={`h-${one.id}`} className="min-w-0 flex-1 basis-48 wrap-anywhere">
                  <span className="block font-semibold">{one.name}</span>
                  <span className="block text-sm text-slate">{fill(h.since, { date: formatDay(one.at, lang) })}</span>
                </p>
                <BringBack of={{ id: one.id }} about={`h-${one.id}`} t={words} />
              </li>
            ))}
          </ul>
        </section>
      )) : <EmptyState title={h.none} lead={h.noneHow} />}
    </div>
  );
}
