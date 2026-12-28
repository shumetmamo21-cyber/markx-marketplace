// What the fullest pages load only once somebody needs it (`useLater`): the last step of a checkout with
// the days and the clock of the shops' hours, the check there that a guest is a person, the form for a
// new address on the account page, the search in the list of places (D-180), the place where the phone
// is, and how a photo is made smaller. All in one piece, because each piece of its own costs every page
// 1 KB just to know where to find it.
export { withShrunkPhoto } from "@/lib/shrink-photo";
export { NewAddress } from "./NewAddress";
export { PlaceFinder } from "./PlaceFinder";
export { PlaceNow } from "./PlaceNow";
export { ReviewStep } from "./ReviewStep";
export { GUEST_CHECKOUT_ACTION, TurnstileWidget } from "./TurnstileWidget";
