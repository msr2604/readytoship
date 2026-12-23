"""Google Play needs large apps' DEX code to be shrunk, optimized and obfuscated."""

from __future__ import annotations

from readytoship.android.model import AndroidApp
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

# Below this share of obfuscated class names, R8 ran with obfuscation turned off
# (-dontobfuscate). R8-built apps measured for this check had 14% to 73%; apps that turned it
# off, about 1% (the few classes whose own names are that short).
OBFUSCATED_MIN = 0.05

DOC = CheckDoc(
    reads=("DEX files",),
    what="Adds up the size of the app's DEX code (`classes*.dex`, every module) and reads the "
    "marker R8 or D8 writes into each DEX file, to see whether R8 built the app, and how many "
    "class names R8 replaced with short ones.",
    why="From {android.dex_optimization.since}, Google Play requires apps with more than 10 MB "
    "of DEX code (games: 50 MB) to reach at least {android.dex_optimization.min_percent}% each "
    "for obfuscation, optimization and shrinking, as Play Console measures them. Apps that "
    "don't meet it may see their visibility and publishing capabilities affected. R8 does all three.",
    fix="Turn on R8 for the release build (`isMinifyEnabled = true`, with "
    "`proguard-android-optimize.txt`) and don't turn off obfuscation (`-dontobfuscate`). "
    "Check the numbers for each upload in Play Console's App bundle explorer.",
    example="""DUE: the store will refuse it later

  More than 10 MB of DEX code, built without R8; Google Play needs it shrunk, optimized and
  obfuscated from 2027-02-15.  [dex-optimization]""",
    limitations=(
        "It stays `due` after the date: Google says that missing the requirement may affect the "
        "app's visibility and publishing capabilities, not that it refuses uploads.",
        "Google measures the three percentages in Play Console for each uploaded bundle; "
        "readytoship can't compute them. It reports apps that R8 didn't build, or built with "
        "obfuscation turned off, which can't reach them.",
        "R8 is recommended, not required. ProGuard or DexGuard output that D8 then converts "
        "carries only a D8 marker, so such an app is reported as built without R8.",
        "An app R8 built with obfuscation on is reported as OK, although Google's numbers may "
        "still fall short, for example when keep rules keep most of the code.",
        "The size counts uncompressed DEX files of all modules given; a split APK set needs "
        "every split for the full size.",
    ),
    since="0.9.5",
)


class DexOptimization:
    info = CheckInfo(
        id="dex-optimization",
        platform=Platform.ANDROID,
        title="Large DEX code is shrunk, optimized and obfuscated",
        rules=("android.dex_optimization",),
        doc=DOC,
    )

    def run(self, app: AndroidApp, ctx: Context) -> list[Finding]:
        rule = ctx.rule("android.dex_optimization")
        dex = app.dex
        limit: int = rule["game_bytes"] if app.manifest.is_game else rule["app_bytes"]
        kind = "games" if app.manifest.is_game else "apps"
        size = f"{dex.size / 1_000_000:.1f} MB of DEX code"
        # Titles of findings don't give the size: a baseline accepts a finding by its title, and
        # the size changes with every build.
        large = f"More than {limit // 1_000_000} MB of DEX code"

        def finding(
            level: Level, title: str, detail: str = "", fix: str = "", tags: tuple[str, ...] = ()
        ) -> list[Finding]:
            evidence = Evidence(
                "dex",
                f"{dex.files} files, {dex.size} bytes"
                + (
                    f", {dex.short_names} of {dex.classes} class names short" if dex.classes else ""
                ),
                "classes*.dex",
            )
            return [
                Finding(
                    self.info.id,
                    level,
                    "dex",
                    title,
                    detail,
                    (evidence,) if dex.files else (),
                    fix,
                    source=rule.source,
                    tags=tags,
                )
            ]

        if not dex.files:
            return finding(Level.OK, "No DEX code in the files given.")
        if dex.size <= limit:
            return finding(
                Level.OK,
                f"{size}; Google Play's optimization thresholds apply to {kind} over "
                f"{limit // 1_000_000} MB.",
            )
        if dex.unread == dex.files:
            return finding(
                Level.NOTE,
                f"{large}, but readytoship couldn't read the DEX files to see how they were built.",
                f"The app has {size}. Google Play needs {kind} over {limit // 1_000_000} MB shrunk, optimized and "
                f"obfuscated from {rule['since']}.",
                "Check the numbers for this build in Play Console's App bundle explorer.",
                tags=(UNCHECKED,),
            )
        started = ctx.today >= rule["since"]
        when = f"since {rule['since']}" if started else f"from {rule['since']}"
        # DUE after the date too: Google names a consequence, but not that uploads are refused.
        level = Level.DUE
        consequence = (
            "Google says missing it may affect the app's visibility and publishing "
            "capabilities on Google Play; it doesn't say that it refuses uploads for it."
        )
        if not dex.built_by_r8:
            return finding(
                level,
                f"{large}, built without R8; Google Play needs it shrunk, optimized and "
                f"obfuscated {when}.",
                f"The app has {size}. Google Play requires at least {rule['min_percent']}% each for obfuscation, "
                f"optimization and shrinking in {kind} with more than {limit // 1_000_000} MB "
                f"of DEX code. {consequence}",
                "Turn on R8 for the release build (isMinifyEnabled = true, with "
                "proguard-android-optimize.txt), then check the numbers in Play Console's App "
                "bundle explorer.",
            )
        share = dex.short_names / dex.classes if dex.classes else 1.0
        if share < OBFUSCATED_MIN:
            return finding(
                level,
                f"{large}, built by R8 with obfuscation turned off; Google Play needs it "
                f"obfuscated {when}.",
                f"The app has {size}, and only {share:.0%} of class names are obfuscated. Google Play requires at least "
                f"{rule['min_percent']}% obfuscation in {kind} with more than "
                f"{limit // 1_000_000} MB of DEX code. {consequence}",
                "Remove -dontobfuscate from the R8 rules (in the app or a library it uses), then "
                "check the numbers in Play Console's App bundle explorer.",
            )
        return finding(
            Level.OK,
            f"{size}, built by R8 with obfuscation on.",
            "Google measures the exact percentages in Play Console's App bundle explorer.",
        )
