"""The picture of a channel post (SPEC-pictures.md, rules 1 to 3).

The message is data: a parsed JSON value of any shape. Nothing here raises; an entry without a
usable `file_id`, width or height is no picture."""

from collections.abc import Mapping
from dataclasses import dataclass
from enum import Enum


class PictureKind(Enum):
    """A photo, or a GIF (Telegram's MP4 of it)."""

    PHOTO = "photo"
    GIF = "gif"


@dataclass(frozen=True)
class Picture:
    """A picture Telegram holds: its `file_id`, its size in pixels and, if Telegram names it,
    its size in bytes."""

    kind: PictureKind
    file_id: str
    width: int
    height: int
    size: int | None


def _whole(value: object) -> int | None:
    """`value` if it is an integer (a JSON `true` is not one), else `None`."""
    return value if isinstance(value, int) and not isinstance(value, bool) else None


def _picture(kind: PictureKind, entry: object) -> Picture | None:
    if not isinstance(entry, Mapping):
        return None
    file_id = entry.get("file_id")
    width, height = _whole(entry.get("width")), _whole(entry.get("height"))
    if not isinstance(file_id, str) or not file_id:
        return None
    if width is None or height is None or width < 1 or height < 1:
        return None
    size = _whole(entry.get("file_size"))
    return Picture(kind, file_id, width, height, size if size is not None and size >= 0 else None)


def find_picture(message: Mapping[str, object]) -> Picture | None:
    """The picture of `message`: its `animation` (a GIF; the `document` beside it is not looked
    at), else the last size of its `photo`. A `document` alone, a `video`, a `sticker` and a
    `video_note` are no picture. A last size that is malformed means no picture."""
    gif = _picture(PictureKind.GIF, message.get("animation"))
    if gif is not None:
        return gif
    sizes = message.get("photo")
    if isinstance(sizes, list) and sizes:
        return _picture(PictureKind.PHOTO, sizes[-1])
    return None
