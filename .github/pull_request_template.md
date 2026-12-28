<!--
Written for someone who has forgotten the conversation that produced this PR,
because that is who reads it. Keep every section; write "none" rather than
deleting one. A heading with nothing under it reads as "not checked".
-->

## In one paragraph

<!-- What this does and why, in words that need no memory of the session. -->

## Where this sits

<!-- The map, for a reader who has lost the thread. Goal on the left, then the parts of the
app, then every PR of this piece of work, numbered in the order to merge. Move the blue
"YOU ARE HERE" to this PR. The same map goes in every PR of the set: when one is added or
dropped, update them all. A PR on its own keeps the map, with one box. -->

```mermaid
%%{init: {"flowchart": {"nodeSpacing": 12, "wrappingWidth": 340, "padding": 8}}}%%
flowchart LR
  goal["What the whole piece of work<br/>is for, in a few words"]
  goal --> a0(["Part of the app"])
  a0 --> p1["1. What this PR does"]
  a0 --> p2["YOU ARE HERE: 2. What this PR does"]
  goal --> a1(["Another part"])
  a1 --> p3["3. What this PR does"]
  classDef here fill:#1f5eff,stroke:#1f5eff,color:#ffffff,font-weight:bold
  class p2 here
```

The numbers are the order to merge in.

- **Needs first:** <!-- link the PR below this one, or "nothing" -->
- **Comes next:** <!-- link the PR above it, or "nothing" -->
- **On the screen:** <!-- before, then after, in a user's words. "nothing" if not visible. -->

## Kind of PR

<!-- Exactly one. See "How a change lands" in CLAUDE.md. -->
- [ ] **Decision**: PROMPT.md / CLAUDE.md only, no code
- [ ] **Code** that follows decisions already on `main` (cite them: amendment N, non-negotiable N)
- [ ] **Fix**: a bug, with a test that fails without the fix

## What changes existing behaviour

<!-- A rule that fires differently, a payload key, a write path, a test edited to stay green.
"Nothing: this only adds" is a valid answer, and the common one. -->

## Numbers this PR claims

<!-- Re-check each against main just before merging; another branch may have taken it. -->
- Release version: <!-- the new top entry in releases.json; every PR has one -->
- PROMPT.md amendment: none
- Export version: unchanged
- FR numbers: none

## Read these first

<!-- 2-4 files and what to look for in each, so a review starts in the right place. -->
1.

## Verification

- [ ] CI green
- [ ] Regression test (a fix: which test fails on `main`; a feature: which test pins the new behaviour)
- [ ] Looked at the page, for anything visible. Name what was clicked, or say "not visible".
- [ ] `node scripts/map_sweep.js`, if the map changed. Otherwise "map untouched".

## Not covered

<!-- What was not tested and what is left to decide. "none" if none. -->
