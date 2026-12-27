import { notFound } from "next/navigation";

import { Note } from "@/components/Note";
import { OpeningLine } from "@/components/OpeningLine";
import { PageLink } from "@/components/PageLink";
import { AwayForm, BackButton, RestDayChoice } from "@/components/seller/AwayForms";
import { HoursForm } from "@/components/seller/HoursForm";
import { NotAllowed } from "@/components/seller/NotAllowed";
import { PricesBox } from "@/components/seller/PricesBox";
import { allowed } from "@/lib/api/found";
import { serverApi } from "@/lib/api/server";
import { addisDay, formatDayName, formatHour, weekdayNames } from "@/lib/format";
import { fill, isLocale } from "@/lib/i18n";
import { getMessages } from "@/lib/messages";
import { SHOP_ERRORS, withErrors } from "@/lib/page-errors";
import { shopRefuses } from "@/lib/session";
import { shopTitled } from "@/lib/title";
import { CARD, HEADING, LINK } from "@/lib/ui";

export const generateMetadata = ({ params }: PageProps<"/[lang]/seller/[sellerId]/hours">) => shopTitled(params, (t) => t.hours.title);

const tomorrow = () => addisDay(new Date(Date.now() + 86_400_000));

// When the shop is open, and "We are away" (D-171). The API works out what follows from it: the
// time to answer, whether an order can be placed, and when it opens again.
export default async function SellerHoursPage({ params }: PageProps<"/[lang]/seller/[sellerId]/hours">) {
  const { lang, sellerId } = await params;
  if (!isLocale(lang)) notFound();
  const t = withErrors(await getMessages(lang), SHOP_ERRORS);
  const refused = await shopRefuses(sellerId, "edit_store");
  if (refused) return <NotAllowed lang={lang} sellerId={sellerId} t={t} why={refused} />;
  const data = allowed(await (await serverApi()).GET("/api/v1/seller/{seller_id}/hours", { params: { path: { seller_id: sellerId } } }));
  if (!data) return <NotAllowed lang={lang} sellerId={sellerId} t={t} />;
  const h = t.hours;
  const words = { hours: h, apiErrors: t.apiErrors };
  const base = `/${lang}/seller/${sellerId}`;
  const away = data.away_since != null;
  return (
    <div className="max-w-2xl space-y-4">
      <header className="space-y-1">
        <h1 className="text-2xl font-extrabold">{h.title}</h1>
        {away ? null : <OpeningLine opening={data.opening} lang={lang} t={t.opening} />}
        <p className="text-slate">{h.lead}</p>
      </header>

      <Note tone={away ? "problem" : "plain"} as="section" aria-labelledby="away" className="space-y-3">
        <h2 id="away" className={HEADING}>{h.awayTitle}</h2>
        {away ? (
          <>
            <p className="font-semibold">{data.away_by === "markx" || !data.back_on ? h.awayByMarkxNow : fill(h.awayNow, { day: formatDayName(data.back_on, lang) })}</p>
            <BackButton sellerId={sellerId} t={words} />
            {data.away_by === "shop" ? (
              <details>
                <summary className="min-h-12 cursor-pointer py-3 font-semibold text-highland underline">{h.awayOther}</summary>
                <AwayForm sellerId={sellerId} first={tomorrow()} last={data.back_at_latest} chosen={data.back_on} label={h.awayOther} t={words} />
              </details>
            ) : null}
          </>
        ) : (
          <>
            <p>{h.awayLead}</p>
            {data.waiting.length ? (
              // First it answers them; the API refuses it as well (orders_wait_for_answer).
              <div className="space-y-1">
                <p className="font-semibold text-clay">{h.answerFirst}</p>
                <ul>
                  {data.waiting.map((one) => (
                    <li key={one.seller_order_id}><PageLink href={`${base}/orders/${one.seller_order_id}`} className={LINK}>{fill(h.openOrder, { code: one.order_code })}</PageLink></li>
                  ))}
                </ul>
              </div>
            ) : (
              <AwayForm sellerId={sellerId} first={tomorrow()} last={data.back_at_latest} chosen={null} label={h.awayGo} t={words} />
            )}
          </>
        )}
      </Note>

      {/* Its own words, and one press (D-139): asked once it is back. */}
      <PricesBox sellerId={sellerId} words={data.came_back ? h.confirmPrices : null} hidden={false} title={h.isBack} label={t.seller.checkIn} doneText={t.seller.checkedIn} t={{ apiErrors: t.apiErrors }}>
        <PageLink href={`${base}/offers`} className={LINK}>{t.seller.pricesChanged}</PageLink>
      </PricesBox>

      <section aria-labelledby="week" className={`${CARD} space-y-2 p-4`}>
        <h2 id="week" className={HEADING}>{h.title}</h2>
        {data.said ? null : <p className="text-sm font-semibold">{data.week ? h.begun : fill(h.notSaid, { open: formatHour(data.usual.open, lang), close: formatHour(data.usual.close, lang) })}</p>}
        <HoursForm sellerId={sellerId} week={data.week ?? Array.from({ length: 7 }, () => data.usual)} usual={data.usual} names={weekdayNames(lang)} waits={data.waiting.length > 0} t={words} />
      </section>

      {data.rest_days.length ? (
        <section aria-labelledby="rest" className={`${CARD} space-y-2 p-4`}>
          <h2 id="rest" className={HEADING}>{h.restTitle}</h2>
          <p className="text-sm text-slate">{h.restLead}</p>
          <ul className="divide-y divide-line">
            {data.rest_days.map((one) => (
              <li key={one.day} className="py-2">
                <p className="font-semibold">{lang === "am" ? one.name_am : one.name_en} · {formatDayName(one.day, lang)}</p>
                <p className="text-sm text-slate">{one.is_open ? h.restIsOpen : h.restIsClosed}</p>
                <RestDayChoice sellerId={sellerId} day={one.day} name={formatDayName(one.day, lang)} isOpen={one.is_open} t={words} />
              </li>
            ))}
          </ul>
        </section>
      ) : null}
    </div>
  );
}
