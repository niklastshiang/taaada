# ADR 0004: Licence

- Status: accepted
- Date: 2026-12-10
- Decided by: owner

## Context

The licence is fixed on Day 1: in Stickler a late change touched every file that names it. The
owner's other projects (Stickler, `infra`, tshia.ng) are under GPL-3.0-or-later.

Taaada ships no assets, data or models. Its seven runtime packages are installed from PyPI, not
bundled ([ADR 0003](0003-versions.md)):

| Package | Licence on PyPI |
|---|---|
| httpx, httpcore, idna | BSD-3-Clause |
| h11, anyio | MIT |
| certifi | MPL-2.0 |
| regex | Apache-2.0 AND CNRI-Python |

`regex` derives from the `re` module of CPython; its licence file says that part is "licensed
under CNRI's Python 1.6" licence and everything added is under Apache 2.0. The FSF's licence
list calls the licence of Python 1.6b1 through 2.0 "incompatible with the GNU GPL", because it
is governed by the laws of Virginia. No statement by the FSF was found on `regex` itself, or on
a GPL program that imports such a package at run time without shipping it. Claude is not a
lawyer; what is certain is that the question arises under the GPL and not under MIT.

## Options

- **A: MIT.** The question about `regex` does not arise and nothing extra has to be written.
  Others may use the code in closed software. Not the licence of the owner's other projects.
- **B: GPL-3.0-or-later with an additional permission** to combine the program with `regex`, the
  way the FSF describes for libraries with an incompatible licence. Almost uniform with the
  other projects, but the clause has to be worded and carried in every place that names the
  licence.
- **C: GPL-3.0-or-later without `regex`.** Uniform with the other projects, but needs another
  way to count graphemes, which changes ADR 0002 and 0003 and was not researched.

Not put forward: AGPL-3.0-or-later has the same question as the GPL, and its section 13 is
about programs that answer users over a network, which Taaada does not. Apache-2.0 adds a
patent clause a small relay does not need.

Claude recommended A.

## Decision

"ja" to MIT.

## Consequences

- `LICENSE` holds the MIT text from https://spdx.org/licenses/MIT.txt with the owner's name and
  the year 2026.
- `pyproject.toml` says `license = "MIT"` and `license-files = ["LICENSE"]`; the README and
  every other place that names a licence say MIT.
- Every licence of a runtime package permits use from an MIT-licensed program. A new runtime
  dependency is checked against this before it is added, and a copyleft one (GPL, AGPL) is a
  question for the owner.
- The workflow file that other repositories call is under MIT too; the owner's GPL-licensed
  repositories may call it.
- Taaada's licence differs from the owner's other projects. Code copied from them into Taaada
  (the floor guard, check scripts) is the owner's own, so he may put it under MIT here;
  `scripts/ai_usage.py` comes from the kickoff plugin and keeps that plugin's terms.

## Sources

All read on 2026-12-10.

- https://pypi.org/pypi/httpx/json, and the same address for httpcore, h11, anyio, certifi, idna,
  regex
- https://raw.githubusercontent.com/mrabarnett/mrab-regex/hg/LICENSE.txt
- https://www.gnu.org/licenses/license-list.html (Apache 2.0, Modified BSD, Expat, MPL 2.0, the
  Python licences)
- https://spdx.org/licenses/CNRI-Python.html and
  https://spdx.org/licenses/CNRI-Python-GPL-Compatible.html
- https://www.gnu.org/licenses/gpl-faq.html
- https://www.gnu.org/licenses/agpl-3.0.txt (section 13)
- https://spdx.org/licenses/MIT.txt
