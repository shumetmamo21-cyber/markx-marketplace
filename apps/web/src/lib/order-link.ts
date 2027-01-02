/** The same link as "Keep your order" needs it (D-167). In a file of its own: it comes with the last step, and the checkout is full (D-215). */
export function orderLink(href: string, code: string) {
  const { pathname, searchParams } = new URL(href, "https://markx.invalid");
  return { id: pathname.split("/").at(-1)!, expires: Number(searchParams.get("expires")), signature: searchParams.get("signature") ?? "", href, code };
}
