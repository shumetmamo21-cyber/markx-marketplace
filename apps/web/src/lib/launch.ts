import type { components } from "./api/schema";
import { formatDate } from "./format";
import { fill, type Locale, type Messages } from "./i18n";

type Mark = components["schemas"]["LaunchMarkOut"];
type Fact = components["schemas"]["LaunchFactOut"];

/** The page of the staff area on which a next step is made, where there is one. */
export const PAGE_OF: Record<string, [path: string, label: (t: Messages) => string]> = {
  rules: ["rules", (t) => t.admin.navRules],
  lawyer: ["rules", (t) => t.admin.navRules],
  second_admin: ["staff", (t) => t.admin.navStaff],
  read: ["amharic", (t) => t.admin.navReading],
  corrections: ["amharic/corrections", (t) => t.admin.navReading],
  shops: ["sellers", (t) => t.admin.navSellers],
  products: ["shops-to-call", (t) => t.admin.navToCall],
  neighbourhoods: ["delivery", (t) => t.admin.navDelivery],
  wanted: ["asked-for", (t) => t.admin.navAsked],
  orders: ["orders", (t) => t.admin.navOrders],
};

/** One fact in words: what is so, what is not, or that MarkX cannot tell. */
export function factWords(t: Messages, lang: Locale, fact: Fact): string {
  const words: Record<string, string> = t.launch;
  const said = words[`fact_${fact.key}_${fact.yes ? "yes" : fact.yes === false ? "no" : "unknown"}`] ?? words[`fact_${fact.key}`] ?? fact.key;
  const kinds: Record<string, string> = t.rules.names;
  const text = fill(said, { have: (fact.have ?? 0).toLocaleString("en"), of: (fact.of ?? 0).toLocaleString("en"), day: fact.day ? formatDate(fact.day, lang) : "" });
  return fact.missing.length ? `${text} ${fill(t.launch.missing, { names: fact.missing.map((kind) => kinds[kind] ?? kind).join(lang === "am" ? "፣ " : ", ") })}` : text;
}

/** The next step of a mark that is not done, in one sentence, with its page. */
export function nextStep(t: Messages, lang: Locale, mark: Mark): { words: string; page: { href: string; label: string } | null } {
  const words: Record<string, string> = t.launch;
  const key = mark.next ?? "";
  const open = mark.facts.find((fact) => fact.key === key)?.yes === null;
  const page = PAGE_OF[key];
  return { words: (open ? words[`next_${key}_unknown`] : undefined) ?? words[`next_${key}`] ?? "", page: page ? { href: `/${lang}/admin/${page[0]}`, label: page[1](t) } : null };
}

/** The words that the buttons and the note need, and no others. */
export function sayWords(t: Messages) {
  const { say, sayIt, note, noteHint, said, takeBack, takeBackAsk, leaveIt, formBack } = t.launch;
  return { launch: { say, sayIt, note, noteHint, said, takeBack, takeBackAsk, leaveIt, formBack }, apiErrors: t.apiErrors };
}
