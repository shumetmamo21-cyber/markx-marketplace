"use client";

import { type ReactNode, useEffect, useState } from "react";

import { fill } from "@/lib/i18n";
import { plain, says } from "@/lib/setting-groups";
import { CARD, FIELD } from "@/lib/ui";

import { FoldTitle } from "../Fold";

export type SettingInGroup = { key: string; /** Its name and its words in both languages, plain. */ words: string; card: ReactNode };
export type SettingsGroup = { id: string; name: string; settings: SettingInGroup[] };

/** The settings in groups that open, and a field that finds one by its words, in both languages
 * (D-192). A card that does not fit is hidden and not gone: what was typed in it stays. A link to one
 * setting (`#its.name`) opens its group. The field is the first thing on the page; what stands
 * between it and the groups (`children`) makes room while something is looked for (D-200). */
export function FindSetting({ groups, children, childrenWords = "", t }: { groups: SettingsGroup[]; children?: ReactNode; /** By what those are found too, plain (D-206). */ childrenWords?: string; t: { label: string; hint: string; found: string; none: string } }) {
  const [typed, setTyped] = useState("");
  const [open, setOpen] = useState<ReadonlySet<string>>(new Set());
  // While something is looked for every group that has it is open, but for those that were closed since.
  const [shut, setShut] = useState<ReadonlySet<string>>(new Set());
  const [wanted, setWanted] = useState<string | null>(null);
  useEffect(() => {
    const follow = () => {
      const key = window.location.hash.slice(1);
      const group = groups.find((one) => one.settings.some((setting) => setting.key === key));
      if (!group) return;
      setTyped("");
      setOpen((before) => new Set(before).add(group.id));
      setWanted(key);
    };
    follow();
    window.addEventListener("hashchange", follow);
    return () => window.removeEventListener("hashchange", follow);
    // The groups are the same for as long as the page is open; saving one setting makes new cards.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  // Once its group is open: before that it has no place on the page.
  useEffect(() => {
    if (wanted) document.getElementById(wanted)?.scrollIntoView({ block: "start" });
  }, [wanted]);
  const asked = plain(typed) !== "";
  const fits = (setting: SettingInGroup) => !asked || says(setting.words, typed);
  const childrenFit = Boolean(children) && asked && childrenWords !== "" && says(childrenWords, typed);
  const found = groups.reduce((sum, group) => sum + group.settings.filter(fits).length, 0) + (childrenFit ? 1 : 0);
  return (
    <div className="space-y-3">
      <label className="block max-w-xl space-y-1">
        <span className="block font-semibold">{t.label}</span>
        <input type="search" value={typed} onChange={(event) => { setTyped(event.target.value); setShut(new Set()); }} autoComplete="off" autoCapitalize="none" enterKeyHint="search" className={FIELD} data-find-setting="" />
        <span className="block text-sm text-slate">{t.hint}</span>
      </label>
      <p role="status" className={asked ? "font-semibold" : "sr-only"}>{asked ? (found ? fill(t.found, { count: found }) : t.none) : ""}</p>
      {children ? <div hidden={asked && !childrenFit}>{children}</div> : null}
      {groups.map((group) => {
        const count = group.settings.filter(fits).length;
        return (
          <details
            key={group.id}
            hidden={count === 0}
            open={asked ? !shut.has(group.id) : open.has(group.id)}
            onToggle={(event) => {
              const now = event.currentTarget.open;
              // Those that are named here: the closed ones of a search, and otherwise the open ones.
              const [named, change] = asked ? [shut, setShut] as const : [open, setOpen] as const;
              if ((named.has(group.id) !== asked) === now) return;
              change((before) => (before.has(group.id) ? new Set([...before].filter((id) => id !== group.id)) : new Set(before).add(group.id)));
            }}
            className={CARD}
            data-group={group.id}
          >
            <FoldTitle className="px-4">{group.name} <span className="font-normal text-slate">({count})</span></FoldTitle>
            <ul className="space-y-3 p-3 pt-0">
              {group.settings.map((setting) => (
                <li key={setting.key} id={setting.key} hidden={!fits(setting)} className="scroll-mt-24 space-y-2 rounded-card border border-line bg-white p-4">
                  {setting.card}
                </li>
              ))}
            </ul>
          </details>
        );
      })}
    </div>
  );
}
