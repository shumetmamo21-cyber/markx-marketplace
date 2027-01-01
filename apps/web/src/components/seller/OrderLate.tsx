"use client";

import { type ComponentProps, lazy, Suspense } from "react";

// What only some orders need on the shop's page of an order: the answers to a problem (D-176, D-209), and the
// link for the rider while it is on its way (D-161). That page has no room left (D-205), so each comes only with
// an order that has it.
const Answer = lazy(() => import("./ShopProblem").then(({ ShopAnswer }) => ({ default: ShopAnswer })));
const Done = lazy(() => import("./ShopProblem").then(({ ShopDone }) => ({ default: ShopDone })));
const Back = lazy(() => import("./ShopProblem").then(({ GoodsBack }) => ({ default: GoodsBack })));

const Message = lazy(() => import("../ProblemMessageForm").then(({ ProblemMessageForm }) => ({ default: ProblemMessageForm })));
const Photos = lazy(() => import("../PhotoUpload").then(({ PhotoUpload }) => ({ default: PhotoUpload })));

const Rider = lazy(() => import("./RiderLink").then(({ RiderLink }) => ({ default: RiderLink })));

const WAITS = <div className="skeleton h-40" aria-hidden="true" />;

export const ShopAnswer = (props: ComponentProps<typeof Answer>) => <Suspense fallback={WAITS}><Answer {...props} /></Suspense>;
export const ShopDone = (props: ComponentProps<typeof Done>) => <Suspense fallback={WAITS}><Done {...props} /></Suspense>;
export const GoodsBack = (props: ComponentProps<typeof Back>) => <Suspense fallback={WAITS}><Back {...props} /></Suspense>;
export const ProblemMessageForm = (props: ComponentProps<typeof Message>) => <Suspense fallback={WAITS}><Message {...props} /></Suspense>;
export const PhotoUpload = (props: ComponentProps<typeof Photos>) => <Suspense fallback={WAITS}><Photos {...props} /></Suspense>;
export const RiderLink = (props: ComponentProps<typeof Rider>) => <Suspense fallback={WAITS}><Rider {...props} /></Suspense>;
