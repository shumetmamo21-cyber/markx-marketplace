"use client";

import { type ComponentProps, lazy, Suspense } from "react";

// Taking a Telegram account off for good (D-135) is for whoever has one. The account page is nearly full, so
// this form comes only with such an account.
const Off = lazy(() => import("./TelegramOff").then(({ TelegramOff }) => ({ default: TelegramOff })));

export const TelegramOff = (props: ComponentProps<typeof Off>) => <Suspense fallback={<div className="skeleton h-14" aria-hidden="true" />}><Off {...props} /></Suspense>;
