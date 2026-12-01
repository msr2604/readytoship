# Python API

storeready's parts can be used from Python on their own. This API is not yet covered by the
[stability promise](versioning.md): it may change in minor releases until 1.0.0.

## Readers

The readers depend only on the standard library. Each raises its own error on malformed
input.

```python
import zipfile

from storeready.android.formats import arsc, axml, bundle, elf
from storeready.ios.formats import macho

apk = zipfile.ZipFile("app.apk")
manifest = axml.parse(apk.read("AndroidManifest.xml"))            # binary XML
segments = elf.parse(apk.read("lib/arm64-v8a/libapp.so")).load_segments

aab = zipfile.ZipFile("app.aab")
manifest = bundle.read_xml(aab.read("base/manifest/AndroidManifest.xml"))  # protobuf XML
alignment = bundle.page_alignment(aab.read("BundleConfig.pb"))

symbols = macho.imported_symbols(open("MyApp", "rb").read())     # thin or universal Mach-O
```

## Loading an app

```python
from pathlib import Path

from storeready.android.load import load as load_android
from storeready.ios.load import load as load_ios

app = load_android([Path("base.apk"), Path("split_config.arm64_v8a.apk")])
print(app.manifest.target_sdk, app.manifest.form_factor, len(app.native_libs))

ios_app = load_ios([Path("MyApp.ipa")])
print(ios_app.identity.app_id, ios_app.sdk)
```

## Running one check

```python
from datetime import date

from storeready.android.checks import PageSize
from storeready.core import Context, RuleBook

ctx = Context(today=date.today(), rules=RuleBook.load())
for finding in PageSize().run(app, ctx):
    print(finding.level.label, finding.title)
```

## Running every check with the engine

```python
from storeready import advice
from storeready.android import SUPPORT
from storeready.core import run
from storeready.report import data, text

frameworks = advice.frameworks(SUPPORT.platform, app.facts())
report = run(app, SUPPORT.checks, ctx, enrichers=[advice.advisor(frameworks)])
print(text.render(report, frameworks))
report_dict = data.to_dict(report, frameworks)   # the JSON report as a dict
```
