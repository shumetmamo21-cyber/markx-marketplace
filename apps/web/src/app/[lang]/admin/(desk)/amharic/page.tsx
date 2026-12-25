import { notFound } from "next/navigation";

import { ReaderLinks } from "@/components/admin/ReaderLinks";
import { NotLoaded } from "@/components/NotLoaded";
import { PageLink } from "@/components/PageLink";
import { ReadAmharic } from "@/components/reading/ReadAmharic";
import { serverApi } from "@/lib/api/server";
import { fill, isLocale } from "@/lib/i18n";
import { getMessages } from "@/lib/messages";
import { chapterIn, readingWords } from "@/lib/reading";
import { getMe } from "@/lib/session";
import { staffTitled } from "@/lib/title";
import { BUTTON_QUIET } from "@/lib/ui";

export const generateMetadata = ({ params }: PageProps<"/[lang]/admin/amharic">) => staffTitled(params, (t) => t.reading.title);

// Every Amharic text of MarkX, to be read by somebody whose mother tongue it is (D-157).
// Every member of staff can read here; the super administrator also makes links for a
// reader without an account, and decides about the corrections.
export default async function StaffReadingPage({ params, searchParams }: PageProps<"/[lang]/admin/amharic">) {
  const { lang } = await params;
  if (!isLocale(lang)) notFound();
  const chapter = chapterIn((await searchParams).chapter);
  const t = await getMessages(lang);
  const r = t.reading;
  const words = readingWords(t);
  const decides = (await getMe())?.staff?.capabilities.includes("manage_staff_and_settings") ?? false;
  const api = await serverApi();
  const [links, corrections] = decides && chapter === null
    ? await Promise.all([api.GET("/api/v1/admin/amharic/links", {}), api.GET("/api/v1/admin/amharic/corrections", {})])
    : [null, null];
  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-extrabold">{r.title}</h1>
      {corrections?.data ? (
        <PageLink href={`/${lang}/admin/amharic/corrections`} className={BUTTON_QUIET}>{corrections.data.waiting ? fill(r.correctionsWait, { count: corrections.data.waiting }) : r.corrections}</PageLink>
      ) : corrections ? <NotLoaded t={t} /> : null}
      <ReadAmharic lang={lang} t={words} staff home={`/${lang}/admin/amharic`} chapter={chapter} waits={t.email.askingLink} />
      {links?.data ? <ReaderLinks links={links.data} lang={lang} t={words} /> : links ? <NotLoaded t={t} /> : null}
    </div>
  );
}
