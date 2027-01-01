// The words that stand at a field when something in it is not right (D-211). They come by themselves, once
// somebody needs them: the pages with the most forms have no room to carry them.
import type { Messages } from "./i18n";

/** The refusals of a service that are about one field: those of apps/api/markx/core/at_the_field.py; a test
 * holds the two together. */
export const SAID = [
  "phone_invalid", "email_invalid", "name_required", "password_too_short", "password_too_long",
  "password_too_easy", "account_password_required", "current_password_required", "telegram_code_six_digits",
  "title_required", "description_required", "restricted_goods", "price_invalid", "stock_invalid",
  "stock_or_made_to_order", "made_to_order_days_invalid", "digital_link_invalid", "choices_word_missing",
  "category_inactive", "tin_invalid", "tin_required", "store_name_invalid", "store_name_ours",
  "store_slug_invalid", "payment_name_invalid", "telebirr_number_invalid", "account_number_invalid",
  "bill_payment_amount", "bill_payment_day", "payment_reference_invalid", "place_name_required",
  "town_unknown", "question_leads_elsewhere", "request_words_personal", "courier_phone_invalid",
  "arrives_on_invalid", "ready_by_invalid", "ready_by_required", "reason_required", "away_day_out_of_range",
  "choices_missing", "choices_too_many", "choice_twice", "choice_word_invalid", "hours_end_before_begin",
  "hours_break_half", "hours_break_outside", "delivery_fee_too_high", "digital_key_required", "buyer_note_too_long", "buyer_note_required", "problem_amount",
] as const satisfies readonly (keyof Messages["apiErrors"])[];

export type FieldWords = { kinds: Messages["atField"]; said: Record<string, string> };

export const fieldWords = (t: Messages): FieldWords => ({ kinds: t.atField, said: Object.fromEntries(SAID.map((code) => [code, t.apiErrors[code]])) });
