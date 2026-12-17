# Recall study: real store refusals

**Question.** When Google Play or the App Store really refused an app, would readytoship have
reported the reason before upload?

**Answer.** On 66 refusal problems that were not used to build the tool, readytoship 0.7.1 raised
a finding on 41 (62%), 24 of them (36%) as a blocker. Where it had a check for the kind of problem,
it caught 41 of 47 and partly caught the other 6. It missed none.

## How the cases were found

- Searched public GitHub issues, pull requests and commits from 2023 onward in four groups:
  Play policy, Play technical, Apple privacy, Apple other.
- A case counts only if the store's reason is quoted (an ITMS code, a Play Console message or a
  review email), the refusal can be dated, and the refused build, or the release build of that
  version, can still be downloaded from a public URL.
- The rules were fixed before collection: [PROTOCOL.md](PROTOCOL.md).

| Step | Count |
|---|---|
| Search hits | about 15,000 |
| Read by hand | about 200 |
| Usable refusals | 59 (29 Google Play, 30 Apple) |
| Refusal problems (some refusals name two) | 66 |

Most cases were dropped because the refused build was never published.

Each build was checked with `readytoship check --json --fail-on note --as-of <refusal date>`.
Apple warnings on builds that were accepted (8 rows) are left out.

## Results

| Result | 0.7.1 (held out) | 0.9.0 (not held out) |
|---|---|---|
| Caught as a blocker | 24 | 35 |
| Caught as due (the store refuses later) | counted as blocker | 4 |
| Caught as a note only | 17 | 15 |
| Partly caught (a finding names a nearby cause) | 6 | 3 |
| Missed (a check exists and said nothing) | 0 | 1 |
| No check for this kind of problem | 19 | 8 |
| **Any finding** | **41 (62%)** | **54 (82%)** |

**Held out.** An earlier pilot of 21 refusals was used to fix bugs in 0.7.1, so those cases are
not here. The 0.7.1 column is the fair result.

**0.9.0 is not held out.** Versions 0.8.0 to 0.9.0 added the app-icon, iPad-orientation,
debug-signing and Wear checks, and fixed the bugs this study found. All were built using these
cases. The column shows what changed, not how the tool does on new apps.

### What the levels mean here

- **Play policy refusals are notes by design.** They turn on Play Console forms and in-app
  disclosure screens, which a build does not contain. readytoship names the permission.
- **The 4 due results** are Play refusals during the 2026 extension period. 0.9.0 reported them
  as due; the apps had no extension and were refused. Since 0.9.1 they are blockers.
- **The one miss** is an icon-alpha refusal whose published build has an opaque icon. The refused
  build was probably not the one published.

## Limits

- 28 of 66 problems have an uncertain build match: the issue does not name the refused version,
  so the last release before the refusal was used. On the 38 certain ones the 0.7.1 shares are
  almost the same (63% any finding, 39% blocker).
- This measures recall only. Extra findings were recorded but not judged.
- The sample leans to small, young open-source apps. Large apps rarely publish refused builds.
- No public refused builds were found for 16 KB pages, 64-bit, exported components, UIWebView
  or launch screens, so those checks are not tested here.

## Data

[cases.csv](cases.csv) has one row per problem:

| Column | Meaning |
|---|---|
| `id` | R01 to R66 |
| `store`, `lane` | which store, which search group |
| `refusal_month` | month of the refusal |
| `refusal_code` | ITMS code when Apple gave one |
| `expected_check` | the readytoship check that should report it, or `none` |
| `build_match` | `certain` (exact or release build of that version) or `uncertain` |
| `result_071`, `result_090` | result on each version |

App names, repositories and links are left out so the apps can't be identified. The builds
(2.6 GB) are not shared.
