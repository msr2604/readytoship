"""64-bit native code must support 16 KB memory pages (Google Play, apps targeting API 35+),
and every 32-bit ABI an app ships needs its 64-bit one."""

from __future__ import annotations

from datetime import date

from readytoship.android.formats import elf
from readytoship.android.model import AndroidApp, FormFactor, NativeLib, PageAlignment
from readytoship.core import (
    UNCHECKED,
    CheckDoc,
    CheckInfo,
    Context,
    Evidence,
    Finding,
    Level,
    Platform,
)

REBUILD = (
    "Rebuild with NDK r28+ (or link with -Wl,-z,max-page-size=16384), or update the SDK that "
    "ships the library."
)
REPACKAGE = "Package with AGP 8.5.1+, or run zipalign -P 16 before signing."
# What can be wrong with a library, worst first: the sentence that explains it, and its fix.
UNREADABLE = ("Its ELF headers can't be read.", REBUILD)
LOAD = ("Its LOAD segments are aligned to less than 16 KB.", REBUILD)
RELRO = (
    "Its RELRO region ends inside a 16 KB page, so the linker makes the data after it read-only "
    "too, and the first write to that data crashes the app.",
    REBUILD,
)
OFFSET = ("It is stored in the APK at an offset that isn't a multiple of 16 KB.", REPACKAGE)


DOC = CheckDoc(
    reads=("Native libraries", "BundleConfig.pb"),
    what="Reads the ELF program headers of every 64-bit native library (`arm64-v8a`, `x86_64`) "
    "and checks that each LOAD segment is aligned to 16 KB, and that a GNU_RELRO segment either "
    "ends on a 16 KB boundary or ends where its LOAD segment ends. In an APK, a library stored "
    "uncompressed must also start on a 16 KB boundary inside the zip. In an App Bundle, the "
    "libraries must stay compressed or be aligned to 16 KB, as bundletool decides it from "
    "`BundleConfig.pb` and the defaults of the bundletool version that built the bundle "
    "(16 KB from 1.17.0). Also checks that each 32-bit ABI with native code (`armeabi-v7a`, "
    "`armeabi`, `x86`) comes with its 64-bit one.",
    why="On devices with 16 KB memory pages, libraries aligned to 4 KB may fail to load "
    "(Android's compatibility mode covers only some apps), and a library whose RELRO region "
    "ends mid-page, with writable data after it, crashes with SIGSEGV when it writes that data. "
    "Google Play "
    "requires 16 KB support from apps that target API {android.page_size.applies_from_target} "
    "or higher, and refuses updates without it from {android.page_size.deadline}. New apps have "
    "needed it since {android.page_size.new_apps_since}, and TV and Wear OS apps since "
    "{android.page_size.form_factor_deadlines.tv} and "
    "{android.page_size.form_factor_deadlines.wear}.\n\n"
    "Google Play also requires the 64-bit libraries of every 32-bit ABI an app ships.",
    fix="Build native code with NDK r28 or newer, or link with `-Wl,-z,max-page-size=16384`. "
    "Update prebuilt libraries that come from SDKs, and package with AGP 8.5.1 or newer. When "
    "readytoship recognises the library, the finding names the SDK version that fixes it.",
    example="""DUE: the store can refuse it later

  libreactnativejni.so (arm64-v8a) doesn't support 16 KB pages.  [16kb-pages]
    Its LOAD segments are aligned to less than 16 KB. For apps that target API 35 or higher, Google Play refuses updates without 16 KB support from 2027-02-01, and has required it of new apps since 2025-11-01. On 16 KB devices the library may fail to load.
    Fix [sdk:React Native]: Upgrade to React Native 0.77 or newer, which ships 16 KB page support.""",
    limitations=(
        "When only some of an app's split APKs are given and none holds native code for a "
        "64-bit ABI, the libraries can't be checked; the check says which split to pass.",
        "Files named `lib*.so` that aren't ELF libraries, such as scripts and archives, are "
        "ignored because Android never loads them.",
        "A 32-bit ABI without its 64-bit one is a blocker only for a phone, TV or Wear OS app's "
        "App Bundle, "
        "or its single APK that needs no splits. Otherwise it is a note: the 64-bit "
        "libraries may be in a split that wasn't given, Google gives no date for "
        "Automotive and XR apps, and an APK whose `<uses-sdk>` sets `maxSdkVersion` to "
        "{android.native_64bit.exempt_max_sdk} or lower is exempt. Google Play judges a "
        "release of several APKs as a whole, which a single APK can't show.",
    ),
)


