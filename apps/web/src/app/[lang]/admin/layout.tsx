import { headers } from "next/headers";
import { notFound } from "next/navigation";

import { Wordmark } from "@/components/Wordmark";
import { isLocale } from "@/lib/i18n";
import { getMessages } from "@/lib/messages";
import { isInside } from "@/lib/session";
import { STAFF_PLACE_HEADER, staffNext } from "@/lib/staff-next";
import { BUTTON } from "@/lib/ui";

/** The staff area never opens inside Telegram (D-202): there one button leads to the browser. The API
 * refuses the staff's sign-in there as well. */
export default async function StaffArea({ children, params }: LayoutProps<"/[lang]/admin">) {
  const { lang } = await params;
  if (!isLocale(lang)) notFound();
  if (!(await isInside())) return children;
  const t = await getMessages(lang);
  return (
    <main id="main" className="mx-auto max-w-sm space-y-5 px-4 py-12" data-staff-in-the-browser="">
      <Wordmark label={t.brand.tagline} />
      <h1 className="text-2xl font-extrabold">{t.telegramApp.staffTitle}</h1>
      <p>{t.telegramApp.staffLead}</p>
      <a href={staffNext((await headers()).get(STAFF_PLACE_HEADER), lang)} target="_blank" rel="noopener" className={BUTTON}>{t.telegramApp.frameOpen}</a>
    </main>
  );
}
