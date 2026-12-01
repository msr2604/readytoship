# FAQ

## Does readytoship upload my app or collect data?

No. It works offline and never runs the app; see [Files and network](usage.md#files-and-network).

## Which frameworks does it support?

The checks work on any app, because readytoship reads the built app rather than the source.
Native, Flutter, React Native, Kotlin Multiplatform and other apps are checked the same way.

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
to the official page. Rules are only added with a primary source.

## Does a clean report mean my app will be approved?

No. readytoship checks what a build shows. App review also covers behaviour, content and
metadata. `readytoship checklist` lists the review items a build can't show, such as the
privacy answers, demo accounts and account deletion, each with its official source, so you can
verify them by hand; see the [review checklist](checklist.md).
