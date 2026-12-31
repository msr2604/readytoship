# FAQ

## Why check a build before uploading?

Both stores add required changes every year: a new target API level, 16 KB memory pages,
privacy manifests, purpose strings, a new SDK minimum. A build can break one of them, often
through an SDK, and nobody notices until the upload is refused or App Store Connect sends an
email. Apple's [2025 App Store Transparency Report](https://www.apple.com/legal/app-store/transparency/2025/)
counts 2,093,244 rejected submissions.

## How does it compare with other tools?

| Tool | Looks at | Good for |
|---|---|---|
| Android lint | Your source, as you build | Catching a low target API, and much else, while you code |
| APK Analyzer, `zipalign -c -P 16`, Google's ELF alignment script | A built APK | Checking 16 KB alignment, with the Android SDK installed |
| Xcode's privacy report | An archive | Seeing what the privacy manifests in your app declare |
| [Greenlight](https://github.com/RevylAI/greenlight) | Your source, or a built app for either store | More policy and source checks, such as private APIs and app icons |
| [gpc preflight](https://yasserstudio.github.io/gpc/commands/preflight) | A built Android app | Many Android checks next to a Play Console command line |
| [fastlane precheck](https://docs.fastlane.tools/actions/precheck/) | Your App Store listing text, through App Store Connect | Catching listing problems, such as placeholder text or mentions of other platforms |
| Play Console, App Store Connect | The uploaded build | The stores' own verdict |

They are worth using. A [study](../studies/tool-comparison/README.md) ran readytoship and seven
other free tools on the same builds, and shows what each one missed. readytoship adds one check of the finished build for both stores, before
you upload and without an SDK: it covers code that SDKs add, names the version that fixes a
known problem, and reports rules that haven't started yet. Source-code scanners look for patterns in your code; readytoship reads the
compiled manifest, binaries and `Info.plist`, which is what the store sees. Each check's page
lists what it can't see ([limitations](checks/index.md)).

## How far can I trust the findings?

A finding states a fact about the build and gives it a level. The studies below check the
facts. None of them uploads a build to a store, so whether a store refuses a `blocker` build
is not measured directly.

In the [precision study](../studies/precision/README.md) of versions 0.5.1 and 0.5.2,
independent tools confirmed the stated fact for 85 of a stratified sample of 94 findings, and
for 92 after a hand review. Its [limits](../studies/precision/README.md#limits) say what that
does and doesn't show: it is not a rate for all findings, and it didn't measure misses.

To measure what readytoship misses, a [recall study](../studies/recall/README.md) took 59 real
store refusals from public GitHub issues. On cases not used to change its code, version 0.7.1
reported a finding for 62% of the problems, 29% as a blocker. Where it had a check, a finding
named the store's reason for 41 of 47 problems and a different cause for the other 6. The rest had
no check yet. It is a small study with one rater, and no other tool was run for comparison.

[studies/validation](../studies/validation/README.md) compares readytoship's results with
pyelftools, `aapt2`, `zipalign` and `nm`, with 17 App Store Connect issue emails quoted in
public GitHub issues (many are ITMS-91053 notices, not rejections), and with apps the App Store
accepted. Where a rule turned out stricter than the stores, it became a note; the latest
example is the [App Store cross-check](../studies/appstore-crosscheck/README.md) behind
changes in 0.5.1 and 0.5.2.

Of 3,264 F-Droid apps updated in the year to 2026-11-30, version 0.5.1 reports a
`target-api` blocker for 785 (24.1%): they target an API level below the one Google Play has
required of updates since 2026-11-01, which is API 36 for phone apps. The figure is from the
0.5.1 run described in the [F-Droid study](../studies/fdroid/README.md). Many F-Droid apps
aren't on Play, so this is not a count of refused uploads.

## Does readytoship upload my app or collect data?

No. It works offline and never runs the app; see [Files and network](usage.md#files-and-network).

## Which frameworks does it support?

readytoship reads the built app rather than the source, so the same checks run whatever
framework built it: native, Flutter, React Native, Kotlin Multiplatform and others.

One exception is known. When the app's own code runs in a JavaScript runtime that can call any
iOS API, as in NativeScript, the binary doesn't show which APIs that code uses. The
[precision study](../studies/precision/README.md) found the evidence for such an app wrong in
both directions. Since 0.6.0, `usage-descriptions` adds a note to a NativeScript app saying
that calls made from JavaScript weren't checked.

readytoship also recognises some frameworks from files in the build: Flutter, React Native and
Unity on both platforms; .NET MAUI / Xamarin, Godot, Go mobile and SDL on Android; Capacitor
and Cordova on iOS. A recognised framework is listed in the report, and for some findings the
fix names the framework version that solves the problem.

## The report says "No native libraries found", but my app has native code

Apps installed from Google Play are split. The native libraries are in a split APK such as
`split_config.arm64_v8a.apk`, not in `base.apk`. Pass the base and its splits together, or
check the `.aab` or a universal APK.

## How do I check an App Bundle without building APKs?

Pass the `.aab` directly. readytoship reads its manifests, native libraries, resources and
`BundleConfig.pb`.

## Can I check a simulator build?

Yes. Pass the `.app` folder. readytoship reports it as a simulator build, because only device
builds can be uploaded. Check the `.ipa` you export for upload when you can.

## The store accepted my app, but readytoship reports a blocker

Static checks work from evidence in the build, and the stores don't publish exactly how they
enforce every rule. Apple's documentation and its upload checks don't always agree. When
accepted App Store apps break a documented rule, readytoship reports that rule as a note.

If you think a finding is wrong, please
[open an issue](https://github.com/msr2604/readytoship/issues/new/choose). Include the finding
id (shown with `--verbose`), the store, and the date the build was accepted. To hide the
finding meanwhile, use a [baseline](ci.md#existing-apps-baselines).

## A finding is about an SDK I don't control

The `Fix` line names the owner, for example `Fix [sdk:React Native]:`, and, when readytoship
knows it, the SDK version that fixes the problem. Upgrade the SDK, or ask its maintainers.
Until then, a baseline keeps the finding from failing your builds.

For a native library in an App Bundle, `--gradle-home ~/.gradle` also names the Maven dependency
it comes from and the one that brings it in ([example](ci.md#which-dependency-ships-a-library)).

## How current are the rules?

readytoship doesn't update itself, and never connects to the network. The rules are data in
the package, and each rule section records its source and the date it was last checked against
it; `readytoship rules` lists them. Reports warn when a section hasn't been checked for more than
90 days.

To keep the data current, a weekly job in the repository fetches every page the rules cite and
opens a pull request when one changes, so a maintainer can update the rule and publish a
release. See
[How rule changes are noticed](../CONTRIBUTING.md#how-rule-changes-are-noticed). To get updated
rules, upgrade readytoship:

```bash
pipx upgrade readytoship
```

## A store changed a rule and readytoship doesn't know yet

Please [report it](https://github.com/msr2604/readytoship/issues/new/choose) with a link
to the official page. Every rule names its source: the official page, or the public refusal
where the store has none.

## Does a clean report mean my app will be approved?

No. readytoship checks what a build shows. App review also covers behaviour, content and
metadata. `readytoship checklist` lists the review items a build can't show, such as the
privacy answers, demo accounts and account deletion, each with its official source, so you can
verify them by hand; see the [review checklist](checklist.md).
