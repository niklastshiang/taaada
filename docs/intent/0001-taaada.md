# Intent: Taaada

Confirmed by the owner on 2026-12-10 (interview). The spec is not written yet.

The interview corrected three guesses. The channel is not a bot-only notice board: the owner
writes there himself. The direction is channel first: what he writes in the channel goes out to
the networks, not the other way round. Long texts are split into several posts, not cut short
with a link back to the channel.

- **Outcome:** A public Telegram channel is the owner's only place to write. What he writes
  there by hand also appears on his Bluesky and Mastodon accounts. Releases of Stickler,
  saeksiboii and later Tiggidy Taggidy, and new blog posts on tshia.ng, appear in the channel
  on their own, and only there.
- **User:** People who want everything from the owner read the channel. People who follow him
  on Bluesky or Mastodon get only what he wrote himself.
- **First version:** not asked in the interview; see *Open*.
- **Afterwards:** Tiggidy Taggidy joins when it has releases. Nothing else was named.
- **Distribution:** Nobody installs anything. Readers subscribe to the channel, which the
  footer of tshia.ng links once it exists.
- **Success:** The owner writes once, in the channel, and copies nothing. A release or a blog
  post shows up in the channel without him doing anything; a release message is detailed
  enough that new features are clear. Nothing on the networks looks like a bot.
- **Out of scope:** Taking posts from the networks into the channel. A filter for small
  releases: every release is posted. Bringing replies and reactions from the networks back
  into the channel. Translating messages. Following deletions automatically. Considered and
  dropped: a ready-made feed bot from a third party, and cutting long texts short with a link
  to the channel.
- **Open:**
  - What the first version covers, and in which order the parts come.
  - Where the part runs that waits for channel posts: the owner's server or a schedule in
    GitHub Actions.
  - What happens to pictures: Telegram has no alternative text.
  - Whether the bot is told about its own channel messages. If it is not, that alone keeps
    releases off the networks. Claude assumed this; it is not checked.
  - The channel's address (`t.me/taaada` is not checked) and its language. Claude suggested
    each message in the language of its source; the owner has not confirmed that.
