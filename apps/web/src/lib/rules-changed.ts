/** The refusals that say: the rules this page shows are not the ones that hold now (D-153). A form
 * that gets one reads the page behind it again (`router.refresh()`), which brings the new version
 * and leaves everything that was typed where it is (D-155). `rules_not_accepted`: there was
 * nothing to accept yet when the page was opened. */
export const rulesChanged = (code: string) => code === "markx_rules_changed" || code === "rules_not_accepted";
