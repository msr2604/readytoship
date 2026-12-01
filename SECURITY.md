# Security policy

readytoship reads app files that may come from anywhere, so a file that crashes it, makes it
hang or use unbounded memory, or makes it read or write outside what it was given is a
security problem.

## Reporting a vulnerability

Report it privately through GitHub: open the repository's **Security** tab and choose
**Report a vulnerability**. Please do not open a public issue.

Include the readytoship version (`readytoship --version`), the command you ran, and, if you
can, the smallest file that shows the problem. Examples of what counts:

- a crafted `.apk`, `.aab`, `.ipa` or `.app` that crashes readytoship, hangs it, or makes it
  use far more memory than the file's size
- reading or writing a file outside the paths given on the command line
- a report (text, JSON or SARIF) containing content that executes in a viewer, for example
  script injected into a SARIF viewer through an app's name

You will get a reply within a week. Fixes are released as soon as they are ready, and
reporters are credited unless they prefer not to be.

## Scope

readytoship never runs the apps it checks and never connects to the network. It reads the
files it is given and writes only what it is asked to: the report, and a baseline file when
`--write-baseline` is used.

## Supported versions

Only the latest release receives security fixes.
