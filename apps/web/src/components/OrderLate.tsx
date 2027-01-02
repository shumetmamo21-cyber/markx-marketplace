"use client";

import { type ComponentProps, lazy, Suspense } from "react";

// What only some orders need on their buyer's page: paying for a digital item and getting it (D-132), and the
// review of what has come. That page is nearly full, so each comes only with an order that has it.
const Pay = lazy(() => import("./DigitalPay").then(({ DigitalPay }) => ({ default: DigitalPay })));
const Item = lazy(() => import("./DigitalItem").then(({ DigitalItem }) => ({ default: DigitalItem })));
const Review = lazy(() => import("./ReviewForm").then(({ ReviewForm }) => ({ default: ReviewForm })));

const WAITS = <div className="skeleton h-24" aria-hidden="true" />;

export const DigitalPay = (props: ComponentProps<typeof Pay>) => <Suspense fallback={WAITS}><Pay {...props} /></Suspense>;
export const DigitalItem = (props: ComponentProps<typeof Item>) => <Suspense fallback={WAITS}><Item {...props} /></Suspense>;
export const ReviewForm = (props: ComponentProps<typeof Review>) => <Suspense fallback={WAITS}><Review {...props} /></Suspense>;
