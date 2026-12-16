"""The size of a picture against a network's limit (SPEC-pictures.md, rule 14).

Pure logic. The relay checks with the size Telegram names, before it loads the file, and again
with the length of the bytes it loaded; the dry run uses the same check."""


def too_large(size: int | None, limit: int | None) -> bool:
    """Whether `size` bytes are over `limit` bytes. A size or a limit that is not known
    (`None`) is not checked, so nothing is too large; a size equal to the limit is allowed."""
    return size is not None and limit is not None and size > limit
