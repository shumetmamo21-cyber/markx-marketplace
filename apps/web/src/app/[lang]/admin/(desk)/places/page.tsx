import { notFound } from "next/navigation";

import { NewTownForm, RegionForm, TownList } from "@/components/admin/PlaceForms";
import { PageLink } from "@/components/PageLink";
import { allowed } from "@/lib/api/found";
import { serverApi } from "@/lib/api/server";
import { fill, isLocale } from "@/lib/i18n";
import { getMessages } from "@/lib/messages";
import { placeName } from "@/lib/my-place";
import { CARD, HEADING, LINK } from "@/lib/ui";

// The regions and towns of Ethiopia (D-180): the names that people typed because the list does not
// have them, then the list, to add to and to correct. Addis Ababa's neighbourhoods and MarkX's prices
// for them have their own page.
export default async function PlacesPage({ params }: PageProps<"/[lang]/admin/places">) {
  const { lang } = await params;
  if (!isLocale(lang)) notFound();
  const t = await getMessages(lang);
  const data = allowed(await (await serverApi()).GET("/api/v1/admin/delivery/places", {}));
  if (!data) return <p role="alert">{t.admin.notAllowed}</p>;
  const w = t.places;
  const text = { admin: t.admin, apiErrors: t.apiErrors, places: w };
  const regionName = (code: string) => {
    const one = data.regions.find((region) => region.code === code);
    return one ? placeName({ en: one.name_en, am: one.name_am }, lang) : code;
  };
  return (
    <div className="max-w-3xl space-y-6">
      <header className="space-y-1">
        <h1 className="text-2xl font-extrabold">{w.title}</h1>
        <p className="text-slate">{w.lead}</p>
        <p><PageLink href={`/${lang}/admin/delivery`} className={LINK}>{t.admin.navDelivery}</PageLink></p>
      </header>
      <section aria-labelledby="typed" className={`${CARD} space-y-3 p-4`}>
        <h2 id="typed" className={HEADING}>{w.typedTitle}</h2>
        <p className="text-sm text-slate">{data.typed.length ? w.typedLead : w.typedNone}</p>
        <ul className="space-y-2">
          {data.typed.map((one) => (
            <li key={`${one.region} ${one.name}`} className="rounded-card border border-line px-3" data-typed={one.name}>
              <details>
                <summary className="min-h-12 cursor-pointer py-3 wrap-anywhere">
                  <span className="font-semibold">{one.name}</span> <span className="text-sm text-slate">{regionName(one.region)} · {fill(w.typedBy, { addresses: one.addresses, shops: one.shops, orders: one.orders })}</span>
                </summary>
                <div className="pb-3"><NewTownForm regions={data.regions} region={one.region} name={one.name} lang={lang} t={text} /></div>
              </details>
            </li>
          ))}
        </ul>
      </section>
      <section aria-labelledby="towns" className={`${CARD} space-y-3 p-4`}>
        <h2 id="towns" className={HEADING}>{w.townsTitle}</h2>
        <TownList towns={data.towns} regions={data.regions} lang={lang} t={text} />
      </section>
      <section aria-labelledby="new" className={`${CARD} space-y-3 p-4`}>
        <h2 id="new" className={HEADING}>{w.newTitle}</h2>
        <NewTownForm regions={data.regions} lang={lang} t={text} />
      </section>
      <section aria-labelledby="regions" className={`${CARD} space-y-3 p-4`}>
        <h2 id="regions" className={HEADING}>{w.regionsTitle}</h2>
        <ul className="divide-y divide-line">
          {data.regions.map((region) => (
            <li key={region.code} className="py-1">
              <details>
                <summary className="min-h-12 cursor-pointer py-3 font-semibold">{region.name_am} · {region.name_en}</summary>
                <div className="pb-3"><RegionForm region={region} t={text} /></div>
              </details>
            </li>
          ))}
        </ul>
      </section>
    </div>
  );
}
