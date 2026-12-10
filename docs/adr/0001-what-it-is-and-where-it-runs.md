# ADR 0001: What it is and where it runs

- Status: accepted
- Date: 2026-12-10
- Decided by: owner

## Context

Taaada has two halves ([intent](../intent/0001-taaada.md)):

- **Announcing:** a release of one of the owner's projects, or a new blog post on tshia.ng,
  appears in the owner's public Telegram channel.
- **Relaying:** what the owner writes in the channel by hand also appears on his Mastodon and
  Bluesky accounts.

It is a service without a user interface. Nobody installs it, so nothing is signed for users, no
store is involved and no update reaches a user's device. Readers subscribe to the channel.

Announcing starts from an event GitHub already has. Relaying starts from a channel post, and
GitHub has no event for that. The owner runs a hardened VPS for tshia.ng (repository `infra`,
Rocky Linux 10, Caddy); so far it serves static sites only.

## Options

- **A: everything in GitHub Actions.** Announcing runs on the `release` event in each project's
  repository. Relaying runs on a schedule. A schedule runs at most every 5 minutes, can be
  delayed or dropped under load, and is disabled in a public repository after 60 days without
  activity. GitHub's terms forbid, on hosted runners, activity "unrelated to the production,
  testing, deployment, or publication of the software project"; relaying personal posts is hard
  to fit under that. Nothing runs on the server.
- **B: split.** Announcing as in A. Relaying is a small service on the owner's server and passes
  a post on within seconds. Two places to maintain, and the bot's token is a secret in every
  project repository that announces.
- **C: everything on the server.** One service relays and also watches the release and blog
  feeds. One place and no token in the project repositories, but the service has to remember
  what it has already announced, and a new project means a change on the server.

Claude recommended B, with long polling (`getUpdates`) instead of a webhook on the server.

## Decision

"Es muss nicht alles an einem Ort sein, damit hab ich wenig Probleme. Wir nehmen B."

- Announcing runs in GitHub Actions, in the repository of each project that announces, on
  `release` with type `published`.
- Relaying runs as a service on the owner's server.
- The relay asks Telegram for updates itself (long polling with `getUpdates`). It does not take
  a webhook.

## Consequences

- The relay opens no port. The firewall and Caddy on the server stay as they are.
- Telegram keeps updates for at most 24 hours. The relay catches up after a restart or an outage
  shorter than that; posts from a longer outage are lost and have to be posted by hand.
- `getUpdates` does not work while a webhook is set for the bot. Nothing may ever set one.
- The relay is the first service on the server that holds credentials: the bot token, a Mastodon
  access token and a Bluesky app password. It runs as its own user without privileges. The
  Mastodon and Bluesky credentials exist only on the server, never in a GitHub repository.
- How the relay gets onto the server is a role in `infra` or a deployment of its own; that is
  part of the stack decision (ADR 0002).
- Every announcing repository holds the bot token. GitHub's documentation says a compromised
  action "would have access to all secrets configured on your repository", and that anyone with
  write access to a repository can read its secrets. So the token is not a repository secret
  (owner, 2026-12-10: "ja"):
  - the token is a secret of a GitHub environment, which is "only available to workflow jobs
    that reference the environment"; only the announcing job references it;
  - the environment allows release tags only, no branch;
  - no required reviewer: an approval before every announcement would contradict the intent,
    which wants a release to appear without the owner doing anything;
  - the announcing job uses no third-party action; it sends the message itself;
  - every other action in those repositories stays pinned to a full commit SHA;
  - the bot gets one right in the channel, posting messages, and nothing else;
  - a leaked token is revoked at @BotFather.
- The documentation does not say in so many words that a job from a ref the environment does
  not allow gets no environment secret. A trial on 2026-12-10 confirmed it, see *Confirmed by
  trial* below.
- Environment secrets and the tag rule are free for public repositories only (GitHub Free). An
  announcing repository that is private would need GitHub Pro.
- A leaked token lets someone post to the channel as the bot. Whether the relay would pass such
  a post on to the networks depends on whether it can tell the bot's posts from the owner's.
  The Bot API documentation does not say whether a bot receives `channel_post` for its own
  messages. A test on a private channel settles this before the first version.
