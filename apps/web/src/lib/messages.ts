import "server-only";

import { named } from "./brand";
import type { Locale, Messages } from "./i18n";

const loaders: Record<Locale, () => Promise<Messages>> = {
  am: () => import("../../messages/am.json").then((module) => module.default),
  en: () => import("../../messages/en.json").then((module) => module.default),
};
const read: Partial<Record<Locale, Promise<Messages>>> = {};

/** The messages of a language, with the name of the marketplace in them (D-196). */
export function getMessages(locale: Locale): Promise<Messages> {
  return (read[locale] ??= loaders[locale]().then(named));
}
