import { fill, type Locale, type Messages } from "./i18n";

// The link an invitation gives (`TeamInvitationMadeOut.link`): a page of this
// very site, with the token after the "#". Nothing else is ever shown.
const TEAM_LINK = /^(https?:\/\/[^/?#]+)\/(am|en)\/invitation#[0-9a-f]{64}$/;

/** Only an invitation link of this site is ever shown. */
export function safeTeamLink(link: string | null | undefined, origin: string): string | null {
  return link && TEAM_LINK.exec(link)?.[1] === origin ? link : null;
}

type Seen = { name: string | null; phone: string | null; email: string | null };
type Words = Pick<Messages["invited"], "seesName" | "seesNewName" | "seesPhone" | "seesPhoneEnds" | "seesEmail">;

/** What whoever made an invitation sees of the person who accepts it (D-127):
 * said to that person before they accept. The same as the API answers
 * (`team_invitations.who_accepted`): the whole number for a shop's team, as
 * its list shows it, the last four digits among staff, as theirs does; an
 * email address only once it is confirmed (`me.email` is empty otherwise). */
export function seenByTheInviter(me: Seen, staff: boolean, words: Words): string[] {
  const details = [me.name ? fill(words.seesName, { name: me.name }) : words.seesNewName];
  if (me.phone) details.push(staff ? fill(words.seesPhoneEnds, { last4: me.phone.slice(-4) }) : fill(words.seesPhone, { phone: me.phone }));
  if (me.email) details.push(fill(words.seesEmail, { email: me.email }));
  return details;
}

/** "a", "a and b", "a, b and c", with each language's comma. */
export function listed(parts: string[], and: string, lang: Locale): string {
  if (parts.length < 2) return parts[0] ?? "";
  return fill(and, { first: parts.slice(0, -1).join(lang === "am" ? "፣ " : ", "), last: parts[parts.length - 1] ?? "" });
}
