# Recall study: real store refusals

**Question.** When Google Play or the App Store really refused an app, would readytoship have
reported the reason before upload?

**Answer.** On 66 refusal problems that were not used to change the 0.7.1 code, readytoship 0.7.1
raised a finding on 41 (62%): 19 (29%) as a blocker, 5 as due and 17 as a note. Where it had a check
for the kind of problem, a finding named the store's reason for 41 of 47 and a different cause for
the other 6.

This is a small case study, not a measured recall rate. The cases were classified once, with no second rater. No other tool was run on the same builds.
The cases were chosen to be visible in a build, so they don't stand for all store refusals.

## How the cases were found

- Searched public GitHub issues, pull requests and commits from 2023 onward in four groups:
  Play policy, Play technical, Apple privacy, Apple other.
- A case counts only if the store's reason is quoted (an ITMS code, a Play Console message or a
  review email), the refusal can be dated, and the refused build, or the release build of that
  version, can still be downloaded from a public URL.
- The rules were written before collection, on the same evening: [PROTOCOL.md](PROTOCOL.md). It was
  first published with the data the next day, so the order can't be checked from outside.
- An AI assistant ran the searches, read the hits, ran readytoship and proposed the result for each
  problem, following the protocol. The author directed the work.
- Each search group stopped at about 15 usable cases.

| Step | Count |
|---|---|
| Search hits (unique per group, not across groups) | more than 15,000 |
| Candidates read | about 265 (168 recorded with a reason to keep or drop) |
| Usable refusals | 59 (29 Google Play, 30 Apple) |
| Refusal problems (some refusals name two) | 66 |

Most cases were dropped because the refused build was never published.

Each build was checked with `readytoship check --json --fail-on note --as-of <refusal date>`.
Apple warnings on builds that were accepted (8 rows) are not refusals and are left out of the
counts. They are in [warnings.csv](warnings.csv).

## Results

| Result | 0.7.1 (held out) | 0.9.0 (not held out) |
|---|---|---|
| Caught as a blocker | 19 | 35 |
| Caught as due (the store refuses later) | 5 | 4 |
| Caught as a note only | 17 | 15 |
| Partly caught (a finding names a nearby cause) | 6 | 3 |
| Missed (a check exists and said nothing) | 0 | 1 |
| No check for this kind of problem | 19 | 8 |
| **Any finding** | **41 (62%)** | **54 (82%)** |

**Held out.** An earlier pilot of 21 refusals was used to fix bugs in 0.7.1, so those cases are
not here. The 0.7.1 column is the fair result for the code. The rule data is not held out: the rules
were written in December 2026 and most of these refusals are from the months before. 0.7.0 and 0.7.1
gave the same result on every problem.

**0.9.0 is not held out.** Versions 0.8.0 to 0.9.0 added the app-icon, iPad-orientation,
debug-signing and Wear checks, and fixed the bugs this study found. All were built using these
cases. The column shows what changed, not how the tool does on new apps.

### What the levels mean here

- **Play policy refusals are notes by design.** They turn on Play Console forms and in-app
  disclosure screens, which a build does not contain. readytoship names the permission. 12 of the
  17 notes come from two checks (`play-permissions`, `foreground-services`) that also give a note to
  about a third of all F-Droid apps, so such a note is weak evidence. Without them the share is 29
  of 66 (44%).
- **The 5 due results in 0.7.1.** Four are Play refusals during the 2026 extension period, which
  those apps did not have. One is a January 2026 refusal: 0.7.1 had no history of past rules, so it
  judged the build against the level required today. Rule history was added in 0.9.0.
- **The 4 due results in 0.9.0** are the Play refusals during the 2026 extension period. The apps
  had no extension and were refused. Since 0.9.1 they are blockers.
- **The one miss** is an icon-alpha refusal whose published build has an opaque icon. The refused
  build was probably not the one published.

## Limits

- 28 of 66 problems have an uncertain build match: the issue does not name the refused version,
  so the last release before the refusal was used. On the 38 certain ones the 0.7.1 shares are
  close (63% any finding; 13 blockers and 2 due).
- "Missed" and "no check" are a judgement about what a check is meant to cover. With the 6 partial
  catches counted as misses, 6 of 47 (13%) were missed.
- 22 of the 24 blocker and due catches come from three checks that read one value (purpose
  strings, target level, SDK version). Android lint and Xcode's validation report some of the same.
- One 2023 case (R19, R20) quotes two store messages without saying the upload failed, and
  ITMS-90078 is usually a warning. Without it the shares change by at most one point.
- This measures recall only. Extra findings were recorded but not judged.
- The sample leans to small, young open-source apps. Large apps rarely publish refused builds.
- No public refused builds were found for 16 KB pages, 64-bit, exported components, UIWebView
  or launch screens, so those checks are not tested here.

## Data

[cases.csv](cases.csv) has one row per problem:

| Column | Meaning |
|---|---|
| `id` | R01 to R66 |
| `refusal` | F01 to F59; problems from the same refusal share one |
| `store`, `lane` | which store, which search group |
| `refusal_month` | month of the refusal |
| `refusal_code` | ITMS code when Apple gave one |
| `expected_check` | the readytoship check that should report it, or `none` |
| `build_match` | `certain` (exact or release build of that version) or `uncertain` |
| `result_070`, `result_071`, `result_090` | result on each version, as the protocol classes it |
| `level_071` | as `result_071`, with due findings apart from blockers |

App names, repositories and links are left out so the apps can't be identified. The builds
(2.6 GB) are not shared.
