"use client";

import { type ComponentProps, createElement, type FunctionComponent, type ReactNode, useEffect, useState } from "react";

type Pieces = typeof import("./pieces");
type Props = { [Name in keyof Pieces]: { name: Name; props: ComponentProps<Pieces[Name]> } }[keyof Pieces];

/** A part of the page that only stands there inside Telegram (D-202). It comes by itself, so that no
 * other page carries it: written into the page, Next.js would send it with every one. On a poor
 * connection it is asked for until it is there; `children` stands in its place. */
export function Late({ name, props, children }: Props & { children?: ReactNode }) {
  const [pieces, set] = useState<Pieces>();
  useEffect(() => {
    const load = () => void import("./pieces").then(set, () => setTimeout(load, 3e3));
    load();
  }, []);
  return pieces ? createElement(pieces[name] as FunctionComponent<object>, props) : children;
}
