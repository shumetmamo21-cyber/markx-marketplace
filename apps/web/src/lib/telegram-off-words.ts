import type { Messages } from "./i18n";

// The account page sends along only the words of its own part (page weight, D-084,
// D-135). The page behind the link in the email (`/keep-telegram`) has the others.
type All = Messages["telegramOff"];
const OWN = [
  "title", "lead", "happens1", "happens2", "happens3", "happens4", "byStaff", "needsEmail", "staffAccount", "notBefore", "password", "send",
  "waitingTitle", "waiting", "waitingEmail", "waitingForEmail", "waitingStaff", "forStaffTitle", "forStaff", "withdrawLead", "withdraw",
] as const satisfies readonly (keyof All)[];

export type TelegramOffWords = Pick<All, (typeof OWN)[number]>;

export const telegramOffWords = (words: All): TelegramOffWords => Object.fromEntries(OWN.map((key) => [key, words[key]])) as TelegramOffWords;
