"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { type MouseEvent, useCallback, useEffect, useRef, useState } from "react";

import { browserApi, errorCode, isConnectionProblem } from "@/lib/api/browser";
import { LOCALE_COOKIE, type Locale, type Messages } from "@/lib/i18n";
import { inLanguage, type MenuCategory, type MenuPerson, menuItems } from "@/lib/side-menu";

import { ProblemNotice } from "./Resilience";

// While the menu is open it has a history entry of its own, at the same
// address, so the phone's back gesture closes the menu instead of leaving
// the page (D-118). Next.js supports window.history.pushState and copies its
// own state into the entry.
const OPEN_ENTRY = "markxMenu";
const MENU_ID = "side-menu";

function menuEntryIsCurrent(): boolean {
  const state: unknown = window.history.state;
  return typeof state === "object" && state !== null && (state as Record<string, unknown>)[OPEN_ENTRY] === true;
}

// Remembered for the next visit, as the language switch does (blueprint I.7).
function rememberLanguage(target: Locale) {
  document.cookie = `${LOCALE_COOKIE}=${target}; path=/; max-age=31536000; samesite=lax`;
}

function plainClick(event: MouseEvent<HTMLAnchorElement>): boolean {
  return event.button === 0 && !event.metaKey && !event.ctrlKey && !event.shiftKey && !event.altKey;
}

const ITEM = "flex min-h-12 items-center px-4 font-semibold hover:bg-mint focus-visible:bg-mint";

