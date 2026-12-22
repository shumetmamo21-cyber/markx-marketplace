"use client";

import Link from "next/link";
import type { ComponentProps } from "react";

import { shapeOf, stepOfItsOwn } from "@/lib/opening";

import { Opening } from "./Opening";

type Props = Omit<ComponentProps<typeof Link>, "href" | "prefetch" | "replace" | "onNavigate"> & { href: string };

/** A link from one page of the shop to another (D-123). At the tap the screen
 * shows the shape of the page that is coming, and the phone's Back then takes
 * back the tap. The page is fetched when it is asked for, never ahead: many
 * links are on the screen at once (D-084). */
export function PageLink({ href, children, ...rest }: Props) {
  return (
    <Link {...rest} href={href} prefetch={false} replace onNavigate={() => stepOfItsOwn(href)}>
      {children}
      <Opening page={shapeOf(href)} />
    </Link>
  );
}
