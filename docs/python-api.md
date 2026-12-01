# Python API

The readers, loaders and checks are importable. This API is not covered by the
[stability promise](versioning.md) and may change in any minor release before 1.0.0.

## Readers

The readers need nothing outside the standard library. Each raises its own error on malformed input.

```python
import zipfile
from pathlib import Path

from readytoship.android.formats import axml, bundle, elf
from readytoship.ios.formats import macho

apk = zipfile.ZipFile("app.apk")
apk_manifest = axml.parse(apk.read("AndroidManifest.xml"))  # binary XML
segments = elf.parse(apk.read("lib/arm64-v8a/libapp.so")).load_segments

aab = zipfile.ZipFile("app.aab")
aab_manifest = bundle.read_xml(aab.read("base/manifest/AndroidManifest.xml"))  # protobuf XML
alignment = bundle.page_alignment(aab.read("BundleConfig.pb"))

symbols = macho.imported_symbols(Path("MyApp").read_bytes())  # thin or universal Mach-O
```

## Loading an app

```python
from pathlib import Path

from readytoship.android.load import load as load_android
from readytoship.ios.load import load as load_ios

app = load_android([Path("base.apk"), Path("split_config.arm64_v8a.apk")])
print(app.manifest.target_sdk, app.manifest.form_factor, len(app.native_libs))

ios_app = load_ios([Path("MyApp.ipa")])
print(ios_app.identity.app_id, ios_app.sdk)
```

## Running one check

```python
from datetime import date

from readytoship.android.checks import PageSize
from readytoship.core import Context, RuleBook

# app from the section above
ctx = Context(today=date.today(), rules=RuleBook.load())
for finding in PageSize().run(app, ctx):
    print(finding.level.label, finding.title)
```

## Running every check with the engine

```python
from readytoship import advice
from readytoship.android import SUPPORT
from readytoship.core import run
from readytoship.report import data, text

# app and ctx from the sections above
frameworks = advice.frameworks(SUPPORT.platform, app.facts())
report = run(app, SUPPORT.checks, ctx, enrichers=[advice.advisor(frameworks)])
print(text.render(report, frameworks))
report_dict = data.to_dict(report, frameworks)  # the JSON report as a dict
```
