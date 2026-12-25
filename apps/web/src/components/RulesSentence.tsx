import type { ReactNode } from "react";

import { type Locale, type Messages } from "@/lib/i18n";
import { type PublishedRule, publishedRules } from "@/lib/published-rules";

type T = Pick<Messages, "rules">;

/** The versions this page shows to somebody who makes an account (D-153): sent with the
 * form, so that what is written down is what could be read. */
export function shownToAPerson(rules: readonly PublishedRule[]): Record<string, number> {
  return Object.fromEntries(rules.filter((rule) => rule.holds && (rule.kind === "buyers" || rule.kind === "privacy")).map((rule) => [rule.kind, rule.version]));
}

/** One sentence for whoever makes an account, with links to the terms and the privacy
 * notice; nothing while neither holds. The links open beside the form, so that nothing
 * typed in it is lost. */
function RulesSentence({ rules, lang, t }: { rules: readonly PublishedRule[]; lang: Locale; t: T }) {
  const shown = shownToAPerson(rules);
  const r = t.rules;
  const sentence = shown.buyers ? (shown.privacy ? r.registerBoth : r.registerTerms) : shown.privacy ? r.registerPrivacy : null;
  if (!sentence) return null;
  const link: Record<string, ReactNode> = Object.fromEntries((["buyers", "privacy"] as const).map((kind) => [
    `{${kind}}`,
    <a key={kind} href={`/${lang}/rules/${kind}`} target="_blank" rel="noopener" className="font-semibold text-pine underline">{r.names[kind]}</a>,
  ]));
  return <p className="text-sm">{sentence.split(/(\{buyers\}|\{privacy\})/).map((part) => link[part] ?? part)}</p>;
}

/** For every form that can make an account: the sentence, and the versions in it. */
export async function rulesShown(lang: Locale, t: T): Promise<{ rules: ReactNode; rulesSeen: Record<string, number> }> {
  const published = await publishedRules();
  return { rules: <RulesSentence rules={published} lang={lang} t={{ rules: t.rules }} />, rulesSeen: shownToAPerson(published) };
}