class PageSize:
    info = CheckInfo(
        id="16kb-pages",
        platform=Platform.ANDROID,
        title="Native code supports 16 KB memory pages",
        rules=("android.page_size", "android.native_64bit"),
        doc=DOC,
    )

    def run(self, app: AndroidApp, ctx: Context) -> list[Finding]:
        rule = ctx.rule("android.page_size")
        alignment: int = rule["alignment"]
        form = app.manifest.form_factor.value
        deadline: date = rule["form_factor_deadlines"].get(form, rule["deadline"])
        own_date = form in rule["form_factor_deadlines"]
        source = rule["form_factors_source"] if own_date else rule.source
        new_since: date = rule["new_apps_since"]
        abis: list[str] = rule["abis"]
        applies: int = rule["applies_from_target"]
        if app.manifest.target_or_assumed(applies) < applies:
            # Google Play's rule covers apps that target API 35+, but the library still fails on
            # 16 KB devices.
            level = Level.BREAKS
        else:
            starts = new_since if ctx.new_app and not own_date else deadline
            level = Level.BLOCKER if ctx.today >= starts else Level.DUE
        if own_date:
            what = {"tv": "TV", "wear": "Wear OS"}[form]
            rules = f"requires 16 KB support of {what} apps and updates from {deadline}"
        else:
            rules = (
                f"refuses updates without 16 KB support from {deadline}, and has required it of "
                f"new apps since {new_since}"
            )
            if ctx.new_app:
                source = rule["new_apps_source"]
        when = (
            f"For apps that target API {applies} or higher, Google Play {rules}. On 16 KB "
            "devices the library may fail to load."
        )

        unpaired = self._unpaired(app, ctx)
        # The same file can be in a base APK and a split; check each path once.
        libs = list({lib.path: lib for lib in app.native_libs if lib.abi in abis}.values())
        if not libs:
            return [self._none(app, rule.source, abis, unpaired)]

        findings = []
        for lib in libs:
            problems = _problems(lib, alignment)
            if problems:
                causes = list(dict.fromkeys(cause for cause, _ in problems))
                if OFFSET in causes and len(causes) > 1:
                    # A known fix replaces `fix`, so this one goes with its cause instead.
                    causes[causes.index(OFFSET)] = (" ".join(OFFSET), causes[0][1])
                findings.append(
                    Finding(
                        self.info.id,
                        level,
                        subject=lib.path,
                        title=f"{lib.name} ({lib.abi}) doesn't support 16 KB pages.",
                        # The title stays as it was before 0.7.0: baselines match it.
                        detail=" ".join([*(text for text, _ in causes), when]),
                        evidence=tuple(evidence for _, evidence in problems),
                        fix=" ".join(dict.fromkeys(fix for _, fix in causes)),
                        source=source,
                        tags=("native-library",),
                    )
                )
        if app.is_bundle and app.bundle_alignment in (PageAlignment.K4, PageAlignment.UNSPECIFIED):
            version = app.bundletool_version or "unknown"
            findings.append(
                Finding(
                    self.info.id,
                    level,
                    subject="BundleConfig.pb",
                    title="The bundle stores native libraries uncompressed with 4 KB alignment"
                    + (
                        f" (the default of bundletool {version}, which built it)."
                        if app.bundle_alignment is PageAlignment.UNSPECIFIED
                        else "."
                    ),
                    detail="APKs built from this bundle get 4 KB aligned libraries unless the "
                    "bundle asks for PAGE_ALIGNMENT_16K (bundletool 1.17.0 and newer do by "
                    "default).",
                    evidence=(
                        Evidence(
                            "bundle-config",
                            f"alignment={app.bundle_alignment.value}, bundletool={version}",
                            "BundleConfig.pb",
                        ),
                    ),
                    fix="Build the bundle with AGP 8.5.1 or newer.",
                    source=source,
                )
            )
        if unpaired:
            findings.append(unpaired)
        if findings:
            return findings
        count = len(libs)
        return [
            Finding(
                self.info.id,
                Level.OK,
                subject="all",
                title="The 64-bit native library supports 16 KB pages."
                if count == 1
                else f"All {count} 64-bit native libraries support 16 KB pages.",
                source=rule.source,
            )
        ]

    def _unpaired(self, app: AndroidApp, ctx: Context) -> Finding | None:
        """A 32-bit ABI shipped without its 64-bit one. A blocker only where the files given
        are a whole release and the rule surely applies: the bundle of a phone, TV or Wear OS
        app, or its one APK that needs no splits; elsewhere the 64-bit libraries may be in a split."""
        rule = ctx.rule("android.native_64bit")
        present = {lib.abi for lib in app.native_libs}
        missing = [(a, b) for a, b in rule["pairs"].items() if a in present and b not in present]
        if not missing:
            return None
        m = app.manifest
        whole = app.is_bundle or (
            len(app.files) == 1 and not m.is_split_required and not m.required_split_types
        )
        exempt = m.max_sdk is not None and m.max_sdk <= rule["exempt_max_sdk"]
        since: date | None = rule["since"].get(m.form_factor.value)
        if whole and since is not None and not exempt:
            level = Level.BLOCKER if ctx.today >= since else Level.DUE
            detail = (
                f"From {since}, Google Play refuses"
                if level is Level.DUE
                else "Google Play refuses"
            ) + " a release that has 32-bit native code without its "
            detail += (
                "64-bit version."
                if app.is_bundle
                else "64-bit version. It judges a release of several APKs as a whole, so this "
                "holds unless another APK of the release has the 64-bit libraries."
            )
        else:
            level = Level.NOTE
            detail = (
                "Google Play requires the 64-bit libraries of every 32-bit ABI an app ships. "
                "Here they may be in a split APK that wasn't given, or the rule may not "
                "apply: Google gives no date for Automotive and XR apps, and APKs not delivered "
                "to Android 9 or later are exempt."
            )
        return Finding(
            self.info.id,
            level,
            subject="64-bit",
            title="Has 32-bit native code without its 64-bit version: "
            + ", ".join(f"{a} (needs {b})" for a, b in missing)
            + ".",
            detail=detail,
            evidence=tuple(Evidence("zip", f"lib/{a}/ without lib/{b}/", a) for a, b in missing),
            fix="Build the native code for the 64-bit ABI too (abiFilters), and update "
            "prebuilt libraries that ship only 32-bit code.",
            source=rule.source
            if m.form_factor is FormFactor.PHONE
            else rule["form_factors_source"],
            tags=() if whole else (UNCHECKED,),
        )

    def _none(
        self, app: AndroidApp, source: str, abis: list[str], unpaired: Finding | None
    ) -> Finding:
        missing = _missing_abi_split(app, abis)
        if missing:
            return Finding(
                self.info.id,
                Level.NOTE,
                subject="all",
                title="No native libraries in the files given, but the app is split and any "
                "native code would be in an ABI split that wasn't given.",
                detail=f"Pass {missing} too (and the other ABI splits), or check a universal "
                "APK. Frameworks recognised by their native libraries (Flutter, React Native) "
                "aren't detected without it either.",
                evidence=_split_evidence(app),
                source=source,
                tags=(UNCHECKED,),
            )
        if app.native_libs:
            return unpaired or Finding(
                self.info.id,
                Level.NOTE,
                subject="all",
                title="Native libraries are 32-bit only.",
                detail="The 16 KB rule covers 64-bit ABIs; Google Play also "
                "requires 64-bit libraries.",
                source=source,
            )
        hint = (
            ""
            if app.is_bundle or len(app.files) > 1
            else (
                " Apps installed from Google Play keep native code in split APKs "
                "(split_config.arm64_v8a.apk); pass those too, or check a universal APK."
            )
        )
        return Finding(
            self.info.id,
            Level.OK,
            subject="all",
            title="No native libraries found, so 16 KB pages don't apply.",
            detail=hint.strip(),
            source=source,
        )


