# readytoship

readytoship checks a built Android or iOS app (`.apk`, `.aab`, `.ipa` or `.app`) against the
current rules of Google Play and the App Store, and reports what the store will refuse or what
will behave differently, with the rule's source and how to fix it.

```bash
uvx readytoship check app-release.aab   # uv fetches Python 3.12 if needed
pipx install readytoship                 # or keep it installed
readytoship check MyApp.ipa
```

```text
$ readytoship check Mattermost-unsigned.ipa --only liquid-glass
com.mattermost.rnbeta 2.46.2 (Mattermost-unsigned.ipa)  — rules as of 2026-11-30 (UTC)
Frameworks found: React Native
Result: breaks 1.

[BREAKS] liquid-glass: Works without UIDesignRequiresCompatibility
  - (breaks) UIDesignRequiresCompatibility (Info.plist) keeps the old look only until you build with the iOS 27 SDK.
      Apple ignores the key in apps built with the iOS 27 SDK or later.
      Fix: Update custom bars, tab bars, sheets and colours for the new design, test them, then
      remove UIDesignRequiresCompatibility from Info.plist.
```

readytoship reads the build itself, with no SDK, Xcode or device, so native, Flutter, React
Native and Kotlin Multiplatform apps are checked the same way. The known exception is an app
whose own code runs in a JavaScript runtime that can call any platform API, as in NativeScript:
there the binary doesn't show which APIs the app uses. Output is text, JSON or SARIF.

- [Documentation](https://github.com/msr2604/readytoship/tree/main/docs)
- [Checks](https://github.com/msr2604/readytoship/blob/main/docs/checks/index.md) and
  [deadlines](https://github.com/msr2604/readytoship/blob/main/docs/deadlines.md)
- [Continuous integration](https://github.com/msr2604/readytoship/blob/main/docs/ci.md)
- [Changelog](https://github.com/msr2604/readytoship/blob/main/CHANGELOG.md)

Licensed under the Apache License 2.0.
