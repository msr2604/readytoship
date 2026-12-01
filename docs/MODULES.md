# Using each part on its own

Every part has a small, typed entry point and no hidden dependencies, so you can use one
without the rest.

## Readers (no storeready dependencies)

```python
from storeready.android.formats import axml, arsc, bundle, elf, protobuf
from storeready.ios.formats import macho

tree = axml.parse(zipfile.ZipFile("app.apk").read("AndroidManifest.xml"))   # binary XML
tree = bundle.read_xml(zipfile.ZipFile("app.aab").read("base/manifest/AndroidManifest.xml"))
alignment = bundle.page_alignment(zipfile.ZipFile("app.aab").read("BundleConfig.pb"))
styles = arsc.styles_with_flag(arsc_bytes, axml.ATTR_EDGE_TO_EDGE_OPT_OUT)
segments = elf.parse(so_bytes).load_segments
symbols = macho.imported_symbols(binary_bytes)   # thin or universal
```

## Loading an app

```python
from storeready.android.load import load as load_android   # [.apk, split .apks] or [.aab]
from storeready.ios.load import load as load_ios           # [.ipa] or [.app]

app = load_android([Path("base.apk"), Path("split_config.arm64_v8a.apk")])
app.manifest.target_sdk, app.manifest.form_factor, app.native_libs
```

## Running one check

```python
from datetime import date
from storeready.core import Context, RuleBook
from storeready.android.checks import PageSize

ctx = Context(today=date.today(), rules=RuleBook.load())
for finding in PageSize().run(app, ctx):
    print(finding.level.label, finding.title)
```

## Running checks with the engine

```python
from storeready import advice
from storeready.android import SUPPORT
from storeready.core import run
from storeready.report import text

report = run(app, SUPPORT.checks, ctx, enrichers=[advice.advisor(["Flutter"])])
print(text.render(report))
```

## Learning without the CLI

```python
from storeready.learn.calibration import Calibration, load_prior
from storeready.learn.ledger import Ledger

ledger = Ledger()
calibrate = Calibration(load_prior(), ledger.counts()).adjust   # an enricher
```

## Each check

| Platform | Check | Rule (rules.toml) | Reads |
|---|---|---|---|
| Android | `target-api` | `android.target_api` (per form factor) | `targetSdkVersion`, `<uses-feature>` |
| Android | `16kb-pages` | `android.page_size` | ELF LOAD alignment of each 64-bit `.so`, zip offset when stored, `BundleConfig.pb` alignment |
| Android | `large-screens` | `android.large_screen` | each activity's orientation, resizability and aspect-ratio limits, the opt-out property, `appCategory` |
| Android | `edge-to-edge` | `android.edge_to_edge` | themes (with parents) in `resources.arsc` / `resources.pb` that set `windowOptOutEdgeToEdgeEnforcement` |
| iOS | `xcode-sdk` | `ios.sdk` | `DTXcode`, `DTSDKName`, `MinimumOSVersion` |
| iOS | `upload-settings` | `ios.upload` | launch screen, `ITSAppUsesNonExemptEncryption`, App Transport Security |
| iOS | `usage-descriptions` | `ios.usage` | protected-resource classes and selectors each binary uses, against `NS…UsageDescription` keys |
| iOS | `privacy-manifest` | `ios.privacy` | required-reason API symbols and selectors per bundle, against every privacy manifest |
| iOS | `privacy-reasons` | `ios.privacy` | each privacy manifest's structure and reason codes |
| iOS | `sdk-manifests` | `ios.privacy` | embedded frameworks and SDK resource bundles on Apple's list |
| iOS | `liquid-glass` | `ios.liquid_glass` | `UIDesignRequiresCompatibility`, built SDK |
| iOS | `ipad-multitasking` | `ios.full_screen` | `UIRequiresFullScreen`, `UIDeviceFamily`, built SDK |
