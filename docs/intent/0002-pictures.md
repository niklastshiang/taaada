# Intent: pictures (version 3)

Confirmed by the owner on 2026-12-11 (interview). The spec is
[SPEC-pictures.md](../../SPEC-pictures.md), approved by the owner on 2026-12-15.

The interview corrected one guess: GIFs belong in this version, not in a later one (owner:
"jetzt auch gifs"), although Telegram stores them as soundless MP4 videos and Bluesky takes
them only as video.

- **Outcome:** A channel post with a picture or a GIF appears on Mastodon and Bluesky with the
  picture, not as its caption alone.
- **User:** The owner's followers on Mastodon and Bluesky, who see the post as he meant it.
  Why now: the relay runs since 2026-12-11, and a post without its picture looks thin there.
- **First version:** One picture or one GIF per post, with the post's text as before. A line
  `Alt: …` in the post becomes the picture's alternative text and is taken out of the text on
  the networks; it stays visible in the channel. Without such a line the picture has no
  alternative text. A file too large for a network: the text goes out without it and the owner
  gets a report. An album: its first picture goes out with the caption and the owner gets a
  report.
- **Afterwards:** Whole albums, when the owner uses them; shrinking large files, when the
  report comes often. Then `announce-blog` (version 4).
- **Distribution:** As before: a release with its wheel, installed on the server by the role
  `taaada` in `infra`.
- **Success:** A real post with a picture and one with a GIF appear on both networks with the
  picture and its alternative text; a file too large and an album give their report.
- **Out of scope:** Videos that are not GIFs, whole albums, resizing or converting files (no new
  library for images or video), alternative text written by an AI (considered and dropped:
  a new service with a key and costs, and wrong text the owner would not notice), stickers,
  following later changes of a picture.
- **Open:** Every limit the code relies on, tried by hand before the module is briefed:
  Telegram's download limit for bots and the sizes of a compressed photo; Bluesky's image limit
  and how it takes a GIF (video upload, its limits and processing time); Mastodon's limits and
  whether it shows Telegram's MP4 as a GIFV. Where the `Alt:` line may stand (last line only,
  or anywhere) and whether its prefix is case-sensitive.
