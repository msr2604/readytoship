# Recall study: protocol

Fixed on 2026-12-16, before data collection.

**Question.** Of real store refusals whose reason is public and whose refused build can be
downloaded, how many does readytoship report before upload?

**Sets.** A pilot of 21 refusals is the development set: three readytoship bugs were fixed using
it (0.7.1). New cases are the held-out set. Report them apart, with results for 0.7.0 and 0.7.1.

## A case is usable when all hold

1. The store's reason is public and specific: an ITMS code, a quoted Play Console message or a
   quoted review email, in an issue, pull request, commit, discussion or release note.
2. The refusal can be dated (the day it was posted is fine).
3. The refused build, or the release build of that exact version, can be downloaded from a
   stable public URL, pinned by tag or version.
4. It is a real app, not an SDK, plugin or template.
5. The refusal concerns the build, not only listing text, screenshots or the account. Other
   refusals are recorded as dropped and still count in the funnel.

Mark the version match as uncertain when it isn't exact.

## Rules

- Never upload anything to a store or service. Never post, comment or open issues.
- No store downloads: public GitHub or F-Droid URLs only.
- Skip any repository in the pilot.

## Budget

Each of the four search groups stops at about 15 usable cases, or when its searches are exhausted.
At most 1 GB of builds per group; a single build over 250 MB is skipped and logged.

## Running readytoship

    uvx readytoship@0.7.0 check --json --fail-on note --as-of <refusal date> FILES
    uvx readytoship@0.7.1 check --json --fail-on note --as-of <refusal date> FILES

Classify each known problem:

- `caught-blocker`: a blocker or due finding names it.
- `caught-note`: only a note finding names it.
- `partial`: a finding is near it but names a different cause.
- `missed`: readytoship has a check for this kind of problem and said nothing.
- `no-check`: no readytoship check covers this kind of problem.

Blockers the store didn't mention are recorded but not judged.

## What differed from this protocol

- 0.7.0 and 0.7.1 gave the same result on every problem, so the write-up reports 0.7.1.
- `caught-blocker` above includes due findings. The data now has them apart (`level_071`).
- 8 rows were warnings on builds the store accepted. They are in `warnings.csv`, not in the counts.
- The budget section was in the working protocol from the start but was left out of the first
  published copy.

## Later re-tally (2026-12-17)

The same 66 problems were re-run with 0.9.0. `due` is counted on its own there, and the result is
read from the expected check's level. 0.9.0 was built using these cases, so that run is not held
out.
