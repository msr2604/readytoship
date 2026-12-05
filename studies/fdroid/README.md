# Study: F-Droid apps against the 2026 store rules

How many actively maintained Android apps have one of three problems: a target API below
Google Play's level, native code that isn't ready for 16 KB pages, or large-screen limits?

There are two runs over the same 3,264 apps, and their numbers differ a little:

| Run | What it counts | Results | Data in the [study dataset](https://doi.org/10.5281/zenodo.24734295) |
|---|---|---|---|
| Original, 2026-11-30 | Facts the first scanner recorded for each APK, counted with the definitions in `summarize.py`. These are not the verdicts of readytoship's current checks. | [RESULTS-2026-11-30.md](RESULTS-2026-11-30.md) | `data/fdroid/scan.jsonl` |
| Re-run, 2026-12-01 | Verdicts of the six Android checks in readytoship 0.5.1: `target-api`, `16kb-pages`, `large-screens`, `edge-to-edge`, `foreground-services`, `play-permissions`. | `data/fdroid/v0.5.1/RESULTS.md` in the dataset; it is not in this repository | `data/fdroid/v0.5.1/scan.jsonl` |

For example, 791 apps target below API 36 (original run), and 785 get a `target-api` blocker
from readytoship 0.5.1, because six are TV apps with a lower required level. 169 apps fail
16 KB by the original run's definition and 202 by the 0.5.1 check, which adds Google's
GNU_RELRO rule. `release-build`, added in 0.6.0, is in neither run.

## Method

- **Population:** every app in the main F-Droid repository whose newest version was published
  between 2025-11-30 and 2026-11-30 (index of 2026-11-30). It is a census of that set, not a
  sample.
- **Which APK:** the newest version; when F-Droid builds one APK per ABI, the `arm64-v8a` one,
  else the universal one.
- **What is read:** the zip directory, `AndroidManifest.xml`, and the first 16 KB of every
  `arm64-v8a` / `x86_64` `.so` (enough for the ELF program headers), with HTTP range requests.
  The file readers are the tool's own as they were on 2026-11-30, and the three problems are
  counted by `summarize.py`, judged as of 2026-11-30.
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

## Re-run with readytoship 0.5.1 (the six checks it had)

The census was re-run on 2026-12-01 with readytoship 0.5.1 against the same pinned index
(`index-v2.json`, SHA-256 `056eb65c…`), the same app selection (`pick_apps`) and the same
as-of date (2026-11-30), so its numbers can be set next to the original run's. Output:
`DATA/v0.5.1/scan.jsonl` and `DATA/v0.5.1/RESULTS.md`; the original `DATA/scan.jsonl` is kept.
`DATA` is a local folder that is not in this repository. The same files are in the study
dataset under `data/fdroid/`.

```
python -I studies/fdroid/scan.py DATA --out DATA/v0.5.1 --workers 5
python -I studies/fdroid/scan.py DATA --out DATA/v0.5.1 --retry-errors   # transient errors only
python -I studies/fdroid/summarize_six_checks.py DATA/v0.5.1 --old DATA/scan.jsonl \
    --index DATA/v0.5.1/index-v2.json
```

What changed in the scanner:

- **The tool's own loader builds the app.** Each APK is opened as a seekable remote file
  (HTTP range requests, cached per APK) and passed to `readytoship.android.load.load_apks`,
  the function `readytoship check app.apk` uses, so the manifest, native-library headers and
  `resources.arsc` (edge-to-edge opt-outs) are read exactly as the CLI reads them. The only
  change is a smaller first read of each library (16 KB instead of the loader's 64 KB); the
  loader then reads on to the end of the ELF program headers if needed, so the bytes it keeps
  are identical. Range reads were checked against whole-file downloads for six apps: the
  recorded facts and findings were identical.
- **Every Android check runs** (`readytoship.android.SUPPORT.checks`; six in 0.5.1:
  `target-api`, `16kb-pages`, `large-screens`, `edge-to-edge`, `foreground-services` and
  `play-permissions`), with the CLI's advice enricher (finding owner). Every finding is
  recorded with check, level, subject, title, owner and evidence, plus check errors and stale
  rules.
- **More facts per app:** target/min SDK, preview codename and resource-reference targets,
  form factor and every `<uses-feature>` (name, required), `is_game`, frameworks, activity
  limits, foreground services, requested permissions, `resources.arsc` presence and
  readability, every native library (ABI, compressed, zip offset, ELF or not, LOAD
  alignment, GNU_RELRO ends), bytes read, requests and time.
- **Every library ABI is read** (the loader reads 32-bit libraries too, which the 32-bit-only
  note needs); the old scanner read only 64-bit ones.
- The file size from the index is checked against the server's `Content-Range`; an APK the
  mirror no longer serves is recorded with `http_status: 404` and not retried.

Run of 2026-12-01: all 3,264 APKs were still served by f-droid.org; none returned 404 and no
app failed to scan. One `resources.arsc` above the loader's 64 MB limit could not be read
(edge-to-edge reports that, as the CLI does). Results: `data/fdroid/v0.5.1/RESULTS.md` in the
study dataset ([DOI 10.5281/zenodo.24734295](https://doi.org/10.5281/zenodo.24734295)).
