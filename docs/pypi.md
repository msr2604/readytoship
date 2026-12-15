# readytoship

readytoship checks a built Android or iOS app (`.apk`, `.aab`, `.ipa` or `.app`) against the
current rules of Google Play and the App Store, and reports what the store will refuse or what
will behave differently, with the rule's source and how to fix it.

```bash
uvx readytoship app-release.aab   # uv fetches Python 3.12 if needed
pipx install readytoship           # or keep it installed
readytoship MyApp.ipa
```

```text
$ readytoship element.apk
NOT READY: 1 blocker to fix before you upload. Also 15 notes.
im.vector.app 1.6.62 (element.apk)  — rules as of 2026-12-15 (UTC)
Built with React Native

BLOCKER: the store refuses it now

  Targets API 35; Google Play needs API 36.  [target-api]
    Refused for new apps and updates since 2026-08-31 (extensions ended 2026-11-01).
    Fix: Set targetSdk = 36 and test the behaviour changes of each level.

NOTE: 15 to review once (foreground-services 9, play-permissions 3, release-build 2, large-screens
1). Add --notes to show them.

PASSED: 16kb-pages, edge-to-edge, exported-components, play-billing
```

readytoship reads the build itself, with no SDK, Xcode or device, so native, Flutter, React
Native and Kotlin Multiplatform apps are checked the same way. The known exception is an app
whose own code runs in a JavaScript runtime that can call any platform API, as in NativeScript:
there the binary doesn't show which APIs the app uses. Output is text, Markdown, JSON or SARIF.

- [Documentation](https://github.com/msr2604/readytoship/tree/main/docs)
- [Checks](https://github.com/msr2604/readytoship/blob/main/docs/checks/index.md) and
  [deadlines](https://github.com/msr2604/readytoship/blob/main/docs/deadlines.md)
- [Continuous integration](https://github.com/msr2604/readytoship/blob/main/docs/ci.md)
- [Changelog](https://github.com/msr2604/readytoship/blob/main/CHANGELOG.md)

Licensed under the Apache License 2.0.
