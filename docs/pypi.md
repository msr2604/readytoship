# storeready

storeready checks a built Android or iOS app (`.apk`, `.aab`, `.ipa` or `.app`) against the
current rules of Google Play and the App Store, and reports what the store will refuse or what
will behave differently, with the rule's source and how to fix it.

```bash
pipx install storeready
storeready check app-release.aab
storeready check MyApp.ipa
```

```text
$ storeready check Mattermost-unsigned.ipa --only liquid-glass
com.mattermost.rnbeta 2.46.2 (Mattermost-unsigned.ipa)  — rules as of 2026-11-30
Frameworks found: React Native
Result: breaks 1.

[BREAKS] liquid-glass: Works without UIDesignRequiresCompatibility
  - (breaks) UIDesignRequiresCompatibility keeps the old look only until you build with the iOS 27 SDK.
      Apple ignores the key in apps built with the iOS 27 SDK or later.
      Fix: Update custom bars, tab bars, sheets and colours for the new design, test them, then
      remove UIDesignRequiresCompatibility from Info.plist.
```

storeready reads the build itself, so native, Flutter, React Native and Kotlin Multiplatform
apps are checked the same way, with no SDK, Xcode or device. Output is text, JSON or SARIF.

- [Documentation](https://github.com/msr2604/storeready/tree/main/docs)
- [Checks](https://github.com/msr2604/storeready/blob/main/docs/checks/index.md) and
  [deadlines](https://github.com/msr2604/storeready/blob/main/docs/deadlines.md)
- [Continuous integration](https://github.com/msr2604/storeready/blob/main/docs/ci.md)
- [Changelog](https://github.com/msr2604/storeready/blob/main/CHANGELOG.md)

Licensed under the Apache License 2.0.
