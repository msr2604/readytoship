# FAQ

## Does storeready upload my app or collect data?

No. storeready never connects to the network, never runs the app, and keeps no history. It
reads the files you pass and writes only the report and, with `--write-baseline`, the baseline.

## Which frameworks does it support?

Any. storeready reads the built app, so native Kotlin, Java and Swift apps, Flutter, React
Native, Kotlin Multiplatform, Unity, .NET MAUI and others are checked the same way. When it
recognises the framework, the report says so and fixes can name the framework version that
solves a problem.

## The report says "No native libraries found", but my app has native code

Apps installed from Google Play are split: the native libraries are in a split APK such as
`split_config.arm64_v8a.apk`, not in `base.apk`. Pass the base and its splits together, or
check the `.aab` or a universal APK.

## How do I check an App Bundle without building APKs?

Pass the `.aab` directly. storeready reads its manifest, native libraries, resources and
`BundleConfig.pb`.

## Can I check a simulator build?

Yes: pass the `.app` folder. storeready marks it as a simulator build, because only device
builds can be uploaded. Check the `.ipa` you export for upload when you can.

## The store accepted my app, but storeready reports a blocker

Static checks work from evidence in the build, and the stores don't publish exactly how they
enforce every rule. For iOS privacy findings in particular, Apple's documentation and Apple's
behaviour sometimes differ; storeready reports documented rules that accepted apps evidently
break as notes, not blockers. If you think a finding is wrong, please
[open an issue](https://github.com/msr2604/mobile-storeready/issues/new/choose) with the
finding and how you know. To hide it meanwhile, use a [baseline](ci.md#adopting-storeready-on-an-existing-app).

## A finding is about an SDK I don't control

The `Fix` line names the owner, for example `Fix [sdk:React Native]:`, and, when storeready
knows it, the SDK version that fixes the problem. Upgrade the SDK, or ask its maintainers.
Until then, a baseline keeps the finding from failing your builds.

## How current are the rules?

Each rule section records the date it was last checked against its source; `storeready rules`
lists them. Reports warn when a section is more than 90 days old. Upgrade storeready to get
updated rules.

## A store changed a rule and storeready doesn't know yet

Please [report it](https://github.com/msr2604/mobile-storeready/issues/new/choose) with a link
to the official page. Rules are only added with a primary source.

## Does a clean report mean my app will be approved?

No. storeready checks what a build shows. App review also covers behaviour, content and
metadata.
