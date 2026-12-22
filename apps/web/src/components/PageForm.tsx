"use client";

import { useRouter } from "next/navigation";
import { type ComponentProps, type FormEvent, useTransition } from "react";

import { askedFor, shapeOf, stepOfItsOwn } from "@/lib/opening";

import { useOpening } from "./Opening";

type Props = Omit<ComponentProps<"form">, "action" | "method" | "onSubmit"> & { action: string; /** The page that comes is this one: it keeps its place. */ stay?: boolean };

/** A form that asks for a page by its address: a search, the filters, an area
 * (D-123). Without a script it is a plain form. With one, the page comes as
 * through a `PageLink`: the header stays and the shape of what is coming
 * shows at once. */
export function PageForm({ action, stay = false, ...rest }: Props) {
  const router = useRouter();
  const [pending, start] = useTransition();
  useOpening(pending, shapeOf(action));
  const send = (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const form = event.currentTarget;
    const address = askedFor(action, new FormData(form));
    // A phone's keyboard would stay over the answer.
    if (document.activeElement instanceof HTMLElement && form.contains(document.activeElement)) document.activeElement.blur();
    stepOfItsOwn(address);
    start(() => router.replace(address, { scroll: !stay }));
  };
  return <form {...rest} action={action} method="get" onSubmit={send} />;
}