- `published` also fires for pre-releases and for a draft that gets published; saving a draft
  does not fire it. The intent says every release is posted, so no filter.
- Whether a reusable workflow in the Taaada repository can be called from the project
  repositories of a personal account, and how the secret is passed, the documentation does not
  say clearly (`secrets: inherit` is described for organizations and enterprises only). Expect
  one secret per repository, passed by name; confirm with a test.
- "The first release tests an update from start to end" means here: the first version is rolled
  out to the server, then a second one over it, and both halves are checked after each.

## Confirmed by trial

Run on 2026-12-10 in the scratch repository `niklastshiang/taaada-trial`, which called a trial
workflow on the branch `trial` of Taaada. The scratch repository `niklastshiang/taaada-trial` and the branch `trial` were deleted on 2026-12-10 (owner); the links to their runs no longer resolve, and the run ids stay as the record. Its environment `announce` allowed tags matching `v*`
and held a dummy secret; Taaada's own repository had no environment. The workflow reported only
whether the secret was empty and how long it was.

| Run | Result |
|---|---|
| A push to the branch `main` ([48574760275](https://github.com/niklastshiang/taaada-trial/actions/runs/48574760275)) | The job with the environment failed before any step: "Branch "main" is not allowed to deploy to announce due to environment protection rules." |
| The tag `v1` ([48574920804](https://github.com/niklastshiang/taaada-trial/actions/runs/48574920804)) | The job with the environment got the secret (17 characters); the job without it got an empty one |
| The tag `other-1` ([48574933628](https://github.com/niklastshiang/taaada-trial/actions/runs/48574933628)) | Refused: "Tag "other-1" is not allowed to deploy to announce due to environment protection rules." |
| Started by hand on `v1` and on `main` | As the pushes: the tag got the secret, the branch was refused |

- A job in a called workflow uses the environment of the calling repository: every deployment
  record is in `taaada-trial`, none in `taaada`.
- The secret reaches the called job when the caller passes it by name, and also with
  `secrets: inherit`, for two repositories of the same personal account.
- A new environment says `can_admins_bypass: true`. The owner is the admin and his push to a
  branch was refused all the same; the setting is switched off in every announcing repository
  anyway.
- The bot and its own posts, on the private test channel: after the bot had sent twelve
  messages, `getUpdates` held only the owner's own post. The bot is not told about its own
  channel posts, so a post made with a leaked token would not be relayed to the networks.
- With the real workflow (announce-release-9, 2026-12-10): the scratch repository's caller,
  pinned to Taaada's `e420899`, was started by hand on a branch named `v5`, like the tag of an
  existing release, so that `prepare` succeeded and only the environment stood between the run
  and the token. `send` was refused before any step ("Branch "v5" is not allowed to deploy to
  announce due to environment protection rules."), and nothing was posted
  ([48622353950](https://github.com/niklastshiang/taaada-trial/actions/runs/48622353950)).
- The bot's rights (announce-release-9, 2026-12-10): the owner took every right of the bot in
  the test channel away except posting messages and, by his choice, posting stories;
  `getChatMember` then showed `can_post_messages`, `can_post_stories` and `can_manage_chat`,
  which Telegram does not let an administrator lose. With these rights the workflow posted
  ([48623018707](https://github.com/niklastshiang/taaada-trial/actions/runs/48623018707)).
  Posting is enough; the bot in the public channel gets the same rights.
- Not tried: a tag pushed by someone without the right to push tags, and a caller owned by
  someone else. Neither exists for the owner's repositories.

## Sources

All read on 2026-12-10.

- https://core.telegram.org/bots/api (Update, getUpdates, setWebhook)
- https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows
  (`schedule`, `release`)
- https://docs.github.com/en/site-policy/github-terms/github-terms-for-additional-products-and-features
  (Actions; version effective 2026-08-27)
- https://docs.github.com/en/actions/reference/security/secure-use
- https://docs.github.com/en/actions/reference/workflows-and-actions/deployments-and-environments
- https://docs.github.com/en/actions/how-tos/write-workflows/choose-what-workflows-do/use-secrets
- https://docs.github.com/en/actions/how-tos/reuse-automations/reuse-workflows
