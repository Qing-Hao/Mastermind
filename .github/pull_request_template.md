<!--
Written for someone who has forgotten the conversation that produced this PR,
because that is who reads it. Keep every section; write "none" rather than
deleting one. A heading with nothing under it reads as "not checked".
-->

## In one paragraph

<!-- What this does and why, in words that need no memory of the session. -->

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
