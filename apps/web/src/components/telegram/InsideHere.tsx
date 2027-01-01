import "server-only";

import { headers } from "next/headers";

import type { Locale, Messages } from "@/lib/i18n";
import { getInsideTelegram } from "@/lib/session";

import { Late } from "./Late";

const ERRORS = ["file_not_for_the_chat", "telegram_may_not_write", "telegram_messages_off", "telegram_not_connected", "telegram_unreachable", "rate_limited", "unknown"] as const;

/** What the root layout adds to a page that is open inside Telegram (D-202). */
export async function insideHere(lang: Locale, t: Messages) {
  const errors = Object.fromEntries(ERRORS.map((code) => [code, t.apiErrors[code]])) as Pick<Messages["apiErrors"], (typeof ERRORS)[number]>;
  const known = await getInsideTelegram();
  return <Late name="Inside" props={{ lang, t: { telegramApp: t.telegramApp, apiErrors: errors }, bot: known?.bot ?? null, chat: known?.chat ?? null, old: (await headers()).get("sec-fetch-site") === null }} />;
}
