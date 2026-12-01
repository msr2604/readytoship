# Versioning

readytoship follows [Semantic Versioning](https://semver.org). Before 1.0.0, any minor release
(0.x) may break the guarantees on this page. Breaking changes are listed in the
[changelog](../CHANGELOG.md).

## What a release keeps stable

From 1.0.0, within a major version:

- Commands and options keep their meaning; new ones may be added.
- The [exit codes](usage.md#exit-codes) keep their meaning.
- A check's id is never reused for a different check. A removed check is listed in the
  changelog.
- A finding id depends only on its check and subject, so baselines keep working across
  releases.
- The JSON report follows [`report-v1.schema.json`](schemas/report-v1.schema.json). Fields may
  be added; a field is never removed or changed in meaning without a new schema version.
- The SARIF mapping in [Output formats](output-formats.md#sarif) is kept.

## What a release may change

- Rule data. Deadlines, required levels, reason codes and SDK lists change when the stores
  change them. A patch release may update them, which can change a build's result.
- Checks. A minor release may add checks, which can add findings.
- Text output. The report you read in a terminal may be reworded or reordered. Programs should
  read JSON or SARIF.
- Levels. A finding's level may change when the evidence about enforcement changes, for
  example a `note` becomes a `blocker` once App Store Connect starts rejecting it.

## Rule data freshness

Every section of the rule data records the day it was last checked against its official
source. `readytoship rules` lists them, and reports mention any section not checked for more
than 90 days.
