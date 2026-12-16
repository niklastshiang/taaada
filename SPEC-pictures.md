# Spec: `pictures`, version 3 (approved by the owner, 2026-12-15)

A channel post with a picture or a GIF appears on Mastodon and Bluesky with the picture, not as
its caption alone. The owner's decisions it rests on are in
[docs/intent/0002-pictures.md](docs/intent/0002-pictures.md) (interview, 2026-12-11). The
facts about the three services were tried by hand or read on 2026-12-11
([docs/research/pictures-2026-12-11.md](docs/research/pictures-2026-12-11.md)). It extends
`relay` ([SPEC-relay.md](SPEC-relay.md)); every rule there holds unless this spec changes it.

## Objective

The owner posts a picture or a GIF in the channel, with or without text. Within a minute or two
the same post is on Mastodon and on Bluesky with the picture, and with the alternative text he
wrote for it. When the picture cannot go out, the text still does, and the bot tells him why.

## What a reader sees

A channel post with a photo and this caption:

```
My app #Stickler is now on #Flatpark! 🥳
https://flatpark.org/apps/ng.tshia.Stickler/
Alt: Stickler's window with a drum score
```

- On both networks: the text of the first two lines, as `relay` writes it today, and the photo
  under it. The photo's description (Mastodon) or `alt` (Bluesky) is "Stickler's window with a
  drum score". The line `Alt: …` is not in the text.
- In the channel the `Alt:` line stays visible; Telegram has no field for it.
- A GIF plays on Mastodon as a GIFV (looping, no sound) and on Bluesky as a video shown as a GIF
  (`presentation: "gif"`).
- A long caption becomes a thread as before; the picture is on the first part.
- A picture without any text is relayed as the picture alone.

## Which posts carry a picture

1. **A photo** (`photo` in the message): the largest size Telegram lists (the last in the
   list). Telegram keeps it at most 2560 pixels on its longer side and re-encodes it as JPEG
   (tried 2026-12-11: a 5000×3500 JPEG of noise became 2560×1792 and 1,135,930 bytes; a PNG
   became a JPEG).
2. **A GIF** (`animation` in the message): Telegram's MP4 of it, H.264, without sound (tried
   2026-12-11). From the Telegram app a GIF arrives as `animation` with a `document` beside it
   that names the same file; the field `animation` decides, and the document beside it is not
   looked at (tried 2026-12-15).
3. **Nothing else** is a picture: a `document` without `animation` (a file sent as a file,
   including a GIF that Telegram left a `document`, as it did for a three-frame GIF of 3 KB
   sent by a bot), a `video`, a `sticker`, a `video_note`. Such a post is relayed as its caption,
   as in version 2, and gets no report. A message with `animation` is a GIF even though it has
   a `document` too (rule 2).
4. **An album** (`media_group_id`): the message that carries the caption is relayed with its own
   picture, and the owner gets a report, per network where that picture went out, that only the
   first picture went out (rule 17). The other
   messages of the album are not relayed, as in version 2. An album without any caption is not
   relayed and gets no report (no single message stands for it; the owner rarely posts
   albums).

## The alternative text

5. **The line.** The last line of the caption (after trailing white space is dropped) is the
   alternative text when, after leading spaces, it begins with `Alt:` in any case (`Alt:`,
   `alt:`, `ALT:`). The text after the colon, trimmed, is the alternative text; if it is empty
   there is none. The line, and the blank lines and white space just before it, are cut from
   the caption before the caption becomes blocks, so no part, measure or facet sees them.
   Entities that lie in the cut are dropped; one that reaches into it is shortened to end
   before it. An `Alt:` line anywhere else is ordinary text (owner, 2026-12-15).
6. **Without the line** the picture goes out without alternative text: no description on
   Mastodon, `alt: ""` on Bluesky (the lexicon requires the field for an image; read
   2026-12-11).
7. **Length.** A caption holds at most 1,024 characters, so an alternative text is always within
   Mastodon's `description_limit` (10,000 on mastodon.social, read 2026-12-11) and Bluesky's
   (the lexicon sets none). It is not cut.
8. **Only for posts with a picture.** A text post whose last line begins with `Alt:` keeps it as
   text.

