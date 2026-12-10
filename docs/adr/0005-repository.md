# ADR 0005: Repository

- Status: accepted
- Date: 2026-12-10
- Decided by: owner

## Context

The owner's principle is GitHub; public or private is decided per project. Taaada has no store,
so nobody has to submit anything by hand. Stickler, `infra` and tshia.ng are public
repositories of the owner's account `niklastshiang`.

The announcing workflow lives in Taaada and is called from the repository of each project that
announces ([ADR 0001](0001-what-it-is-and-where-it-runs.md)). GitHub's documentation says a
public repository can call only workflows stored in a public repository.

## Options

- **A: public from the first push.** The announcing workflow can be tested with a real release
  in Stickler at once. Standard runners cost nothing. Unfinished work is visible from the first
  commit.
- **B: private first, public later.** Nothing unfinished is visible. CI draws on the monthly
  allowance of GitHub Free (12 US dollars), the announcing half cannot be tested with Stickler
  until the switch, and the whole history is scanned for secrets before it (principle
  *Secrets*).

Claude recommended A: unlike `infra`, the repository describes no real server, only code, and
the credentials never live in it.

## Decision

"a": public from the first push, as `niklastshiang/taaada`.

## Consequences

- Every commit is fit to be public from the first one: no secrets, and no address or name that
  must stay private. gitleaks runs in the pre-commit hook and in CI from the first commit.
- The repository is created and pushed in step 5 of the kickoff, after the owner says yes once
  more.
- GitHub and AI-generated code: neither the Terms of Service (effective 2026-04-27) nor the
  Acceptable Use Policies restrict it in repositories or ask for a label. The terms place the
  responsibility on the user: "You are responsible for Your Content and any harm resulting from
  it." The README says how the project was made (principle *How it was made*).
- The channel's bot token is a secret of a GitHub environment in each announcing repository,
  never in Taaada's own repository. Taaada's CI needs no secret.
- Nothing is published to PyPI. What the role in `infra` installs is a wheel attached to a
  GitHub release ([ADR 0002](0002-stack.md)).

## Sources

All read on 2026-12-10.

- https://docs.github.com/en/site-policy/github-terms/github-terms-of-service
- https://docs.github.com/en/site-policy/acceptable-use-policies/github-acceptable-use-policies
- https://docs.github.com/en/actions/reference/workflows-and-actions/reusing-workflow-configurations
- https://docs.github.com/en/billing/concepts/product-billing/github-actions
