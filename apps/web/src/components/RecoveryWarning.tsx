import { accountHref } from "@/lib/account-parts";
import { formatDateTime } from "@/lib/format";
import { fill, type Locale, type Messages } from "@/lib/i18n";
import { HEADING } from "@/lib/ui";

import { Note } from "./Note";
import { PageLink } from "./PageLink";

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
      <Note tone="problem" strong className="space-y-2">
        <h2 id="recovery-warning" className={`${HEADING} text-clay`}>{t.recoveryWarningTitle}</h2>
        <p>{fill(t.recoveryWarning, { time: formatDateTime(pending.usable_from, lang) })}</p>
        <PageLink href={`${accountHref(lang, "security")}#recovery`} className="inline-flex min-h-12 items-center font-semibold underline">
          {t.recoveryReview}
        </PageLink>
      </Note>
    </section>
  );
}
