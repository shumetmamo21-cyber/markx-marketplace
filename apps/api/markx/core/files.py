"""Every kind of file that MarkX keeps (D-138): the one list of them.

The stores take a file only when its name begins as one of these says
(`get_private_storage`, `get_public_storage`), so a new kind of file cannot be
written anywhere, not even by its own first test, until it stands here. And what
stands here is brought back by the rehearsal of a restore, on GitHub, which fails
for a kind without an example (`markx/backup/contents.py`,
`scripts/one_of_everything.py`). So nothing is kept that a backup cannot bring back.

To add one: name it here, in `markx/backup/references.py` where a row names it, and
as an example in that script.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class KindOfFile:
    """Where such a file is kept, and how its name begins."""

    store: str  # "private" or "public"
    prefix: str
    # The columns that name such files; none for a file that no row names.
    columns: tuple[str, ...] = ()


KINDS: dict[str, KindOfFile] = {
    "seller_document": KindOfFile("private", "seller-documents/", ("seller_documents.file_key",)),
    "problem_photo": KindOfFile("private", "problem-photos/", ("problem_photos.file_key",)),
    "gate_photo": KindOfFile("private", "gate-photos/", ("gate_photos.file_key",)),
    "picture_source": KindOfFile(
        "private", "product-image-sources/", ("product_images.source_key",)
    ),
    "picture_copy": KindOfFile("public", "products/", ("product_images.file_key",)),
    "store_logo": KindOfFile("public", "stores/", ("stores.logo_key",)),
    # A logo that no shop shows any more (D-137): the record of actions has its key. And
    # that of a suspended shop, whose row still has it (D-145).
    "store_logo_taken_down": KindOfFile("private", "logos-taken-down/", ("stores.logo_key",)),
    "digital_file": KindOfFile("private", "digital/", ("digital_assets.storage_key",)),
    # A photo of a shop's own post, until the post is a product (D-210).
    "brought_photo": KindOfFile(
        "private", "brought/", ("brought_photos.file_key", "brought_photos.small_key")
    ),
    # The watch's own small picture, by which it asks whether the store is private.
    "privacy_canary": KindOfFile("private", "ops/"),
}


def kind_of(store: str, key: str) -> str | None:
    """The kind of a stored file, by its name."""
    for name, kind in KINDS.items():
        if kind.store == store and key.startswith(kind.prefix):
            return name
    return None
