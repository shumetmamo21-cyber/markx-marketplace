import { fill, type Messages } from "@/lib/i18n";
import { BUTTON_QUIET } from "@/lib/ui";

import { Note } from "../Note";
import { SignOutButton } from "../SignOutButton";

/** The words of the way to another Telegram account (D-160). */
const WORDS = ["openAccount", "mustBeStaff", "linkOther", "twoNumbers", "another", "withTelegram"] as const satisfies readonly (keyof Messages["staffKeys"])[];
export type AnotherWords = Pick<Messages["staffKeys"], (typeof WORDS)[number]>;
export const anotherWords = (k: Messages["staffKeys"]): AnotherWords => Object.fromEntries(WORDS.map((word) => [word, k[word]])) as AnotherWords;

/** Whoever comes back from signing out with this in the address goes on with Telegram, and
 * with nothing else: an email address and a password never open the staff area. */
export const AFTER = "way=telegram";

/** Which account is open, that it must be the Telegram account of the staff account (or that
 * the link may belong to another one), and one press that signs out and leads to the
 * Telegram sign-in on this very page (D-160). It stands here for everybody: MarkX does not
 * say whether an account belongs to its staff. */
export function AnotherAccount({ who, home, t, link = false, email = false }: { who: string; home: string; t: AnotherWords; link?: boolean; email?: boolean }) {
  return (
    <Note tone="ask" className="space-y-3" data-another-account="">
      <p className="font-semibold wrap-anywhere">{fill(link ? t.linkOther : t.openAccount, { who })}</p>
      {link ? null : <p>{t.mustBeStaff}</p>}
      <p className="text-sm text-slate">{t.twoNumbers}</p>
      <SignOutButton label={email ? t.withTelegram : t.another} home={`${home}${home.includes("?") ? "&" : "?"}${AFTER}`} className={`${BUTTON_QUIET} w-full max-w-full wrap-anywhere`} />
    </Note>
  );
}
