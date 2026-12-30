import { notFound } from "next/navigation";

import { NewFeeRuleForm } from "@/components/admin/StaffActions";
import { found } from "@/lib/api/found";
import { serverApi } from "@/lib/api/server";
import { askWords } from "@/lib/ask-again";
import { formatRate, lastFreeDay } from "@/lib/bills";
import { formatDate, formatDateTime, formatPrice } from "@/lib/format";
import { fill, isLocale } from "@/lib/i18n";
import { getMessages } from "@/lib/messages";
import { getMe } from "@/lib/session";

// MarkX's fee (D-116): the founder's rule and every later version, newest
// first. A new version applies to orders placed from its start; a rule is
// never changed, so past orders and bills never change ("change fees", C.4).
// Below them, each founding shop's free months (D-117), one rule per shop.
export default async function FeesPage({ params }: PageProps<"/[lang]/admin/fees">) {
  const { lang } = await params;
  if (!isLocale(lang)) notFound();
  const t = await getMessages(lang);
  const a = t.admin;
  const me = await getMe();
  if (!me?.staff?.capabilities.includes("change_fees")) return <p role="alert" className="font-semibold text-clay">{a.notAllowed}</p>;
  const api = await serverApi();
  const data = found(await api.GET("/api/v1/admin/fees/rules"));
  const rules = data.rules.filter((rule) => rule.scope !== "founding");
  const founding = data.rules.filter((rule) => rule.scope === "founding");
  const text = { admin: a, apiErrors: t.apiErrors };
  return (
    <div className="max-w-3xl space-y-4">
      <h1 className="text-2xl font-extrabold">{a.feesTitle}</h1>
      <p className="max-w-prose text-slate">{a.feesLead}</p>
      {rules.length === 0 ? <p className="font-semibold">{a.feesNone}</p> : null}
      <ul className="space-y-3">
        {rules.map((rule) => (
          <li key={rule.id} className={`space-y-1 rounded-card border bg-white p-4 ${rule.in_force ? "border-highland" : "border-line"}`}>
            <p className="flex flex-wrap items-baseline justify-between gap-2">
              <span className="font-bold">{fill(a.feeRule, { rate: formatRate(rule.rate_bps) })}</span>
              <span className="text-sm font-semibold">{rule.in_force ? a.feeRuleInForce : rule.upcoming ? a.feeRuleUpcoming : a.feeRuleReplaced}</span>
            </p>
            <p className="text-sm">
              {rule.cap_santim ? fill(a.feeRuleCap, { cap: formatPrice(rule.cap_santim, lang) }) : a.feeRuleNoCap}
              {" · "}
              {fill(a.feeRuleFrom, { date: formatDateTime(rule.valid_from, lang) })}
            </p>
          </li>
        ))}
      </ul>
      <section className="space-y-2 rounded-card border border-line bg-white p-4">
        <h2 className="font-bold">{a.feeNewTitle}</h2>
        <NewFeeRuleForm asks={askWords(t, "all")} t={text} />
      </section>
      <section className="space-y-2">
        <h2 className="text-xl font-bold">{a.foundingTitle}</h2>
        <p className="max-w-prose text-slate">{a.foundingLead}</p>
        {founding.length === 0 ? (
          <p className="font-semibold">{a.foundingNone}</p>
        ) : (
          <ul className="divide-y divide-line rounded-card border border-line bg-white px-4">
            {founding.map((rule) => (
              <li key={rule.id} className="flex flex-wrap items-baseline justify-between gap-2 py-2 text-sm">
                <span className="min-w-0 wrap-anywhere">{fill(a.foundingShop, { shop: rule.shop_name ?? "", date: rule.valid_to ? formatDate(lastFreeDay(rule.valid_to), lang) : "" })}</span>
                <span className="font-semibold">{rule.in_force ? a.foundingInForce : a.foundingEnded}</span>
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}