// The side menu (D-118): a native modal dialog, so the page behind is inert,
// focus stays inside and Escape closes it. A tap outside it, the close
// button, Escape and the back gesture all close it.
export function SideMenu({ lang, categories, person, signedInAs, t }: {
  lang: Locale;
  categories: MenuCategory[];
  person: MenuPerson;
  signedInAs: string | null;
  t: Messages["menu"];
}) {
  const dialog = useRef<HTMLDialogElement>(null);
  // Whether the menu's history entry is still there to take back.
  const entry = useRef(false);
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState("");
  const pathname = usePathname();
  const router = useRouter();

  const show = () => {
    const element = dialog.current;
    if (!element || element.open) return;
    setFailed("");
    element.showModal();
    setOpen(true);
    window.history.pushState({ [OPEN_ENTRY]: true }, "");
    entry.current = true;
  };

  // Closed by the person (the close button, a tap outside, Escape): the
  // dialog's close event then takes the menu's history entry back.
  const close = useCallback(() => {
    if (dialog.current?.open) dialog.current.close();
  }, []);

  // Leaving through a link or signing out: the next page replaces the
  // menu's entry, so there is nothing to take back.
  const leave = useCallback(() => {
    entry.current = false;
    if (dialog.current?.open) dialog.current.close();
  }, []);

  const onClose = () => {
    setOpen(false);
    if (entry.current) {
      entry.current = false;
      if (menuEntryIsCurrent()) window.history.back();
    }
  };

  useEffect(() => {
    // The back gesture: the menu's entry is no longer the current one.
    const onPopState = () => {
      if (entry.current && !menuEntryIsCurrent()) {
        entry.current = false;
        if (dialog.current?.open) dialog.current.close();
      }
    };
    window.addEventListener("popstate", onPopState);
    return () => window.removeEventListener("popstate", onPopState);
  }, []);

  const follow = (event: MouseEvent<HTMLAnchorElement>, href: string) => {
    if (!plainClick(event)) return;
    if (href === pathname) {
      // Already here: only close the menu.
      event.preventDefault();
      close();
      return;
    }
    leave();
  };

  const switchTo = (event: MouseEvent<HTMLAnchorElement>, target: Locale) => {
    rememberLanguage(target);
    if (!plainClick(event)) return;
    event.preventDefault();
    leave();
    router.replace(inLanguage(target, window.location.pathname, window.location.search));
  };

  const signOut = async () => {
    setBusy(true);
    setFailed("");
    const { error } = await browserApi.POST("/api/v1/auth/sign-out", {});
    setBusy(false);
    if (error && isConnectionProblem(errorCode(error))) return setFailed(errorCode(error));
    leave();
    router.replace(`/${lang}`);
    router.refresh();
  };

  const items = menuItems(lang, person);
  const before = items.filter((item) => item.id !== "help" && item.id !== "signIn" && item.id !== "signOut");
  const after = items.filter((item) => !before.includes(item));
  const link = (href: string, label: string, extra = "") => (
    <Link href={href} replace prefetch={false} onClick={(event) => follow(event, href)} className={`${ITEM} ${extra}`}>
      {label}
    </Link>
  );

  return (
    <>
      <button
        type="button"
        onClick={show}
        aria-haspopup="dialog"
        aria-expanded={open}
        aria-controls={MENU_ID}
        className="inline-flex min-h-12 items-center gap-2 rounded-card px-2 font-semibold text-white hover:bg-white/10"
      >
        <svg aria-hidden="true" viewBox="0 0 24 24" className="h-6 w-6" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round">
          <path d="M4 7h16M4 12h16M4 17h16" />
        </svg>
        <span>{t.button}</span>
      </button>
      <dialog
        ref={dialog}
        id={MENU_ID}
        aria-labelledby={`${MENU_ID}-title`}
        onClose={onClose}
        onCancel={(event) => {
          // Escape: closed the same way as by the close button.
          event.preventDefault();
          close();
        }}
        onClick={(event) => {
          // A tap on the dimmed page around the menu lands on the dialog itself.
          if (event.target === dialog.current) close();
        }}
        className="side-menu m-0 h-dvh max-h-none w-[min(22rem,88vw)] max-w-none bg-white p-0 text-ink"
      >
        <div className="flex h-full flex-col">
          <div className="flex items-center justify-between gap-2 bg-pine px-4 py-1 text-white">
            <h2 id={`${MENU_ID}-title`} className="text-lg font-bold">{t.title}</h2>
            <button type="button" onClick={close} className="inline-flex min-h-12 items-center gap-1 rounded-card px-3 font-semibold hover:bg-white/10 focus-visible:outline-white">
              <svg aria-hidden="true" viewBox="0 0 24 24" className="h-5 w-5" fill="none" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round">
                <path d="M6 6l12 12M18 6L6 18" />
              </svg>
              <span>{t.close}</span>
            </button>
          </div>
          {signedInAs ? <p className="border-b border-line bg-mint px-4 py-2 text-sm font-semibold text-pine">{signedInAs}</p> : null}
          <nav aria-labelledby={`${MENU_ID}-title`} className="flex-1 overflow-y-auto overscroll-contain pb-[env(safe-area-inset-bottom)]">
            <section aria-labelledby={`${MENU_ID}-categories`} className="border-b border-line py-2">
              <h3 id={`${MENU_ID}-categories`} className="px-4 py-2 text-sm font-bold uppercase tracking-wide text-slate">{t.categories}</h3>
              {categories.length === 0 ? <p className="px-4 pb-2 text-slate">{t.categoriesNone}</p> : null}
              <ul>
                {categories.map((category) => (
                  <li key={category.slug}>
                    <Link
                      href={category.href}
                      replace
                      prefetch={false}
                      onClick={(event) => follow(event, category.href)}
                      style={{ paddingInlineStart: `${1 + category.depth * 1.25}rem` }}
                      className={`flex min-h-12 items-center pe-4 hover:bg-mint focus-visible:bg-mint ${category.depth === 0 ? "font-semibold" : ""}`}
                    >
                      {category.name}
                    </Link>
                  </li>
                ))}
              </ul>
            </section>
            <ul className="border-b border-line py-2">
              {before.map((item) => <li key={item.id}>{link(item.href ?? `/${lang}`, t[item.id])}</li>)}
            </ul>
            <section aria-labelledby={`${MENU_ID}-language`} className="border-b border-line py-2">
              <h3 id={`${MENU_ID}-language`} className="px-4 py-2 text-sm font-bold uppercase tracking-wide text-slate">{t.language}</h3>
              <ul>
                {(["en", "am"] as const).map((code) => (
                  <li key={code}>
                    <a
                      href={inLanguage(code, pathname)}
                      hrefLang={code}
                      lang={code}
                      aria-current={code === lang ? "true" : undefined}
                      onClick={(event) => (code === lang ? (event.preventDefault(), close()) : switchTo(event, code))}
                      className={`${ITEM} justify-between gap-2`}
                    >
                      <span>{code === "en" ? t.english : t.amharic}</span>
                      {code === lang ? (
                        <svg aria-hidden="true" viewBox="0 0 16 16" className="h-4 w-4 text-highland"><path d="M3 8l3 3 7-7" fill="none" stroke="currentColor" strokeWidth="2" /></svg>
                      ) : null}
                    </a>
                  </li>
                ))}
              </ul>
            </section>
            <ul className="py-2">
              {after.map((item) => (
                <li key={item.id}>
                  {item.id === "signOut" ? (
                    <button type="button" disabled={busy} onClick={() => void signOut()} className={`${ITEM} w-full text-left disabled:opacity-60`}>
                      {t.signOut}
                    </button>
                  ) : (
                    link(item.href ?? `/${lang}`, t[item.id])
                  )}
                </li>
              ))}
            </ul>
            {failed ? <ProblemNotice code={failed} retry={() => void signOut()} busy={busy} className="px-4 pb-4 text-sm font-semibold text-clay" /> : null}
          </nav>
        </div>
      </dialog>
    </>
  );
}
