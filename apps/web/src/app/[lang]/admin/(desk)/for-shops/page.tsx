import { notFound } from "next/navigation";

import { CopyOnce } from "@/components/CopyOnce";
import { linkForShops, siteForShops } from "@/lib/for-shops";
import { fill, isLocale, type Locale } from "@/lib/i18n";
import { getMessages } from "@/lib/messages";
import { getInsideTelegram, getMe } from "@/lib/session";
import { publicOrigin } from "@/lib/share";
import { staffTitled } from "@/lib/title";
import { CARD, FIELD, HEADING, LINK } from "@/lib/ui";

export const generateMetadata = ({ params }: PageProps<"/[lang]/admin/for-shops">) => staffTitled(params, (t) => t.forShops.title);

// What the founder sends or shows to the owner of a shop (D-211): one link, its QR code and a few words, in
// both languages, because the owner may read another one than the founder.
export default async function ForShopsPage({ params }: PageProps<"/[lang]/admin/for-shops">) {
  const { lang } = await params;
  if (!isLocale(lang)) notFound();
  const t = await getMessages(lang);
  if (!(await getMe())?.staff?.capabilities.includes("review_sellers")) return <p role="alert" className="font-semibold text-clay">{t.admin.notAllowed}</p>;
  const origin = publicOrigin(process.env);
  if (!origin) notFound();
  const bot = (await getInsideTelegram())?.bot;
  const f = t.forShops;
  const both: Locale[] = lang === "am" ? ["am", "en"] : ["en", "am"];
  const parts = await Promise.all(both.map(async (one) => ({ one, link: linkForShops(origin, one, bot), words: (await getMessages(one)).forShops.words })));
  return (
    <div className="space-y-4" data-for-shops={bot ? "telegram" : "site"}>
      <h1 className="text-2xl font-extrabold">{f.title}</h1>
      <p className="max-w-prose">{f.lead}</p>
      <p className="max-w-prose text-slate">{bot ? f.opensTelegram : f.opensSite}</p>
      {parts.map(({ one, link, words }) => {
        const text = fill(words, { link });
        return (
          <section key={one} aria-labelledby={`for-${one}`} className={`${CARD} space-y-4 p-4`} data-language={one}>
            <h2 id={`for-${one}`} className={HEADING}>{one === "am" ? f.inAmharic : f.inEnglish}</h2>
            <div className="flex flex-col gap-4 sm:flex-row sm:items-start">
              <div className="space-y-1">
                {/* eslint-disable-next-line @next/next/no-img-element -- an SVG drawn by this site's server */}
                <img src={`/${one}/selling/qr`} alt={f.qrAlt} width={200} height={200} className="h-50 w-50 shrink-0 rounded-card border border-line bg-white" />
                <a href={`/${one}/selling/qr?download=1`} download className={LINK}>{t.share.qrDownload}</a>
              </div>
              <div className="min-w-0 flex-1 space-y-3">
                <label className="block space-y-1">
                  <span className="block font-semibold">{t.share.link}</span>
                  <input readOnly value={link} className={FIELD} />
                </label>
                <CopyOnce value={link} label={f.copyLink} t={f} />
                <div className="space-y-1">
                  <p className="font-semibold">{f.wordsTitle}</p>
                  <p lang={one} className="wrap-anywhere rounded-card bg-mint p-3">{text}</p>
                </div>
                <CopyOnce value={text} label={f.copyWords} t={f} />
                {bot ? (
                  // An owner without Telegram applies on the site, and the link above is of no help there (D-212).
                  <details data-on-the-site="">
                    <summary className={LINK}>{f.noTelegram}</summary>
                    <div className="space-y-2 pt-2">
                      <p>{f.onSite}</p>
                      <input readOnly aria-label={f.onSite} value={siteForShops(origin, one)} className={FIELD} />
                      <CopyOnce value={siteForShops(origin, one)} label={f.copyLink} t={f} />
                      {/* eslint-disable-next-line @next/next/no-img-element -- an SVG drawn by this site's server */}
                      <img src={`/${one}/selling/qr?on=site`} alt={f.onSite} width={200} height={200} className="h-50 w-50 rounded-card border border-line bg-white" />
                    </div>
                  </details>
                ) : null}
                <p><a href={`https://t.me/share/url?url=${encodeURIComponent(link)}&text=${encodeURIComponent(fill(words, { link: "" }).trim())}`} target="_blank" rel="noopener noreferrer" className={LINK}>{t.share.telegram}</a></p>
              </div>
            </div>
          </section>
        );
      })}
    </div>
  );
}
