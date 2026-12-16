# Spec: `relay`, version 2 (approved by the owner, 2026-12-10)

What the owner writes in his channel `@tshia_ng` appears on his Mastodon and Bluesky accounts,
as text; a long post becomes a thread. The owner's decisions it rests on are in
[SPEC.md](SPEC.md), *Open, per module*, `relay` (owner, 2026-12-10). The facts about the three
services were read on 2026-12-10 (*Sources*). Running it on the server is the module `rollout`.

## Objective

The owner writes once, in the channel. Within a minute the same text is on Mastodon and on
Bluesky, in his words, with his links working, and nothing else is posted there: no release
announcements, no forwarded posts of others. When something cannot be relayed, he hears it
from the bot, with the reason.

## What a reader sees

A channel post of 1,000 characters with a link behind the word "here":

```
Mastodon (public, three posts as a thread)        Bluesky (four posts as a thread)
…first part of the text…                          …first part…
                                                   
(1/3)                                              (1/4)
```

- The text is the owner's, unchanged. Formatting that the network cannot show is dropped
  (bold, italic, underline, strikethrough); line breaks and blank lines stay.
- A link hidden behind text stays hidden on Bluesky (a link facet on the same words) and is
  written out on Mastodon as `here (https://…)`. A link written out in the text stays as it is
  on both.
- A quote keeps its lines, each starting with `> `. Code keeps its characters and indentation.
- A post that needs more than one part becomes a thread: each next part replies to the one
  before, and every part ends with a line of its own, `(1/3)`, `(2/3)`, `(3/3)` (owner, 2026-12-10). A post that fits
  one part has no number.
- A post with a photo or a GIF is relayed with the picture on its first part (version 3,
  [SPEC-pictures.md](SPEC-pictures.md)); a picture without a caption is relayed as the picture
  alone. An album (several pictures sent together) is relayed once, with the caption it carries
  and its first picture; the owner is told that the others are not relayed.

## Interface

