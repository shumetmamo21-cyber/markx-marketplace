import type { Metadata } from "next";
import { headers } from "next/headers";
import { notFound, redirect } from "next/navigation";

import { AdminBar, AdminSide, SideLinkHere } from "@/components/admin/AdminNav";
import { OpeningScreen } from "@/components/OpeningScreen";
import { SellerHeader } from "@/components/seller/SellerHeader";
import { SignOutButton } from "@/components/SignOutButton";
import { fill, isLocale } from "@/lib/i18n";
import { HOME } from "@/lib/icons";
import { codeLabel } from "@/lib/labels";
import { ONLY_MARKX } from "@/lib/link-card";
import { getMessages } from "@/lib/messages";
import { getSignedIn } from "@/lib/session";
import { STAFF_PLACE_HEADER, staffNext, staffSignIn } from "@/lib/staff-next";

import { adminBar, adminGroups, mySignIn } from "./menu";

export const metadata: Metadata = { ...ONLY_MARKX, robots: { index: false, follow: false } };

// The staff area's own frame (blueprint I.4, D-148), as the Seller centre's: the dark green
// bar, the pages in groups beside the page on a wide screen, and a bar at the bottom of a
// phone. Only a staff session gets in; every API call checks the role's capability again
// (C.4), so a page hidden here is also refused there.
export default async function AdminLayout({ children, params }: LayoutProps<"/[lang]/admin">) {
  const { lang } = await params;
  if (!isLocale(lang)) notFound();
  const me = await getSignedIn();
  if (!me || me.session_kind !== "staff" || !me.staff) redirect(staffSignIn(staffNext((await headers()).get(STAFF_PLACE_HEADER), lang), lang));
  const t = await getMessages(lang);
  const groups = adminGroups(lang, me.staff.capabilities, t);
  const home = `/${lang}/admin`;
  return (
    <div className="flex min-h-dvh flex-col">
      <SellerHeader lang={lang} name={t.admin.title} home={home} t={t} />
      <div className="mx-auto w-full max-w-6xl flex-1 px-4 md:grid md:grid-cols-[12rem_minmax(0,1fr)] md:gap-6 lg:grid-cols-[14rem_minmax(0,1fr)] lg:gap-8">
        <div className="hidden md:block">
          <AdminSide home={{ href: home, label: t.staffMenu.today, icon: HOME }} groups={groups} label={t.admin.title}>
            <p className="text-slate">{fill(t.admin.role, { role: codeLabel(t, "staffRole", me.staff.role) })}</p>
            <SideLinkHere item={{ ...mySignIn(lang), label: t.staffKeys.title }} />
            <SignOutButton label={t.admin.signOut} home={`${home}/sign-in`} />
          </AdminSide>
        </div>
        {/* A name or a word longer than a line breaks, on every page. */}
        <main id="main" className="min-w-0 break-words space-y-4 pt-4 pb-24 md:py-6">{children}</main>
      </div>
      <AdminBar items={adminBar(lang, groups, t)} label={t.admin.title} />
      <OpeningScreen label={t.nav.opening} place="seller" />
    </div>
  );
}
