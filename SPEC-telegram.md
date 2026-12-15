# Spec: `telegram`, version 1

Status: approved by the owner on 2026-12-10 ("ja"). Module of [SPEC.md](SPEC.md). Depends on nothing.

## Objective

One small client for the Telegram Bot API, so that the rest of Taaada never builds a request to
Telegram itself. Version 1 sends messages to a channel, which is all `announce-release` needs.
Fetching updates came with `relay`, loading files with `pictures`.

Written against Bot API 10.5 (2026-11-22), with plain HTTP calls through `httpx`
([ADR 0002](docs/adr/0002-stack.md)).

## Interface

- `render(blocks) -> str`: the blocks of `split` as Telegram's HTML style.
- `TelegramClient(http, token)`, where `http` is an `httpx.Client`.
- `client.send_message(chat, html, *, silent=False, link_preview=False) -> int`: the id of the
  sent message.
- `TelegramError`: what Telegram answered, without the token and without the raw response.
- `formatted_stretches(blocks) -> int`: the number of tags `render` writes for the blocks (see
  *Settled while building*).
- `client.get_updates(offset, timeout, allowed_updates) -> list[dict]`: one long poll of
  `getUpdates`, added for `relay` (SPEC-relay.md). Its request may take 10 seconds longer than
  `timeout`; it repeats under rules 6 and 7 and fails as in rule 8.
- `client.load_file(file_id) -> bytes`: the file, held in memory (`getFile`, then
  `/file/bot<token>/<file_path>`; at most `MAX_FILE_BYTES`, 20 MiB). Three outcomes by type:
  `FileTooLargeError` (Telegram will not hand it out because it is too big, or the body goes over
  the limit), `FileRefusedError` (any other 4xx but 429), and a plain `TelegramError` (not yet
  possible). Both are `TelegramError`s. No redirect is followed, a `file_path` that could leave
  `/file/bot<token>/` is refused, the repeats are those of 6 and 7 (2026-12-15,
  SPEC-pictures.md rules 9 and 14 to 16). The text "file is too big" is reported for the Bot API,
  not tried.

## Behaviour

**Rendering.** Telegram's HTML style knows only these of our styles: `<b>`, `<i>`, `<u>`, `<s>`,
`<code>`, `<a href>`, `<pre>`, `<pre><code class="language-…">`, `<blockquote>`.

1. `<`, `>` and `&` in text become `&lt;`, `&gt;`, `&amp;`; `"` in an address becomes `&quot;`.
2. Telegram's nesting rules hold: code and preformatted text contain no other formatting, so a
   run that is code loses its other styles and its link; quotes are never nested.
3. A link is written only for `http`, `https` and `tg` addresses. Any other address leaves the
   text without a link.
4. Blocks are separated by one blank line. The rendered text never starts or ends with white
   space.

**Sending.** `POST https://api.telegram.org/bot<token>/sendMessage` with `chat_id` (a number or
`@name`), `text`, `parse_mode: "HTML"`, `link_preview_options: {"is_disabled": true}` unless a
preview is asked for, and `disable_notification` when silent.

5. Every request has a timeout of 30 seconds.
6. On an answer with `parameters.retry_after` (usually HTTP 429, but any status counts), the
   client waits that many seconds and tries again, at most 3 times; then it fails. A
   `retry_after` above 60 seconds, and a 429 without a usable one, fail at once.
7. When it could not connect (a connect error or a connect timeout) or the answer is HTTP
   5xx, it tries again after 2, 4 and 8 seconds, 3 times in all for the two together; then it
   fails. Any other failure without an answer, a timeout after the request was sent included,
   is not repeated: the message may have arrived, and a second one would be a duplicate.
8. On any other answer with `ok: false` it fails at once, with Telegram's `error_code` and
   `description`.
9. The token appears in no exception, no log line and no `repr`. Telegram's address contains
   the token, so the client never puts a request's address into an error.

## Success criteria

- Against `httpx.MockTransport`: the request's path, method and JSON body are exactly what the
  Bot API documents; the returned message id is passed on; each of the cases 5 to 8 behaves as
  written, with the waits checked by a clock the test controls.
- A test fails if the token shows up in `str()`, `repr()` or the traceback of any error the
  client raises.
- Properties: for any blocks, `render` gives text in which every `<` belongs to one of the tags
  above, tags are balanced and correctly nested, and unescaping the text gives back the blocks'
  text.
- By hand on the test channel, before release 1: a message with every style, a link, a code
  block with a language and a quote looks right in Telegram's apps; a wrong chat name gives a
  readable error.

## Out of scope (deferred)

- Editing and deleting messages. (`getUpdates` came with version 2, loading a file with
  version 3.)
- Pictures, polls, buttons, spoilers, custom emoji, Telegram's time tag.
- Sending faster than one message per second to a chat: Telegram's FAQ advises against it, and
  `announce-release` waits between parts.

## Settled while building and on the test channel

Readings the build pinned by tests (2026-12-10):

- Styles nest in a fixed order: the link outside, then bold, italic, underline, strikethrough.
- A link is written when the address starts with `http://`, `https://` or `tg://`, in any case.
- A paragraph or a quote is trimmed at both ends; a block of white space only is skipped;
  preformatted text is never trimmed.
- The two kinds of repeats have a budget each: up to 3 after `retry_after`, and 2, 4, 8 s.
- "Network error" means the connection could not be made (a connect error or a connect
  timeout). Everything else that gives no answer is not repeated, because the request may have
  arrived.
- A 429 without a usable `retry_after`, or a `retry_after` above 60 s, fails at once.
- An answer that is not JSON, or not the expected shape, is an "unexpected answer (HTTP n)".

Sent by hand to the private test channel on 2026-12-10:

- A message with every style, a link, two code blocks and a quote was accepted, and the owner
  says it looks right ("ja, sieht richtig aus").
- The limit of a message counts code points, and a message keeps at most 100 formatted
  stretches; both are in SPEC-split.md, *Settled on the test channel*. `telegram` therefore
  offers `formatted_stretches(blocks)`, the number of tags `render` writes for them, and
  `render` joins neighbouring runs of the same formatting into one tag. A code block counts as
  one stretch with or without a language, as the Bot API's `pre` entity carries the language.
- A wrong chat name gives "Telegram answered 400: Bad Request: chat not found".
- The bot's only right in the test channel is posting, and `sendMessage` worked: the right is
  `can_post_messages`.

## Sources

Read on 2026-12-10: https://core.telegram.org/bots/api (Making requests, sendMessage,
Formatting options, LinkPreviewOptions, ResponseParameters, ChatAdministratorRights),
https://core.telegram.org/bots/faq (limits).
