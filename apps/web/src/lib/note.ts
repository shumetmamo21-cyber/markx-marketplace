/** The note a buyer adds to an item made to order (D-114), as the API keeps
 * it (apps/api/markx/orders/models.py): up to 300 characters (PROVISIONAL
 * P-114-7). A module of its own: the add-to-cart button is on every product
 * page and needs only this, not the listing forms (page weight, D-084). */
export const NOTE_MAX_CHARS = 300;

/** The note an item made to order carries, as the API takes it: trimmed, and
 * null when empty. */
export function cleanNote(note: string): string | null {
  const trimmed = note.trim();
  return trimmed ? trimmed.slice(0, NOTE_MAX_CHARS) : null;
}