Cause = tuple[str, str]


def _problems(lib: NativeLib, alignment: int) -> list[tuple[Cause, Evidence]]:
    if not lib.data.startswith(b"\x7fELF"):
        return []  # a script or archive named .so so Android unpacks it; never loaded
    try:
        parsed = elf.parse(lib.data)
    except elf.ElfError as e:
        return [(UNREADABLE, Evidence("elf", f"unreadable ELF headers ({e})", lib.path))]
    found: list[tuple[Cause, Evidence]] = []
    low = [s.align for s in parsed.load_segments if s.align < alignment]
    if low:
        text = f"LOAD segment aligned to {min(low)} bytes, need {alignment}"
        found.append((LOAD, Evidence("elf", text, lib.path)))
    for text in _relro_problems(parsed, alignment):
        found.append((RELRO, Evidence("elf", text, lib.path)))
    if not lib.compressed and lib.data_offset is not None and lib.data_offset % alignment:
        text = f"stored uncompressed at offset {lib.data_offset}, not a multiple of {alignment}"
        found.append((OFFSET, Evidence("zip", text, lib.path)))
    return found


_ABI_NAMES = {"armeabi-v7a", "armeabi", "x86", "x86_64", "arm64-v8a", "riscv64"}


def _missing_abi_split(app: AndroidApp, abis: list[str]) -> str | None:
    """The file name of a 64-bit ABI split when the APKs given look like part of a split app
    without one: the base says it needs an ABI split, or needs splits without naming their
    types and was given alone, or a 32-bit ABI split was given."""
    if app.is_bundle:
        return None
    m = app.manifest
    abi_names = {"config." + abi.replace("-", "_") for abi in abis}
    if any(name in abi_names for name in app.split_names):
        return None
    if m.required_split_types:
        needed = any(t.endswith("__abi") for t in m.required_split_types)
    else:
        # Language and density splits say nothing about native code; a 32-bit ABI split does,
        # and so does a base that needs splits (older bundletool doesn't name their types).
        needed = (m.is_split_required and not app.split_names) or any(
            n.startswith("config.") and n[len("config.") :].replace("_", "-") in _ABI_NAMES
            for n in app.split_names
        )
    return f"split_config.{abis[0].replace('-', '_')}.apk" if needed else None


