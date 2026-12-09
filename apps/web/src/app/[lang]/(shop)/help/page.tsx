import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";

import { serverApi } from "@/lib/api/server";
import { fill, isLocale } from "@/lib/i18n";
import { getMessages } from "@/lib/messages";

export async function generateMetadata({ params }: PageProps<"/[lang]/help">): Promise<Metadata> {
  const { lang } = await params;
  if (!isLocale(lang)) return {};
  return { title: (await getMessages(lang)).help.title };
}

// Help, from the side menu (D-118): short answers, and how to reach MarkX.
// The contact is the setting `support.contact`, PROVISIONAL (P-118-1) and
// empty until the founder fills it in; the page then says so.
export default async function HelpPage({ params }: PageProps<"/[lang]/help">) {
  const { lang } = await params;
  if (!isLocale(lang)) notFound();
  const t = await getMessages(lang);
  const api = await serverApi();
  const { data } = await api.GET("/api/v1/help", {});
  const h = t.help;
  const answers = [
    { id: "order", title: h.orderTitle, text: h.orderText },
    { id: "pay", title: h.payTitle, text: h.payText },
    { id: "problem", title: h.problemTitle, text: data ? fill(h.problemText, { hours: data.problem_window_hours }) : null },
    { id: "sell", title: h.sellTitle, text: h.sellText },
    { id: "sign-in", title: h.signInTitle, text: h.signInText },
  ];
  return (
    <div className="mx-auto max-w-2xl space-y-4 pb-6">
      <h1 className="text-2xl font-extrabold">{h.title}</h1>
      <p className="text-slate">{h.lead}</p>
      <ul className="space-y-3">
        {answers.map((answer) =>
          answer.text ? (
            <li key={answer.id} className="rounded-card border border-line bg-white p-4">
              <h2 id={`help-${answer.id}`} className="font-bold">{answer.title}</h2>
              <p className="text-slate">{answer.text}</p>
              {answer.id === "sell" ? (
                <Link href={`/${lang}/seller`} prefetch={false} className="mt-2 inline-flex min-h-12 items-center font-semibold text-pine underline">
                  {t.menu.becomeSeller}
                </Link>
              ) : null}
            </li>
          ) : null,
        )}
      </ul>
      <section aria-labelledby="help-contact" className="space-y-1 rounded-card border border-line bg-mint p-4">
        <h2 id="help-contact" className="font-bold">{h.contactTitle}</h2>
        {data?.support_contact ? (
          <p>
            {h.contactLead} <strong className="break-words">{data.support_contact}</strong>
          </p>
        ) : (
          <p className="text-slate">{h.contactNone}</p>
        )}
      </section>
    </div>
  );
}
