import type { Locale } from "./i18n";
import { insidePage } from "./inside";

/** The same on the site, for an owner who has no Telegram (D-212). */
export const siteForShops = (origin: string, lang: Locale) => `${origin}/${lang}/seller`;

/** The link for shop owners (D-211): to the application, inside Telegram once the bot is prepared for it
 * (D-202), and on the site until then. The same one stands in the QR code and in the words to send. */
export function linkForShops(origin: string, lang: Locale, bot: string | null | undefined): string {
  const path = `/${lang}/seller`;
  return insidePage(bot, path) ?? siteForShops(origin, lang);
}
