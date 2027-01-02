import type { ErrorTexts, Messages } from "./i18n";

/** Every refusal that a new product of a shop's own, or a new offer, can come back with, and what any
 * request can meet: only these go to the browser with the two forms, because their pages are nearly
 * full (D-084). The test holds the list to the API's own code. */
export const LISTING_ERRORS = [
  "alias_empty", "alias_exists", "alias_not_found", "amount_least",
  "amount_unclear", "attribute_belongs_to_variants", "attribute_code_taken", "attribute_not_found",
  "attribute_not_in_category", "attribute_required", "attribute_value_invalid", "brand_exists",
  "brand_not_found", "category_inactive", "category_not_found", "category_slug_taken",
  "choice_count_missing", "choice_twice", "choice_word_invalid", "choices_invalid",
  "choices_missing", "choices_not_digital", "choices_too_many", "choices_word_missing",
  "conflict_of_interest", "conflict_own_account", "conflict_own_order", "conflict_own_submission",
  "delivery_option_required", "description_required", "digital_by_the_piece", "digital_delivery_invalid", "digital_file_empty",
  "digital_file_missing", "digital_file_not_accepted", "digital_file_too_large", "digital_file_type",
  "digital_is_new", "digital_link_invalid", "digital_link_not_accepted", "digital_listing_only",
  "digital_not_carried", "digital_not_made_to_order", "handmade_listing_only", "image_already_removed",
  "image_empty", "image_not_a_photo", "image_not_found", "image_order_invalid",
  "image_too_large", "image_too_many_pixels", "last_photo", "listing_has_one_version",
  "listing_not_editable", "listing_not_found", "made_to_order_days_invalid", "made_to_order_listing_only", "most_per_order", "most_per_order_invalid",
  "merge_into_self", "merge_target_not_approved", "network_unavailable", "no_offer_for_product",
  "not_authenticated", "offer_exists", "offer_removed_by_staff", "option_code_taken",
  "option_not_found", "options_not_allowed", "options_required", "order_not_found",
  "own_account", "own_store", "permission_denied", "photo_file_missing",
  "photo_required", "pictures_busy", "price_invalid", "problem_already_resolved",
  "problem_not_found", "product_already_merged", "product_has_offers", "product_is_a_listing",
  "product_not_approvable", "product_not_editable", "product_not_found", "product_photo_required",
  "rate_limited", "restricted_goods", "seller_closed", "seller_not_active",
  "seller_not_found", "seller_session_required", "server_unavailable", "slug_exhausted",
  "slug_required", "status_invalid", "stock_below_reserved", "stock_invalid",
  "stock_or_made_to_order", "storage_unavailable", "term_empty", "term_exists",
  "term_not_found", "title_required", "too_many_images", "too_many_photos",
  "too_many_variants", "unknown", "used_goods_need_level_two", "validation_failed",
  "variant_duplicate", "variant_not_found", "variants_inconsistent",
] as const satisfies readonly (keyof Messages["apiErrors"])[];

export type ListingErrors = Pick<Messages["apiErrors"], (typeof LISTING_ERRORS)[number]> & ErrorTexts["apiErrors"];

export function listingErrors(t: Pick<Messages, "apiErrors">): ListingErrors {
  return Object.fromEntries(LISTING_ERRORS.map((code) => [code, t.apiErrors[code]])) as ListingErrors;
}
