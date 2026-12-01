# Versioning

storeready follows [Semantic Versioning](https://semver.org). Before 1.0.0, a minor release
(0.x) may change anything below; storeready says so in the
[changelog](../CHANGELOG.md).

## What a release keeps stable

From 1.0.0, within a major version:

- **Command line:** commands and options keep their meaning; new ones may be added.
- **Exit codes:** the codes in [Command line](usage.md#exit-codes) keep their meaning.
- **Check ids:** a check's id is never reused for a different check. A removed check is listed
  in the changelog.
- **Finding ids:** a finding's id depends only on its check and subject, so baselines keep
  working across releases.
- **JSON:** the report follows [`report-v1.schema.json`](schemas/report-v1.schema.json).
  Fields may be added; a field is never removed or changed in meaning without a new schema
  version.
- **SARIF:** the mapping in [Output formats](output-formats.md#sarif) is kept.

## What a release may change

- **Rule data.** Deadlines, required levels, reason codes and SDK lists change when the stores
  change them. A patch release may update them, which can change a build's result: that is the
  point of upgrading.
- **New checks.** A minor release may add checks, which can add findings.
- **Text output.** The human-readable report may be reworded or reordered. Use JSON or SARIF
  for anything that parses the output.
- **Levels.** A finding's level may change when the evidence for a rule changes, for example
  when a rule Apple documents turns out to be enforced or not.

## Rule data freshness

Every section of the rule data records the day it was last checked against its official
source. `storeready rules` lists them, and reports mention any section not checked for more
than 90 days. Keeping storeready up to date keeps the rules current.
