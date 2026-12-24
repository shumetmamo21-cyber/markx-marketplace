"use client";

import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { type MouseEvent, useCallback, useEffect, useRef, useState, useTransition } from "react";

import { accountHref } from "@/lib/account-parts";
import { browserApi, errorCode, hasSignedOut } from "@/lib/api/browser";
import { forgetDrafts } from "@/lib/draft-key";
import { forgetKey } from "@/lib/guest-order";
import { LOCALE_COOKIE, type Locale, type Messages } from "@/lib/i18n";
import { CART, CHECK, CLOSE, HELP, LEAVE, NEXT, PERSON, RECEIPT, SHOP } from "@/lib/icons";
import { shapeOf } from "@/lib/opening";
import { inLanguage, type MenuCategory, type MenuItemId, type MenuPerson, menuItems } from "@/lib/side-menu";

import { Icon } from "./Icon";
import { Opening, useOpening } from "./Opening";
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

const ITEM = "flex min-h-12 items-center gap-3 px-4 font-semibold hover:bg-mint focus-visible:bg-mint";
const ICONS: Record<MenuItemId, string> = { account: PERSON, orders: RECEIPT, cart: CART, becomeSeller: SHOP, yourShop: SHOP, help: HELP, signIn: PERSON, signOut: LEAVE };

// The side menu (D-118): a native modal dialog, so the page behind is inert,
// focus stays inside and Escape closes it. A tap outside it, the close
// button, Escape and the back gesture all close it.
export function SideMenu({ lang, categories, person, shopHref, signedInAs, t }: {
  lang: Locale;
  categories: MenuCategory[];
  person: MenuPerson;
  /** The seller centre of this person's shop, if they have one. */
  shopHref: string | null;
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
  const [moving, start] = useTransition();
  useOpening(moving, shapeOf(pathname));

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
    if (href === (href.includes("?") ? `${pathname}${window.location.search}` : pathname)) {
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
    start(() => router.replace(inLanguage(target, window.location.pathname, window.location.search)));
  };

  const signOut = async () => {
    setBusy(true);
    setFailed("");
    const { error } = await browserApi.POST("/api/v1/auth/sign-out", {});
    setBusy(false);
    if (!hasSignedOut(error)) return setFailed(errorCode(error));
    forgetKey();
    forgetDrafts();
    leave();
    router.replace(`/${lang}`);
    router.refresh();
  };

  const items = menuItems(lang, person);
  const before = items.filter((item) => item.id !== "help" && item.id !== "signIn" && item.id !== "signOut");
  const after = items.filter((item) => !before.includes(item));
  // Your account opens on its short list of parts, your shop on its summary
  // (D-124); the rest where they always did.
  const opens = (id: MenuItemId, href: string | null) => (id === "account" ? accountHref(lang, "menu") : id === "yourShop" && shopHref ? shopHref : (href ?? `/${lang}`));
  const link = (id: MenuItemId, href: string) => (
    <Link href={href} replace prefetch={false} onClick={(event) => follow(event, href)} className={ITEM}>
      <Icon d={ICONS[id]} className="h-5 w-5 text-highland" />
      {t[id]}
      <Opening page={shapeOf(href)} />
    </Link>
  );

  return (
    <>
      {/* Three lines and no word beside them (the founder, D-123): the name is
          for screen readers. */}
      <button
        type="button"
        onClick={show}
        aria-label={t.button}
        aria-haspopup="dialog"
        aria-expanded={open}
        aria-controls={MENU_ID}
        className="inline-flex min-h-12 min-w-12 items-center justify-center rounded-card text-white hover:bg-white/10"
      >
        <Icon d="M4 7h16M4 12h16M4 17h16" className="h-7 w-7" />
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
              <Icon d={CLOSE} />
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
                      className={`flex min-h-12 items-center justify-between gap-2 pe-4 hover:bg-mint focus-visible:bg-mint ${category.depth === 0 ? "font-semibold" : ""}`}
                    >
                      {category.name}
                      {category.depth === 0 ? <Icon d={NEXT} className="h-4 w-4 text-slate" /> : null}
                      <Opening page="results" />
                    </Link>
                  </li>
                ))}
              </ul>
            </section>
            <ul className="border-b border-line py-2">
              {before.map((item) => <li key={item.id}>{link(item.id, opens(item.id, item.href))}</li>)}
            </ul>
            <section aria-labelledby={`${MENU_ID}-language`} className="border-b border-line py-2">
              <h3 id={`${MENU_ID}-language`} className="px-4 py-2 text-sm font-bold uppercase tracking-wide text-slate">{t.language}</h3>
              <ul>
                {(["en", "am"] as const).map((code) => (
                  <li key={code}>
                    <a
                      // With the page's search or part, also in a new tab.
                      href={inLanguage(code, pathname, open ? window.location.search : "")}
                      hrefLang={code}
                      lang={code}
                      aria-current={code === lang ? "true" : undefined}
                      onClick={(event) => (code === lang ? (event.preventDefault(), close()) : switchTo(event, code))}
                      className={`${ITEM} justify-between`}
                    >
                      <span>{code === "en" ? t.english : t.amharic}</span>
                      {code === lang ? (
                        <Icon d={CHECK} className="h-5 w-5 text-highland" />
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
                      <Icon d={LEAVE} className="h-5 w-5 text-highland" />
                      {t.signOut}
                    </button>
                  ) : (
                    link(item.id, opens(item.id, item.href))
                  )}
                </li>
              ))}
            </ul>
            {failed ? <ProblemNotice code={failed} always retry={() => void signOut()} busy={busy} className="px-4 pb-4 text-sm font-semibold text-clay" /> : null}
          </nav>
        </div>
      </dialog>
    </>
  );
}
