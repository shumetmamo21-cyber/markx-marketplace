// The invitation link a shop's team manager or a super administrator makes
// for someone added by phone number (F-36, D-121). A phone number never
// connects Telegram to an existing account; this link, opened in Telegram by
// that person, does. The API decides everything; this only refuses to show
// anything that is not a t.me link to the bot with an invitation in it.

const INVITATION_LINK = /^https:\/\/t\.me\/[A-Za-z0-9_]{5,32}\?start=iv-[A-Za-z0-9_-]{43}$/;

/** Only a t.me link to the bot with an invitation payload is ever shown. */
export function safeInvitationLink(link: string | null | undefined): string | null {
  return link && INVITATION_LINK.test(link) ? link : null;
}