**The command.** `taaada relay` runs until it is stopped: it asks Telegram for new channel posts
(long polling) and relays each one; SIGTERM or Ctrl-C stops it after the step it is in.
`taaada relay --dry-run` posts nothing: it makes one pass over the posts Telegram holds for
the bot, prints for each the parts it would send to each network (on Bluesky with its links and
tags), and ends. Telegram does not always hand over every waiting update at once (seen on
2026-12-11: one poll brought six posts, the next two only one), so the pass polls until two
polls in a row bring nothing new, at most five times, and prints the posts in update order. It confirms nothing to Telegram and writes no state, so a dry run can be
repeated; for a post with a picture each network's section also ends with one line about the
picture (SPEC-pictures.md, rule 19), and nothing is loaded from Telegram; it needs only `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHANNEL` and `MASTODON_URL` (for the
instance's limits, read without a token). One pass rather than a loop (2026-12-11): without
confirming, every poll would return the same posts again. `rollout` runs `taaada relay` as a
service. A missing or malformed variable ends the command with exit code 2 and names the
variable, never its value.

**Configuration** comes from the environment, so that `rollout` decides where the files are:

| Variable | What |
|---|---|
| `TELEGRAM_BOT_TOKEN` | the bot that also announces releases in the channel (see *Behaviour that keeps it safe*, 1) |
| `TELEGRAM_CHANNEL` | the channel whose posts are relayed, `@name` or id; posts from any other chat are ignored |
| `TELEGRAM_OWNER_ID` | the owner's Telegram user id, for reports |
| `MASTODON_URL`, `MASTODON_TOKEN` | the instance and a token with the scopes `write:statuses` and `write:media` (the second for pictures, version 3), and no other that can write |
| `BLUESKY_HANDLE`, `BLUESKY_APP_PASSWORD` | the account and an app password without `privileged` |
| `TAAADA_STATE` | the path of the state file |

**Modules it uses:** `telegram` (sending the reports; the HTTP client and its retry rules) and
`split`. New inside `relay`: reading a channel post into blocks, a writer per network, the
state, and the loop.

## How a post becomes parts

1. **Reading.** The text and its entities (`text`/`entities`, or `caption`/`caption_entities`
   for a post with media) become `split`'s blocks. Entity offsets are in UTF-16 code units.
   Blank lines separate paragraphs; a `pre` entity is a preformatted block; `blockquote` and
   `expandable_blockquote` are quotes; `bold`, `italic`, `underline`, `strikethrough` and
   `code` are styles; `text_link` is a link on its words, `url` a link on the address itself;
   `hashtag` is a tag on its words. Every other entity (mentions, `spoiler`, custom emoji and
   the rest) is plain text; a spoiler is relayed readable (owner, 2026-12-10).
2. **Measuring.** Each network has its own measure and limit. `split` needs a measure that adds
   up over graphemes (SPEC-split.md, rule 9), so both are sums over graphemes that never count
   less than the network does:
   - Mastodon: characters (code points), against the instance's
     `configuration.statuses.max_characters`, read from `GET /api/v2/instance` at start; 500 if
     the instance does not say. Mastodon counts every `http://` or `https://` address as 23,
     so a longer address is counted too high, which is safe; an address shorter than 23 would
     be counted too low, so the difference for all of them in the post is kept free in every
     part (`reserve_each`).
   - Bluesky: a post may have at most 300 graphemes and 3,000 UTF-8 bytes. A grapheme counts as
     its UTF-8 bytes divided by ten, rounded up, and at least 1, against a limit of 300; so both
     limits hold, and ordinary text counts one per grapheme.
3. **Splitting.** `split` with that measure and limit, with room kept in every part for the
   number line (`\n\n` and `(i/n)`). This needs one addition to `split`: a reserve for every part,
   not only the first (task `split-6`).
4. **Writing.** Mastodon gets plain text: styles dropped, `text (URL)` for a hidden link,
   `> ` before each line of a quote. Bluesky gets the same text without the written-out
   addresses, plus a link facet (`app.bsky.richtext.facet#link`, UTF-8 byte offsets, the full
   URL) for every link and a tag facet (`app.bsky.richtext.facet#tag`, the tag without `#`) for
   every hashtag (owner, 2026-12-10); Mastodon makes its own hashtags. Neither gets a
   `language`; both networks guess it.

## How parts are posted

5. **Mastodon:** `POST /api/v1/statuses` with `status`, `visibility: public`, and from the
   second part on `in_reply_to_id` of the part before. Each part carries an `Idempotency-Key`
   made of the channel, the post's id and the part's number, so a repeat within an hour does
   not post twice.
6. **Bluesky:** a session from `createSession` with the app password, refreshed with
   `refreshSession` before the access token runs out or when the server says it has; the
   server to talk to is the one in the session's DID document (`#atproto_pds`), `bsky.social`
   if there is none. Each part is `createRecord` of an `app.bsky.feed.post` with `text`,
   `createdAt` (the channel post's time) and the facets; from the second part on, `reply` with
   `root` (the first part) and `parent` (the part before), each as `uri` and `cid`. Each part
   gets its record key (`rkey`) from the relay, not from the server: a TID (the record key
   type of a post) computed from the channel post's time and the part's number. Before a part
   is sent again after a failure, the relay asks for the record under that key
   (`getRecord`): if it is there, its `uri` and `cid` are taken and nothing is posted; only if
   it is not is it created. (Creating the same key twice is answered with a 500, not with a
   clear conflict; tried on 2026-12-10, see *Open*, 8.)
7. **Order.** Posts are relayed in the order of the channel. The two networks are independent:
   a post that fails on one is still relayed on the other.

## State, retries and reports

8. **The state file** holds Telegram's offset, the time of the last poll that Telegram
   answered, and, for every post not yet finished on both networks, its blocks, date and which
   parts each network already has, with their ids, and the kinds of report already sent on each
   network (rule 11). The blocks are there so that a restart late
   in a long outage, when Telegram may have dropped the update, still has the post (owner,
   2026-12-11). A post with a picture keeps the picture's `file_id` and the rest too
   (SPEC-pictures.md, rule 18), never the file. It is written after every
   part, atomically (a new file, then a rename). An update is confirmed to Telegram (offset
   past it) only when the post is finished on both networks or given up.
9. **After a pause** (a restart, the server down) the service reads the state, finishes the
   threads it had begun, and then takes everything Telegram still holds, in order. Telegram
   keeps updates that were not confirmed for at most 24 hours; a pause longer than that loses
   posts, and the service reports that it cannot know which: at its first answered poll, when
   the last one in the state is more than 24 hours old, the owner gets one message saying so,
   with the time of that last poll.
10. **Retries.** A network error, a timeout or a 5xx is tried again after 1, 2, 4 … minutes, at
    most an hour apart, for up to 24 hours; a 429 waits for `Retry-After` or the rate-limit
    reset where given. A refusal that will not change by waiting (401, 403, 422, a post the
    network rejects) is not tried again.
11. **Reports.** The bot sends the owner a private message when a post fails on a network for the
    first time, when it gives up on it, and when a refusal will not change by waiting; each names
    the network, the start of the post and the reason, never a token or a raw answer. It sends at
    most one message per post, network and kind of report, and the state keeps the kinds already
    sent, so a restart sends none of them again; an outage of a day is a handful of messages. The
    kinds of version 3 (a picture too large, refused, only the first picture of an album) are in
    SPEC-pictures.md, rule 17. A post that is only a picture is named as "the picture without text",
    with the start of its alternative text if it has one. The owner has to start a chat with the bot
    once, or it cannot write to him (the reports then go to the log only).

## What is not relayed

12. A post from any chat but `TELEGRAM_CHANNEL`; a forwarded post (`forward_origin` set, or
    `is_automatic_forward`); an edit (`edited_channel_post` is not even asked for); a post without
    text or caption and without a photo or a GIF (a sticker, a poll, a video, a file); further posts
    of an album beyond the one that carries the caption. A photo or a GIF alone is relayed, as the
    picture without text (SPEC-pictures.md).

## Behaviour that keeps it safe

1. **One bot.** The relay uses the bot that announces releases in the channel. Telegram does not
   tell a bot about its own channel posts (settled on the test channel, 2026-12-10), so
   announcements never reach the relay. Whether a bot sees the channel posts of another bot is
   not documented; one bot for both avoids the question. Before version 2 is done, this is
   checked once more on the test channel with the settings the relay uses (`allowed_updates:
   ["channel_post"]`).
2. `allowed_updates` is sent with every call, because Telegram keeps the last setting. No
   webhook is ever set; `getUpdates` does not work while one is.
3. Posts are data. Nothing in them is run; a link facet is written only for `http` and `https`.
4. No token, password or raw answer appears in a log line, a report, an exception or the dry
   run. The tokens come from the environment only.
5. Tokens with the least rights: Mastodon `write:statuses` and `write:media`; a Bluesky app
   password that is not `privileged`; the bot can post in the channel and nothing else.

## Success criteria

Automatic (the networks and Telegram replaced by stand-ins):

- Every entity type of the table in *Reading* has a test from a channel post to blocks,
  including offsets in UTF-16 with emoji before the entity.
- The Mastodon measure never counts less than Mastodon does; the Bluesky measure keeps both
  limits (property tests with hypothesis, as for `split`).
- A post of 1,000 characters gives a thread on each network with numbers that add up; each part
  within its limit; joined, the parts give the text back except for the numbers and cuts.
- Link facets point at exactly the bytes of their words, also after emoji and umlauts.
- A restart after part 2 of 3 on Bluesky posts part 3 as a reply to part 2 and nothing twice;
  the same for Mastodon.
- Forwards, edits, posts from another chat, posts without text and without a picture, and album
  posts after the first are not relayed.
- A 5xx is retried on the schedule on a clock the test controls; a 401 is not; each sends the
  report once.
- No test output, log line or report contains a token.

By hand, before version 2 is done:

- On the test channel with the test bot and `--dry-run`: a long post, a post with a hidden
  link, a quote, code, a picture with a caption, a forward, an edit; the printed parts look
  right to the owner.
- The relay settings and the one-bot rule: a post by the bot itself does not reach the relay.
- One real post of the owner, through the service on the server, appears on both networks.

## Out of scope (deferred)

- Media other than a photo or a GIF (videos, stickers, files); photos and GIFs are version 3
  (`pictures`).
- Following edits or deletions (owner, 2026-12-10, and the intent).
- Link cards on Bluesky (`app.bsky.embed.external`); Mastodon makes its own.
- Mentions: they are relayed as text; a Telegram name means nothing on the other networks.
- Replies to channel comments, reactions, polls.

## Open

Settled (owner, 2026-12-10): hashtags get a tag facet on Bluesky; a spoiler is relayed as
readable text; before the real accounts there is only the dry run on the test channel, then
one real post.

For the owner:

4. **The accounts.** Settled (owner, 2026-12-10): Mastodon `@niklastshiang` on
   `mastodon.social` (500 characters, a URL counts 23, read 2026-12-10), with a token of the
   application "Taaada" that has `write:statuses` and `profile` only (since 2026-12-11 also
   `write:media`, for version 3, `pictures`; a new token, owner); Bluesky
   `niklastshiang.bsky.social`, with an app password without access to direct messages. They
   are settings for `rollout`, not part of the code.

To settle while building:

5. Whether an `Idempotency-Key` also holds for a repeat after a 5xx (Mastodon's docs do not
   say); the `rkey` of Bluesky covers both cases.
6. How Bluesky counts graphemes (which Unicode version); the measure stays one grapheme below
   the limit if the `regex` module and the server can differ.
7. The 429 answer of Mastodon is not documented; `X-RateLimit-Reset` is.
8. Settled by trial on the owner's account, 2026-12-10 (task relay-4; the test post was deleted
   at once): the server accepts a TID the client chose as `rkey` and returns a `uri` ending in
   it; a second `createRecord` with the same key is answered `500 InternalServerError`, not a
   conflict; `getRecord` by the key returns the same `cid`; a key that is not a TID is `400
   InvalidRequest`. The account's PDS is the one in the session's DID document (a host under
   `bsky.network`), not `bsky.social`. Hence the `getRecord` before a repeat in rule 6.

## Sources

All read on 2026-12-10; the notes of the research are in
[docs/research/relay-2026-12-10.md](docs/research/relay-2026-12-10.md).

- https://core.telegram.org/bots/api (Bot API 10.5): getUpdates, Update, Message, MessageEntity,
  MessageOrigin
- https://core.telegram.org/bots/faq
- https://docs.joinmastodon.org/methods/statuses/, /methods/instance/, /api/rate-limits/,
  /api/oauth-scopes/, /user/posting/, /entities/Error/
- https://atproto.com/specs/xrpc, /specs/lexicon, /specs/handle, /specs/did, /blog/create-post
- The lexicons in github.com/bluesky-social/atproto: `app.bsky.feed.post`,
  `app.bsky.richtext.facet`, `com.atproto.repo.createRecord`, `putRecord`,
  `com.atproto.server.createSession`, `refreshSession`, `createAppPassword`
- Bluesky's rate limits from a mirror of docs.bsky.app (bsky-docs-246.onrender.com), because
  docs.bsky.app answered with empty pages: 5,000 write points an hour (a post costs 3),
  `createSession` 30 per 5 minutes and 300 a day.
