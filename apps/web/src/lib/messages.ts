import "server-only";

import { cache } from "react";

import { serverApi } from "./api/server";
import { named } from "./brand";
import type { Locale, Messages } from "./i18n";
import { withoutTelegram } from "./without-telegram";

const loaders: Record<Locale, () => Promise<Messages>> = {
  am: () => import("../../messages/am.json").then((module) => module.default),
  en: () => import("../../messages/en.json").then((module) => module.default),
};
const read: Partial<Record<Locale, Promise<Messages>>> = {};
const plain: Partial<Record<Locale, Promise<Messages>>> = {};

/** Whether this server has Telegram switched off (D-200). Asked once for a page, and kept for some
 * seconds for all of them (`same-for-all.ts`). When the API cannot be asked, it is as usual. */
const telegramIsOff = cache(async (): Promise<boolean> => {
  try {
    const { data } = await (await serverApi()).GET("/api/v1/auth/methods", {});
    return data?.telegram === false;
  } catch {
    return false;
  }
});

/** The messages of a language, with the name of the marketplace in them (D-196), and without a word
 * that sends somebody to Telegram where it is switched off (D-200). */
export async function getMessages(locale: Locale): Promise<Messages> {
  const all = (read[locale] ??= loaders[locale]().then(named));
  return (await telegramIsOff()) ? (plain[locale] ??= all.then(withoutTelegram)) : all;
}
