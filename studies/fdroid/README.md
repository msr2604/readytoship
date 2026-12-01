# Study: F-Droid apps against the 2026 store rules

How many actively maintained Android apps would hit readytoship's three Android checks:
target API, 16 KB pages and large-screen limits?

## Method

- **Population:** every app in the main F-Droid repository whose newest version was published
  between 2025-11-30 and 2026-11-30 (index of 2026-11-30). It is a census of that set, not a
  sample.
- **Which APK:** the newest version; when F-Droid builds one APK per ABI, the `arm64-v8a` one,
  else the universal one.
- **What is read:** the zip directory, `AndroidManifest.xml`, and the first 16 KB of every
  `arm64-v8a` / `x86_64` `.so` (enough for the ELF program headers), with HTTP range requests.
  The checks are readytoship's own, judged as of 2026-11-30.
- **Parser check:** each app's parsed `targetSdkVersion` is compared with F-Droid's own record.

```
curl -o DATA/index-v2.json https://f-droid.org/repo/index-v2.json
python -I studies/fdroid/scan.py DATA --workers 6
python -I studies/fdroid/summarize.py DATA
```

## Limits

- F-Droid apps are open source, mostly small, and many are not on Google Play, where the
  target-API and 16 KB rules apply. They are not a stand-in for the top Play apps; read the
  numbers as "apps like these", not "the Android market".
- F-Droid builds apps from source with its own toolchain, which can differ from the
  developer's Play build (for example in how native libraries are packaged).
- The large-screen count is about declared limits in the manifest; limits set in code
  (`setRequestedOrientation`) are not seen.
