import { notFound, redirect } from "next/navigation";

import { Icon } from "@/components/Icon";
import { PageLink } from "@/components/PageLink";
import { SignOutButton } from "@/components/SignOutButton";
import { fill, isLocale } from "@/lib/i18n";
import { codeLabel } from "@/lib/labels";
import { getMessages } from "@/lib/messages";
import { getSignedIn } from "@/lib/session";
import { staffTitled } from "@/lib/title";
import { CARD, HEADING, LINK } from "@/lib/ui";

import { adminGroups, mySignIn } from "../menu";

export const generateMetadata = ({ params }: PageProps<"/[lang]/admin/more">) => staffTitled(params, (t) => t.staffMenu.more);

// Every page of the staff area that this role may open, in its groups (D-148): where "More"
// at the bottom of a phone leads.
export default async function MorePage({ params }: PageProps<"/[lang]/admin/more">) {
  const { lang } = await params;
  if (!isLocale(lang)) notFound();
  const me = await getSignedIn();
  if (!me?.staff) redirect(`/${lang}/admin/sign-in`);
  const t = await getMessages(lang);
  const groups = adminGroups(lang, me.staff.capabilities, t);
  return (
    <div className="space-y-6">
      <h1 className="text-2xl font-extrabold">{t.staffMenu.more}</h1>
      {groups.length === 0 ? <p className="text-slate">{t.admin.noAccess}</p> : null}
      {groups.map((group) => (
        <section key={group.key} aria-labelledby={`more-${group.key}`} className="space-y-2">
          <h2 id={`more-${group.key}`} className={HEADING}>{group.title}</h2>
          <div className="@container">
            <ul className="grid grid-cols-2 gap-2 @min-[19rem]:grid-cols-3 @lg:grid-cols-4 @2xl:grid-cols-5">
              {group.items.map((item) => (
                <li key={item.href} className="min-w-0">
                  <PageLink href={item.href} className={`${CARD} flex h-full min-h-20 flex-col items-center gap-1 px-1 py-3 text-center text-sm font-semibold hover:border-highland`}>
                    <Icon d={item.icon} className="h-6 w-6 text-highland" />
                    <span className="max-w-full wrap-anywhere">{item.label}</span>
                  </PageLink>
                </li>
              ))}
            </ul>
          </div>
        </section>
      ))}
      {/* On a wide screen both stand beside the page. */}
      <div className="space-y-2 border-t border-line pt-4 md:hidden">
        <p className="text-sm text-slate">{fill(t.admin.role, { role: codeLabel(t, "staffRole", me.staff.role) })}</p>
        <PageLink href={mySignIn(lang).href} className={LINK}><Icon d={mySignIn(lang).icon} className="h-5 w-5" />{t.staffKeys.title}</PageLink>
        <SignOutButton label={t.admin.signOut} home={`/${lang}/admin/sign-in`} />
      </div>
    </div>
  );
}