## How a picture is posted

9. **Loading.** The relay asks Telegram for the file (`getFile` with the `file_id`) and loads it
   from `https://api.telegram.org/file/bot<token>/<file_path>`. A bot may load files of at most
   20 MB (Bot API 10.5, read 2026-12-11; the link is valid for at least an hour); a larger one is refused by `getFile`, which counts as *too large for both
   networks* (rule 14). The file is held in memory, never written to disk, and never put in a
   log line. This is a new call of the module `telegram` ("load a file" in the capability map),
   with the token kept out of every `str`, `repr` and error, as for `sendMessage`.
10. **Mastodon.** `POST /api/v2/media` with the file and `description` (the alternative text, if
    any). The answer is 200 with the attachment ready, or 202 while it is processed; then
    `GET /api/v1/media/:id` is asked every 2 seconds while it answers 206 (still processing),
    until it answers 200, for at most 2 minutes (Mastodon's docs, read 2026-12-11). The first part's `POST /api/v1/statuses` then carries `media_ids: [id]`; its
    `status` may be left out when the post has no text ("If `media_ids` is provided, this
    becomes optional", read 2026-12-11; tried 2026-12-15, see *Settled*, 3). Tried 2026-12-11: a photo came back 200 as
    `image`, Telegram's MP4 of a GIF 202 as `gifv`, both with their description. The token
    needs the scope `write:media` besides `write:statuses` (the owner's token has it since
    2026-12-11).
11. **Bluesky, a photo.** `com.atproto.repo.uploadBlob` on the account's PDS with
    `Content-Type: image/jpeg`; the first part's record gets `embed`:
    `{"$type": "app.bsky.embed.images", "images": [{"image": <blob>, "alt": <text or "">,
    "aspectRatio": {"width": w, "height": h}}]}`, with width and height from Telegram's size.
    The PDS takes a blob over the limit (tried 2026-12-11: 2,500,000 bytes), so the relay checks
    the limit itself (rule 14).
12. **Bluesky, a GIF.** The MP4 goes through Bluesky's video service: a service token from
    `com.atproto.server.getServiceAuth` (audience the PDS's `did:web`, method
    `com.atproto.repo.uploadBlob`), then `POST https://video.bsky.app/xrpc/app.bsky.video.uploadVideo`
    with the account's DID and a file name, which answers with a job; then
    `app.bsky.video.getJobStatus` every 2 seconds until the job is `JOB_STATE_COMPLETED` (it
    then names the blob) or `JOB_STATE_FAILED`, for at most 5 minutes. The first part's record
    gets `embed`: `{"$type": "app.bsky.embed.video", "video": <blob>, "alt": <text, if any>,
    "aspectRatio": {"width": w, "height": h}, "presentation": "gif"}`. Tried 2026-12-11: a job
    for a 180 KB MP4 was done after 5 s; the account may upload 100 videos and 40 GB a day.
13. **Repeats.** A picture is loaded and uploaded again whenever its part is sent again; nothing
    of an upload is kept in the state. Mastodon removes uploads that no post uses; Bluesky
    removes blobs that no record uses. On Bluesky the record key still decides whether the part
    exists already (SPEC-relay.md, rule 6), so a repeat never posts twice.

## When a picture cannot go out

14. **Too large.** Before anything is uploaded, the file's size from Telegram is compared with
    each network's limit: Mastodon's `image_size_limit` for a photo and `video_size_limit` for
    a GIF, from `GET /api/v2/instance` at start (16,777,216 and 103,809,024 on mastodon.social,
    read 2026-12-11); Bluesky 2,000,000 bytes for a photo (`app.bsky.embed.images`) and
    300,000,000 for a video (`app.bsky.embed.video`). Too large for a network: the post goes
    there without the picture, and the owner gets a report naming the network and the size.
15. **Refused for good.** When a network refuses the picture in a way that waiting will not
    change (a 4xx other than 429 on an upload, a video job that ends `JOB_STATE_FAILED`, a
    file Telegram will not hand out), the post goes to that network without the picture, with a
    report. The text is never held back for the picture. A picture without text has no text to go
    out without it: when it cannot go out on a network (rule 14 or this rule), the post is given up
    on that network, with one report that says why the picture could not go and that nothing was
    posted because the post has no text; nothing else is sent about it, and the other network is
    not affected.
16. **Not yet possible.** A network error, a timeout, a 5xx or a 429 on a load or an upload, or a
    processing time over its limit (rules 10 and 12), is a failure of the part like any other:
    retried on the schedule of SPEC-relay.md, rule 10, and given up after 24 hours, with its
    reports.
17. **Reports** follow SPEC-relay.md, rule 11 (one per post, network and kind). New kinds: the
    picture too large, the picture refused, only the first picture of an album. Each names the
    network, the start of the post and the reason, never a token, a file path, a `file_id` or a
    raw answer. A post without text is named as "the picture without text", with the start of its
    alternative text if it has one. The album report is sent per network, once the first part has
    gone out there with its picture; where the picture did not go out (too large, refused, or the
    record was found on Bluesky and nothing was uploaded) there is none.

## State

18. A post in the state keeps its picture as Telegram's `file_id`, the kind (photo or GIF), its
    width, height and size, the alternative text, and whether the message belongs to an album
    (for the report of rule 4; added 2026-12-15), so that a restart can load it again
    without Telegram's update. For each network the state also keeps the kinds of report
    already sent, as a list in the order they were sent (SPEC-relay.md, rule 11), so that a
    report of one kind is not sent again after a report of another kind and a restart (added
    2026-12-16, replacing the single `last_report`; version 3 was not deployed yet, so it stays
    version 3, and a version-1 or version-2 file's `last_report` is read as a list of one or
    none). The state's version goes to 3; a version-2 file is read as
    before (its posts have no picture). Release 2 refuses a version-3 file, so going back to it
    needs the state file from before the rollout.

## What the dry run shows

19. `taaada relay --dry-run` prints for a post with a picture one line per network after the
    parts: the kind, width × height, size, the alternative text, and whether it is too large
    for that network, and what would follow (the post goes without the picture; a picture
    without text goes nowhere there, rule 15). It loads nothing from Telegram and needs no new
    variable: the sizes come with the update, Mastodon's limits from the instance without a
    token, asked for once and only when a post with a picture needs them. A size over what
    Telegram hands out (20 MiB, rule 14) is too large for both networks, because the relay
    could not load the file. A picture without text is shown as one part with no text. A post
    that cannot be split gets no picture line; the output never shows a `file_id` or an
    address of a file.

## What changes in `relay`

- SPEC-relay.md, *What a reader sees*: the sentence about pictures missing until version 3, and
  rule 12 (a picture alone is not relayed) change: a photo or GIF alone is relayed.
- *Configuration*: `MASTODON_TOKEN` needs `write:statuses` and `write:media`; *Behaviour that
  keeps it safe*, 5, the same.
- Nothing else in `relay`'s rules changes: order, independence of the networks, retries and the
  one-bot rule hold as they are.

## Where the code goes

`src/taaada/pictures/` (one package per module id, SPEC.md): finding the picture and the
alternative text in a channel post, the two uploads, the size checks. `telegram.py` gets loading
a file. `relay` calls `pictures` while reading a post and while sending its first part; the
state gets its version 3. No new dependency: the files are sent as Telegram gives them, nothing
is resized or converted (intent).

## Behaviour that keeps it safe

1. The file is data. It is uploaded as Telegram gives it, never opened, decoded or run by Taaada.
2. The download address contains the bot's token: it never appears in a log line, a report, an
   exception or the dry run, and is never followed by redirects to another host.
3. The alternative text is the owner's text, sent as a string; nothing in it is interpreted.
4. The video service gets a service token that is valid for minutes and for one method only;
   the app password and the session token are never sent to it.

## Success criteria

Automatic (Telegram and the networks replaced by stand-ins):

- A photo, a GIF, a document, a video, a sticker and an album message each give what rules 1 to
  4 say; a picture without text is a post with an empty text and the picture.
- The `Alt:` line: last line in any case, empty after the colon, with blank lines before it,
  with an entity reaching into it, an `Alt:` line in the middle, a text post ending in `Alt:`;
  properties (hypothesis): cutting it never leaves an entity outside the text, and the rest of
  the caption is unchanged.
- Mastodon: the upload with and without description; 202, then 206 followed until 200, and
  given up after 2 minutes; `media_ids` only on the first part; no `status` with media alone.
- Bluesky: the images embed with `alt` and `aspectRatio`; the video path with its two service
  tokens, the job followed to its end, `presentation: "gif"`; a failed job is a refusal.
- Too large, refused, not yet possible: the text goes out without the picture or the part is
  retried, as rules 14 to 16 say, each with its report once.
- A restart between the upload and the post loads and uploads the picture again and posts once.
- A version-2 state file is read; a version-3 file keeps the picture.
- No test output, log line or report contains a token or a download address.

By hand, before version 3 is done:

- On the test channel with the test bot and `--dry-run`: a photo with an `Alt:` line, a GIF,
  an album, a picture without text, all posted by the owner from the Telegram app; the printed
  lines look right to the owner.
- One real post with a photo and one with a GIF, through the service on the server, appear on
  both networks with the picture and the alternative text.

## Out of scope (deferred)

From the intent: videos that are not GIFs, whole albums, resizing or converting a file, an
alternative text written by an AI, stickers, following later changes of a picture. Also: a
picture sent as a file (`document`), and a link card on Bluesky for a post with a picture.

## Settled

1. **A GIF from the app** (tried 2026-12-15, the owner's posts in the test channel, read with
   the test bot; nothing was confirmed). The GIF arrived as `animation`, with a `document`
   beside it naming the same file: `video/mp4`, 320×138, 3 s, 30,075 bytes, a file name ending
   in `.gif.mp4`; ffprobe: one H.264 video stream, yuv420p, no audio, 2.13 s. The photo
   arrived as `photo` with four sizes, the largest 1052×780 and 124,791 bytes, a JPEG. Both
   files loaded through `getFile`. In both posts the caption was only an `Alt:` line, without
   entities, so the text left after the cut is empty: the case of a picture without text.
   Rule 3 stays as it is; rules 2 and 3 say that `animation` wins over the document.
2. **The `Alt:` line** (owner, 2026-12-15): only the last line of the caption counts, in any
   case (rule 5). An `Alt:` line anywhere else is ordinary text.
3. **`media_ids` without `status`** (tried 2026-12-15, with the owner's word):
   `POST /api/v1/statuses` on mastodon.social with `media_ids` (one image) and no `status`,
   scheduled 30 days ahead with `scheduled_at` so that nothing became public, answered 200 with
   a scheduled status (text null, one attachment). The scheduled post and the upload were
   deleted at once. Limit of the trial: it was a scheduled post, not a published one; the first
   real picture without text confirms the rest (rule 10).

## Open

To settle while building:

3. Whether `uploadVideo` answers a video it has seen before with an error that still names the
   job (reported by others, not tried); if so, the job is followed like a new one.
4. Whether `createRecord` refuses an image embed over 2,000,000 bytes, or only the app does; the
   relay checks the size before, so either is safe.

Open 3 and Open 4 were not tried live on 2026-12-16: that needs the owner's account. The code
follows a job that a refusal names, and the relay checks the size itself.

(Open 5, `media_ids` without `status`, is settled: *Settled*, 3.)

## Sources

Tried by hand or read on 2026-12-11; the notes are in
[docs/research/pictures-2026-12-11.md](docs/research/pictures-2026-12-11.md).

- https://core.telegram.org/bots/api: Message, PhotoSize, Animation, Document, getFile (20 MB
  for bots)
- https://docs.joinmastodon.org/methods/media/, /methods/statuses/, /methods/instance/,
  /api/oauth-scopes/
- The lexicons in github.com/bluesky-social/atproto (`packages/api/lexicons`):
  `app.bsky.embed.images`, `app.bsky.embed.video`, `app.bsky.video.uploadVideo`,
  `app.bsky.video.getJobStatus`, `app.bsky.video.getUploadLimits`,
  `com.atproto.repo.uploadBlob`, `com.atproto.server.getServiceAuth`
