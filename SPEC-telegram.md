# Spec: `telegram`, version 1

Status: approved by the owner on 2026-12-10 ("ja"). Module of [SPEC.md](SPEC.md). Depends on nothing.

## Objective

One small client for the Telegram Bot API, so that the rest of Taaada never builds a request to
Telegram itself. Version 1 sends messages to a channel, which is all `announce-release` needs.
Fetching updates and loading files come with `relay` and `pictures`.

Written against Bot API 10.5 (2026-11-22), with plain HTTP calls through `httpx`
([ADR 0002](docs/adr/0002-stack.md)).

## Interface

- `render(blocks) -> str`: the blocks of `split` as Telegram's HTML style.
- `TelegramClient(http, token)`, where `http` is an `httpx.Client`.
- `client.send_message(chat, html, *, silent=False, link_preview=False) -> int`: the id of the
  sent message.
- `TelegramError`: what Telegram answered, without the token and without the raw response.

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
6. On HTTP 429, or an answer with `parameters.retry_after`, the client waits that many seconds
   and tries again, at most 3 times and never longer than 60 seconds at a time; then it fails.
7. On a network error or HTTP 5xx it tries again after 2, 4 and 8 seconds; then it fails. A
   timeout after the request was sent is not repeated: the message may have arrived, and a
   second one would be a duplicate.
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

- `getUpdates`, `getFile`, editing and deleting messages: version 2 and 3.
- Pictures, polls, buttons, spoilers, custom emoji, Telegram's time tag.
- Sending faster than one message per second to a chat: Telegram's FAQ advises against it, and
  `announce-release` waits between parts.

## Open

- The Bot API names no limit for the number of formatted stretches in one message. If the test
  channel shows one, `split` gets a second limit.
- Which admin right `sendMessage` needs in a channel is not written down in so many words;
  `can_post_messages` is the evident one and is what the bot gets ([ADR 0001](docs/adr/0001-what-it-is-and-where-it-runs.md)).
  The test channel confirms it.

## Sources

Read on 2026-12-10: https://core.telegram.org/bots/api (Making requests, sendMessage,
Formatting options, LinkPreviewOptions, ResponseParameters, ChatAdministratorRights),
https://core.telegram.org/bots/faq (limits).
