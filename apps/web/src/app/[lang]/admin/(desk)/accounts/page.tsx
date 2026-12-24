import { notFound } from "next/navigation";

import { AccountRecovery } from "@/components/admin/AccountRecovery";
import { TelegramRemovals } from "@/components/admin/TelegramRemovals";
import { serverApi } from "@/lib/api/server";
import { isLocale } from "@/lib/i18n";
import { getMessages } from "@/lib/messages";
import { staffRules } from "@/lib/rules";
import { getMe } from "@/lib/session";

// Account recovery (D-119): someone who forgot their password, has no
// Telegram and can get no link by email (D-122: this server sends none, or
// their address is not confirmed) asks MarkX support. Staff who handle cases
// (super administrator, operations, support) make a one-time code here; the
// API logs it and follows the not-your-own-shop rule.
export default async function AccountsPage({ params }: PageProps<"/[lang]/admin/accounts">) {
  const { lang } = await params;
  if (!isLocale(lang)) notFound();
  const t = await getMessages(lang);
  const me = await getMe();
  const a = staffRules(t.admin, (await (await serverApi()).GET("/api/v1/help", {})).data);
  if (!me?.staff?.capabilities.includes("handle_cases")) return <p role="alert" className="font-semibold text-clay">{a.notAllowed}</p>;
  return (
    <div className="max-w-2xl space-y-4">
      <h1 className="text-2xl font-extrabold">{a.accountsTitle}</h1>
      <p className="text-slate">{a.accountsLead}</p>
      <p className="rounded-card border border-line bg-mint p-3 text-sm">{a.accountsCheck}</p>
      <AccountRecovery lang={lang} t={{ admin: a, apiErrors: t.apiErrors }} />
      <TelegramRemovals lang={lang} t={t} />
    </div>
  );
}
