"use client";

import { usePathname, useSearchParams } from "next/navigation";
import { useEffect, useState } from "react";

import { PageLink } from "./PageLink";

/** `lang`: the name's own language, where it is not the page's (D-150). */
type Suggestion = { name: string; slug: string; lang?: string | null };

// The search field with product suggestions as the person types (blueprint
// D.8: suggestions from two letters). The form around it still works without
// script; the suggestions are links straight to the product. On the page of
// results it holds the words that were searched, to mend or to add to.
export function SearchBox({ lang, labels }: { lang: string; labels: { label: string; placeholder: string; suggestions: string } }) {
  const here = usePathname();
  const searched = useSearchParams().get("q") ?? "";
  const asked = here === `/${lang}/search` ? searched : "";
  const [value, setValue] = useState(asked);
  const [items, setItems] = useState<Suggestion[]>([]);
  const [open, setOpen] = useState(false);
  const [typed, setTyped] = useState(false);
  const [typing, setTyping] = useState(false);
  // The header stays from page to page: another page, other words. Who is
  // typing again by the time it comes keeps theirs.
  const place = `${here}?${asked}`;
  const [settled, setSettled] = useState(place);
  if (place !== settled) {
    setSettled(place);
    if (!typing) {
      setValue(asked);
      setTyped(false);
      setItems([]);
      setOpen(false);
    }
  }
  const words = value.trim();
  const suggesting = typed && words.length >= 2;

  useEffect(() => {
    if (!suggesting) return;
    const controller = new AbortController();
    const timer = setTimeout(async () => {
      try {
        const response = await fetch(`/api/v1/search/suggest?q=${encodeURIComponent(words)}&lang=${lang}`, { signal: controller.signal });
        if (response.ok) setItems(((await response.json()) as Suggestion[]).slice(0, 8));
      } catch {
        // A suggestion that does not arrive is no loss: the search still works.
      }
    }, 250);
    return () => {
      clearTimeout(timer);
      controller.abort();
    };
  }, [suggesting, words, lang]);

  const shown = suggesting && items.length > 0;
  return (
    <div
      className="relative min-w-0 flex-1"
      onBlur={(event) => {
        // Not when the keyboard only goes on to the suggestions.
        if (!event.currentTarget.contains(event.relatedTarget)) setTimeout(() => setOpen(false), 150);
      }}
    >
      <label htmlFor="q" className="sr-only">{labels.label}</label>
      <input
        id="q"
        name="q"
        type="search"
        value={value}
        onChange={(event) => {
          setTyped(true);
          setValue(event.target.value);
          setOpen(true);
          // Too short for any suggestion: those of the words before are over,
          // and never stand under the next ones until theirs arrive (D-128).
          if (event.target.value.trim().length < 2) setItems([]);
        }}
        onFocus={() => {
          setTyping(true);
          setOpen(true);
        }}
        onBlur={() => setTyping(false)}
        onKeyDown={(event) => {
          if (event.key === "Escape") setOpen(false);
        }}
        placeholder={labels.placeholder}
        autoComplete="off"
        enterKeyHint="search"
        // Only while the list exists: a reference to a missing element is
        // invalid ARIA (axe: aria-valid-attr-value, D-100).
        aria-controls={shown ? "q-suggestions" : undefined}
        className="min-h-12 w-full min-w-0 rounded-l-card border border-transparent text-ellipsis bg-white px-4 text-base text-ink placeholder:text-slate"
      />
      {shown ? (
        // Hidden, not gone: the link just tapped still shows that its page is
        // on the way.
        <ul id="q-suggestions" aria-label={labels.suggestions} hidden={!open} className="absolute inset-x-0 top-full z-30 mt-1 overflow-hidden rounded-card border border-line bg-white text-ink shadow-raised">
          {items.map((item) => (
            <li key={item.slug}>
              {/* Fetched when pressed, not one page for every suggestion shown (D-084). */}
              <PageLink href={`/${lang}/p/${item.slug}`} lang={item.lang ?? undefined} className="flex min-h-12 items-center px-4 hover:bg-mint focus:bg-mint">{item.name}</PageLink>
            </li>
          ))}
        </ul>
      ) : null}
    </div>
  );
}
