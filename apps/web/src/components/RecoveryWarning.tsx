import Link from "next/link";

import { formatDateTime } from "@/lib/format";
import { fill, type Locale, type Messages } from "@/lib/i18n";

type Words = Pick<Messages["account"], "recoveryWarningTitle" | "recoveryWarning" | "recoveryReview">;

/** The clear warning while a recovery code MarkX staff made for this account
 * waits to start working (D-119, review D2): on every page of the shop and
 * of the seller dashboard, with the way to the account page, where the owner
 * can cancel it. Signing in anywhere cancels it too. No script: it costs a
 * page nothing when there is no such code. */
export function RecoveryWarning({ pending, lang, t }: { pending: { usable_from: string } | null | undefined; lang: Locale; t: Words }) {
  if (!pending) return null;
  return (
    <section role="alert" aria-labelledby="recovery-warning" className="mx-auto max-w-6xl px-4 pt-4" data-recovery-warning="">
      <div className="space-y-2 rounded-card border-2 border-clay bg-white p-4">
        <h2 id="recovery-warning" className="text-lg font-bold text-clay">{t.recoveryWarningTitle}</h2>
        <p>{fill(t.recoveryWarning, { time: formatDateTime(pending.usable_from, lang) })}</p>
        <Link href={`/${lang}/account#recovery`} prefetch={false} className="inline-flex min-h-12 items-center font-semibold underline">
          {t.recoveryReview}
        </Link>
      </div>
    </section>
  );
}
