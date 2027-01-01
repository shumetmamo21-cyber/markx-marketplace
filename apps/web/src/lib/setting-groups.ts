// The settings in groups that open, and the field that finds one by its words, in both languages
// (D-192): 121 cards one under the other were too many for a phone.

/** In the order of the page: how the names of the settings of each group begin. The first that fits
 * counts, so what is narrower stands first. */
const BEGINS = {
  shops: ["sellers."],
  products: ["offers.", "images.", "search."],
  orders: ["orders.", "disputes."],
  delivery: ["delivery."],
  guests: ["guest_checkout.", "risk."],
  bills: ["billing.", "payments."],
  reviews: ["reviews.", "questions."],
  contact: ["support.", "staff.", "telegram.", "phone.", "app.", "notifications.failure_", "notifications.stale_"],
  staffSignIn: ["auth.staff_"],
  email: ["email.", "auth.email_"],
  sms: ["sms.", "auth.sms_", "auth.otp_", "notifications.sms_"],
  signIn: ["auth."],
  kept: ["retention."],
} as const;
export type SettingGroup = keyof typeof BEGINS;
export const SETTING_GROUPS = Object.keys(BEGINS) as SettingGroup[];

/** The group of a setting. One that nobody has put into a group stands with the messages and the
 * contact, and a test names it. */
export function groupOf(key: string): SettingGroup {
  return SETTING_GROUPS.find((group) => BEGINS[group].some((begins) => key.startsWith(begins))) ?? "contact";
}
export const hasGroup = (key: string): boolean => Object.values(BEGINS).flat().some((begins) => key.startsWith(begins));

// Letters that are spoken alike are typed alike: as the search of MarkX has it (`core/ethiopic.py`).
const SAME_SOUND: readonly [from: number, to: number][] = [[0x1210, 0x1200], [0x1280, 0x1200], [0x1220, 0x1230], [0x12d0, 0x12a0], [0x1340, 0x1338]];

/** Words as they are compared: small letters, one letter for each sound, no signs between them. */
export function plain(words: string): string {
  return [...words.normalize("NFC").toLowerCase()]
    .map((letter) => {
      const at = letter.codePointAt(0)!;
      const row = SAME_SOUND.find(([from]) => at >= from && at < from + 8);
      const code = row ? at - row[0] + row[1] : at;
      return String.fromCodePoint(code === 0x1203 ? 0x1200 : code === 0x12a3 ? 0x12a0 : code);
    })
    .join("")
    .replace(/[^\p{L}\p{N}]+/gu, " ")
    .trim();
}

/** Whether every word that was typed, or a part of it, stands in `words` (which are plain already). */
export function says(words: string, typed: string): boolean {
  return plain(typed).split(" ").every((one) => words.includes(one));
}
