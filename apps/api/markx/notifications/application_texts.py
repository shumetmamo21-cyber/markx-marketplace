"""What MarkX decided about a shop's application, for an email and for a message to a phone (D-207):
for an owner whom Telegram does not reach. In Telegram the words are as they were
(`texts.TELEGRAM_TEXTS`, D-159). Never why: that stands on the page of the shop, as there.
"""

from __future__ import annotations

from markx.core.brand import named

APPROVED = "seller.application_approved"
REJECTED = "seller.application_rejected"
NEEDS_MORE = "seller.documents_requested"
TEMPLATES = frozenset({APPROVED, REJECTED, NEEDS_MORE})

SUBJECTS: dict[str, dict[str, str]] = named(
    {
        APPROVED: {"en": "Your shop is approved", "am": "ሱቅዎ ጸድቋል"},
        REJECTED: {
            "en": "Your shop's application was not approved",
            "am": "የሱቅዎ ማመልከቻ አልጸደቀም",
        },
        NEEDS_MORE: {
            "en": "Your shop's application needs something more",
            "am": "ለሱቅዎ ማመልከቻ ተጨማሪ ነገር ያስፈልጋል",
        },
    }
)
WORDS: dict[str, dict[str, str]] = named(
    {
        APPROVED: {
            "en": "[[brand]] has approved your shop. Open it, and put up your first product.",
            "am": "[[brand:am]] ሱቅዎን አጽድቋል። ሱቅዎን ይክፈቱና የመጀመሪያ ምርትዎን ያስገቡ።",
        },
        REJECTED: {
            "en": "[[brand]] has not approved your shop's application. Open the page of your shop to read more.",
            "am": "[[brand:am]] የሱቅዎን ማመልከቻ አላጸደቀም። ተጨማሪ ለማንበብ የሱቅዎን ገጽ ይክፈቱ።",
        },
        NEEDS_MORE: {
            "en": "Your shop's application needs something more. The page of your shop says what.",
            "am": "ለሱቅዎ ማመልከቻ ተጨማሪ ነገር ያስፈልጋል። ምን እንደሆነ የሱቅዎ ገጽ ይናገራል።",
        },
    }
)
BUTTON = {"en": "Open your shop", "am": "ሱቅዎን ክፈት"}
