# Spec: `split`, version 1

Status: approved by the owner on 2026-12-10 ("ja"). Module of [SPEC.md](SPEC.md). Depends on nothing.

## Objective

Release notes can be longer than one Telegram message, and the owner wants long texts split,
not cut short. `split` holds a formatted text in a form no network dictates, and cuts it into
parts that each fit a limit. It is pure logic: no network, no clock, no file.

Version 1 serves `announce-release` (Telegram, 4096). Version 2 will use the same module for
Mastodon and Bluesky with other limits and other ways to count.

## Interface

- `Style`: bold, italic, underline, strikethrough, code.
- `Run`: a text, a set of styles, and optionally the address it links to. A run can also be
  marked as a tag (a hashtag): a flag, `False` by default (2026-12-10, for `relay`). `split`
  treats it like a link or a style: it keeps it across a cut and does nothing else with it.
- `Block`: one of paragraph, preformatted (with an optional language), quote; a list of runs.
  A heading is a paragraph whose runs are bold. A list item is a paragraph that starts with its
  bullet or number. A blank line separates blocks when they are put together.
- `Measure`: a function from a string to its length. Telegram counts code points, which is
  Python's `len` (see *Settled on the test channel*). `utf16_units` exists as well.
- `split(blocks, limit, measure, reserve=0, *, reserve_each=0, max_stretches=None,
  count_stretches=None) -> list[list[Block]]` (`reserve_each`: 2026-12-10, for `relay`;
  the two stretch arguments are rule 10)
- `length(blocks, measure) -> int`: the length of the blocks put together, formatting not
  counted, separators counted.

## Behaviour

1. If everything fits, there is one part.
2. Parts are filled in order. A block that still fits goes into the current part; otherwise a
   new part starts.
3. A block longer than a part is cut, in this order of preference: after a line break, after
   a sentence end (`.`, `!`, `?`, `:` followed by white space), at white space, and as the last
   resort between two graphemes (`regex`, `\X`). Never inside a grapheme. Of the cuts of the
   best kind that fit, the last one is taken. A block that has to be cut starts a part of its
   own; the part before it is not filled up first.
4. A cut inside a run gives two runs with the same styles, the same link and the same tag flag. A cut preformatted
   block gives two preformatted blocks with the same language; a cut quote gives two quotes.
5. No part is empty, and no part starts or ends with white space that the cut produced: in a
   paragraph or a quote, the white space at a cut belongs to neither side. A preformatted block
   is different, because its white space is content: it is cut after a line break where one
   fits, only that line break is dropped, and indentation and blank lines stay as they are.
6. A header can be reserved: `split` takes the number of units the caller will add to the first
   part, and the first part stays that much shorter.
7. `limit` below 1, a negative reserve, a reserve that leaves no room, or a single grapheme
   longer than the room it has is an error (`ValueError`), not a loop. So are the cases of
   rule 10: only one of `max_stretches` and `count_stretches` given, `max_stretches` below 1,
   and a single run with more formatted stretches than the limit.
8. Blocks are put together with a blank line, and that separator counts toward the limit. A
   block without text is skipped; no blocks give no parts.
9. A measure has to add up over graphemes: the length of a text is the sum of the lengths of
   its graphemes. `len` and `utf16_units` do.
10. A second limit, for formatting: the caller can give the largest number of formatted
    stretches a part may hold and a function that counts them in a list of blocks
    (`max_stretches` and `count_stretches`, always together). A part
    never holds more. Blocks are kept whole where they fit; a single block with more formatted
    stretches than the limit is cut between two runs, at the last run boundary that fits, and
    no white space is dropped there. A single run that alone holds more is an error (rule 7).
    Telegram keeps only the first 100 formatted stretches of a message and silently shows the
    rest as plain text, which would drop the address of a link.
11. A reserve for every part (2026-12-10, for `relay`, which adds a number line such as
    `\n\n(i/n)` to each part): `split` takes `reserve_each`, the number of units the caller will
    add to every part. No part is longer than `limit - reserve_each`, and the first part is
    shorter by `reserve` as well. A reserve for every part that, alone or with `reserve`, leaves
    no room is a `ValueError`, as in rule 7. With both reserves 0 nothing changes.

## Success criteria

- Properties (hypothesis), for any blocks, any limit of at least 1 and both a character and a
  UTF-16 measure:
  - every part is at most `limit` long, less the reserves (for the first part `reserve`, for
    every part `reserve_each`);
  - the parts' text, joined, is the input's text except for white space at the cuts;
  - every character keeps its styles, its link and its tag flag;
  - no grapheme is cut in two (tested with flags, family emoji and combining marks);
  - no part is empty.
- Examples: a text of exactly `limit`; one unit more; one word longer than `limit`; a long code
  block; a link across a cut; a reserve for a header.
- `utf16_units("a") == 1`, `utf16_units("😀") == 2`.

## Out of scope (deferred)

- Counting graphemes for Bluesky and Mastodon's rule that a link counts as 23 characters:
  version 2, with `relay`. Mastodon's rule does not add up over graphemes (rule 9), so version 2
  has to decide how `split` serves it.
- Finding links in plain text and Bluesky's byte offsets: version 2.
- Numbering the parts ("2/3"): the caller's business, see `announce-release`.

## Settled on the test channel

Sent by hand to the private test channel on 2026-12-10, through the Bot API:

| Message | Telegram |
|---|---|
| 4096 letters | accepted |
| 4097 letters | refused: "Bad Request: message is too long" |
| 4096 emoji (8192 UTF-16 units) | accepted |
| 2048 flags (4096 code points, 2048 graphemes) | accepted |
| 2049 flags (4098 code points) | refused |
| 100, 101 and 300 formatted stretches | all accepted; the answer listed 100 formatted stretches each time |

So "1-4096 characters after entities parsing" counts code points, not UTF-16 units and not
graphemes: the measure for Telegram is `len`. And a message keeps at most 100 formatted
stretches, without an error: rule 10.

## Sources

Read on 2026-12-10: https://core.telegram.org/bots/api (sendMessage; Formatting options).