def _split_evidence(app: AndroidApp) -> tuple[Evidence, ...]:
    m = app.manifest
    found = []
    if m.required_split_types:
        found.append(
            Evidence("manifest", f"requiredSplitTypes={','.join(m.required_split_types)}", "base")
        )
    if m.is_split_required:
        found.append(Evidence("manifest", "isSplitRequired=true", "base"))
    found += [Evidence("split", name, name) for name in app.split_names]
    return tuple(found)


def _relro_problems(parsed: elf.Elf, alignment: int) -> list[str]:
    """On a 16 KB device the linker makes GNU_RELRO read-only up to the next 16 KB boundary, so
    anything else mapped between the RELRO end and that boundary becomes read-only too: the
    rest of its own LOAD segment (.data, .bss) or another segment starting there. A RELRO end
    that isn't aligned is fine when nothing follows it on that page; linkers often pad RELRO
    past the end of its LOAD segment, which is harmless (Google's page-sizes guide, "Check the
    RELRO security flag", examples 1 and 4)."""
    problems = []
    for relro in parsed.relro_segments:
        end = relro.vaddr + relro.memsz
        if end % alignment == 0:
            continue
        page_end = end + alignment - end % alignment
        after = [
            s
            for s in parsed.load_segments
            if s.memsz and s.vaddr < page_end and s.vaddr + s.memsz > end
        ]
        if not after:
            continue
        last = max(s.vaddr + s.memsz for s in after)
        problems.append(
            f"GNU_RELRO ends at 0x{end:x}, not a multiple of 0x{alignment:x}, and other data is "
            f"mapped after it on the same page (up to 0x{min(last, page_end):x}); it becomes "
            "read-only on 16 KB devices"
        )
    return problems
