"use client";

import { useSyncExternalStore } from "react";

import { browserApi, errorCode } from "./api/browser";

// What a reader of the Amharic said and MarkX does not have yet (D-157). It stands here and
// not in the text's own card, so that nothing is lost when the reader goes on to the next
// chapter while an answer is on its way, changes the language, or closes the page. A reader
// with a link has it on the phone until it has arrived; staff only while the page is open,
// because other people use their computer too.

export type Answer = { verdict: "right" | "better"; better: string | null };
type State = {
  /** Said and not arrived, or (`typing`) written and not sent. */
  readonly kept: Readonly<Record<string, Answer & { typing?: true }>>;
  readonly onWay: Readonly<Record<string, true>>;
  /** Why it did not arrive. */
  readonly failed: Readonly<Record<string, string>>;
  readonly arrived: Readonly<Record<string, Answer>>;
};

const KEY = "markx_reading_unsent";
const NOTHING: State = { kept: {}, onWay: {}, failed: {}, arrived: {} };
const listeners = new Set<() => void>();
let state = NOTHING;
let begun: "link" | "staff" | null = null;

const without = <T,>(all: Readonly<Record<string, T>>, hash: string): Record<string, T> => Object.fromEntries(Object.entries(all).filter(([one]) => one !== hash));

function change(next: Partial<State>): void {
  state = { ...state, ...next };
  if (begun === "link" && next.kept) {
    try {
      if (Object.keys(state.kept).length) localStorage.setItem(KEY, JSON.stringify(state.kept));
      else localStorage.removeItem(KEY);
    } catch {
      // No room on the phone: it is still here while the page is open.
    }
  }
  for (const tell of listeners) tell();
}

/** What the phone kept, and nothing that is no answer. */
export function keptOn(raw: string | null): State["kept"] {
  try {
    const all: unknown = JSON.parse(raw ?? "{}");
    if (typeof all !== "object" || all === null) return {};
    return Object.fromEntries(Object.entries(all as Record<string, Answer & { typing?: true }>).filter(([hash, one]) =>
      /^[0-9a-f]{32}$/.test(hash) && (one?.verdict === "right" ? one.better === null : one?.verdict === "better" && typeof one.better === "string")));
  } catch {
    return {};
  }
}

/** Whose answers these are; before anything is shown. */
export function beginAnswers(staff: boolean): void {
  const who = staff ? "staff" : "link";
  if (begun === who) return;
  begun = who;
  state = NOTHING;
  if (staff) return;
  try {
    const kept = keptOn(localStorage.getItem(KEY));
    state = { ...NOTHING, kept, failed: Object.fromEntries(Object.entries(kept).filter(([, one]) => !one.typing).map(([hash]) => [hash, "network_unavailable"])) };
  } catch {
    // no storage, so nothing was kept
  }
  for (const tell of listeners) tell();
}

const subscribe = (tell: () => void) => {
  listeners.add(tell);
  return () => { listeners.delete(tell); };
};
export const useAnswers = (): State => useSyncExternalStore(subscribe, () => state, () => NOTHING);

/** What stands in the box while it is written; null when it is given up. */
export function keepTyped(hash: string, better: string | null): void {
  if (better === null) change({ kept: without(state.kept, hash), failed: without(state.failed, hash) });
  else change({ kept: { ...state.kept, [hash]: { verdict: "better", better, typing: true } }, failed: without(state.failed, hash) });
}

/** Sends one answer; it stays here until MarkX has it. A text that MarkX no longer has takes
 * no answer any more. */
export async function sendAnswer(staff: boolean, hash: string, answer: Answer): Promise<boolean> {
  if (state.onWay[hash]) return false;
  change({ kept: { ...state.kept, [hash]: answer }, onWay: { ...state.onWay, [hash]: true }, failed: without(state.failed, hash) });
  const call = { params: { path: { text_hash: hash } }, body: { verdict: answer.verdict, better: answer.better } };
  const { data, error } = staff ? await browserApi.PUT("/api/v1/admin/amharic/texts/{text_hash}", call) : await browserApi.PUT("/api/v1/reading/texts/{text_hash}", call);
  const onWay = without(state.onWay, hash);
  if (data) change({ onWay, kept: without(state.kept, hash), arrived: { ...state.arrived, [hash]: { verdict: data.verdict, better: data.better ?? null } } });
  else {
    const code = errorCode(error);
    change({ onWay, failed: { ...state.failed, [hash]: code }, ...(code === "reading_text_changed" ? { kept: without(state.kept, hash) } : {}) });
  }
  return Boolean(data);
}

/** Those that did not arrive and stand in no card on the page. */
export const leftBehind = (all: State, shown: readonly string[]): string[] =>
  Object.keys(all.kept).filter((hash) => !all.kept[hash]!.typing && !all.onWay[hash] && all.failed[hash] !== undefined && !shown.includes(hash));

export async function sendAll(staff: boolean, hashes: readonly string[]): Promise<void> {
  for (const hash of hashes) {
    const answer = state.kept[hash];
    if (answer && !answer.typing && !(await sendAnswer(staff, hash, { verdict: answer.verdict, better: answer.better }))) return;
  }
}
