"""64-bit native code must support 16 KB memory pages (Google Play, apps targeting API 35+)."""

from __future__ import annotations

from datetime import date

from readytoship.android.formats import elf
from readytoship.android.model import AndroidApp, NativeLib, PageAlignment
from readytoship.core import CheckDoc, CheckInfo, Context, Evidence, Finding, Level, Platform

FIX = (
    "Rebuild with NDK r28+ (or link with -Wl,-z,max-page-size=16384), update prebuilt "
    "libraries from SDKs, and package with AGP 8.5.1+."
)


DOC = CheckDoc(
    reads=("Native libraries", "BundleConfig.pb"),
    what="Reads the ELF program headers of every 64-bit native library (`arm64-v8a`, `x86_64`) "
    "and checks that each LOAD segment is aligned to 16 KB. In an APK, a library stored "
    "uncompressed must also start on a 16 KB boundary inside the zip. In an App Bundle, "
    "`BundleConfig.pb` must ask bundletool for 16 KB alignment.",
    why="On devices with 16 KB memory pages, libraries aligned to 4 KB may fail to load "
    "(Android's compatibility mode covers only some apps). Google Play "
    "requires 16 KB support from apps that target API {android.page_size.applies_from_target} "
    "or higher, and refuses updates without it from {android.page_size.deadline}.",
    fix="Build native code with NDK r28 or newer, or link with `-Wl,-z,max-page-size=16384`. "
    "Update prebuilt libraries that come from SDKs, and package with AGP 8.5.1 or newer. When "
    "readytoship recognises the library, the finding names the SDK version that fixes it.",
    example="""[DUE] 16kb-pages: Native code supports 16 KB memory pages
  - (due) libreactnativejni.so (arm64-v8a) doesn't support 16 KB pages.
      Google Play refuses updates without 16 KB support from 2027-02-01; on 16 KB devices the library may fail to load.
      Fix [sdk:React Native]: Upgrade to React Native 0.77 or newer, which ships 16 KB page support.""",
    limitations=(
        "The RELRO alignment rule on Google's page is not checked yet.",
        "Files named `lib*.so` that aren't ELF libraries, such as scripts and archives, are "
        "ignored because Android never loads them.",
    ),
)


class PageSize:
    info = CheckInfo(
        id="16kb-pages",
        platform=Platform.ANDROID,
        title="Native code supports 16 KB memory pages",
        rules=("android.page_size",),
        doc=DOC,
    )

    def run(self, app: AndroidApp, ctx: Context) -> list[Finding]:
        rule = ctx.rule("android.page_size")
        alignment: int = rule["alignment"]
        deadline: date = rule["deadline"]
        abis: list[str] = rule["abis"]
        applies: int = rule["applies_from_target"]
        if app.manifest.target_or_assumed(applies) < applies:
            # Google Play's rule covers apps targeting API 35+; this app can't be uploaded
            # anyway (target-api says so), but the library still fails on 16 KB devices.
            level = Level.BREAKS
        else:
            level = Level.BLOCKER if ctx.today >= deadline else Level.DUE
        when = (
            f"Google Play refuses updates without 16 KB support from {deadline}; on 16 KB "
            "devices the library may fail to load."
        )

        # The same file can be in a base APK and a split; check each path once.
        libs = list({lib.path: lib for lib in app.native_libs if lib.abi in abis}.values())
        if not libs:
            return [self._none(app, rule.source)]

        findings = []
        for lib in libs:
            evidence = _problems(lib, alignment)
            if evidence:
                findings.append(
                    Finding(
                        self.info.id,
                        level,
                        subject=lib.path,
                        title=f"{lib.name} ({lib.abi}) doesn't support 16 KB pages.",
                        detail=when,
                        evidence=evidence,
                        fix=FIX,
                        source=rule.source,
                        tags=("native-library",),
                    )
                )
        if app.is_bundle and app.bundle_alignment in (PageAlignment.K4, PageAlignment.UNSPECIFIED):
            findings.append(
                Finding(
                    self.info.id,
                    level,
                    subject="BundleConfig.pb",
                    title="The bundle stores native libraries uncompressed with 4 KB alignment"
                    + (
                        " (bundletool's default)."
                        if app.bundle_alignment is PageAlignment.UNSPECIFIED
                        else "."
                    ),
                    detail="APKs built from this bundle get 4 KB aligned libraries unless the "
                    "bundle asks for PAGE_ALIGNMENT_16K.",
                    evidence=(
                        Evidence(
                            "bundle-config",
                            f"alignment={app.bundle_alignment.value}",
                            "BundleConfig.pb",
                        ),
                    ),
                    fix="Build the bundle with AGP 8.5.1 or newer.",
                    source=rule.source,
                )
            )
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

    def _none(self, app: AndroidApp, source: str) -> Finding:
        if app.native_libs:
            return Finding(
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


def _problems(lib: NativeLib, alignment: int) -> tuple[Evidence, ...]:
    if not lib.data.startswith(b"\x7fELF"):
        return ()  # a script or archive named .so so Android unpacks it; never loaded
    try:
        parsed = elf.parse(lib.data)
    except elf.ElfError as e:
        return (Evidence("elf", f"unreadable ELF headers ({e})", lib.path),)
    found = []
    low = [s.align for s in parsed.load_segments if s.align < alignment]
    if low:
        found.append(
            Evidence("elf", f"LOAD segment aligned to {min(low)} bytes, need {alignment}", lib.path)
        )
    if not lib.compressed and lib.data_offset is not None and lib.data_offset % alignment:
        found.append(
            Evidence(
                "zip",
                f"stored uncompressed at offset {lib.data_offset}, not a multiple of {alignment}",
                lib.path,
            )
        )
    return tuple(found)
