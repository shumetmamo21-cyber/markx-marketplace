// What is sent again after a lost connection arrives once (D-128): a message
// about a problem, a photo of it, a product a shop suggests. As with an order
// (D-100) the page sends a key along, and the API knows the same key again.
// The key belongs to what is sent: the same thing once more has the same key,
// and anything else is a new thing with a key of its own, so nothing somebody
// changed before "Try again" is lost.

export type SendOnce = {
  /** The key for `what`, which says in full what is sent. */
  keyFor: (what: string) => string;
  /** It has arrived: the same words once more are the next message. */
  arrived: () => void;
};

/** One form's own keys. Kept in the form's state, so for as long as it is open. */
export function sendOnce(make: () => string = () => crypto.randomUUID().replaceAll("-", "")): SendOnce {
  let last: { what: string; key: string } | null = null;
  return {
    keyFor(what) {
      if (last?.what !== what) last = { what, key: make() };
      return last.key;
    },
    arrived() {
      last = null;
    },
  };
}

/** Which file it is, as far as a browser tells: the same one, chosen again,
 * reads the same. */
export function whichFile(file: FormDataEntryValue | null): string {
  return file instanceof File ? `${file.name} ${file.size} ${file.lastModified}` : "";
}
