"""Builds an AndroidApp from an APK (plus its split APKs) or from an Android App Bundle.

Everything read from a zip is bounded: a manifest or resource table above its limit is
refused or skipped, and libraries are read only as far as their ELF headers.
"""

from __future__ import annotations

import contextlib
import re
import struct
import zipfile
import zlib
from collections import deque
from collections.abc import Callable, Mapping, Sequence
from dataclasses import replace
from functools import partial
from pathlib import Path
from typing import Any, BinaryIO

from readytoship.android import manifest as manifest_mod
from readytoship.android.formats import arsc, axml, bundle, dex, elf, signing
from readytoship.android.model import (
    AndroidApp,
    Dex,
    DexMarker,
    Manifest,
    MavenLibrary,
    NativeLib,
    NetworkConfig,
    SharedPaths,
    Signer,
)
from readytoship.core import LoadError, freeze

_LOCAL_HEADER = 30
_ARSC = "resources.arsc"
# Checks read only ELF headers: libraries are read up to LIB_PREFIX, or as far as their
# program headers reach when those sit further in, never past LIB_MAX.
LIB_PREFIX = 64 * 1024
LIB_MAX = 1024 * 1024  # real libraries put program headers at byte 64
# Only a library's ELF header and program headers are kept (a few hundred bytes in real ones);
# all libraries together may keep this much, so many crafted libraries can't exhaust memory.
LIBS_BUDGET = 64 * 1024 * 1024
MANIFEST_MAX = 16 * 1024 * 1024
RESOURCES_MAX = 64 * 1024 * 1024
DEPENDENCIES_MAX = 4 * 1024 * 1024
_DEPENDENCIES = "BUNDLE-METADATA/com.android.tools.build.libraries/dependencies.pb"
_MAPPING = "BUNDLE-METADATA/com.android.tools.build.obfuscation/proguard.map"
# A DEX file is read whole to list its classes, one at a time; real ones stay under 64 MiB.
DEX_MAX = 128 * 1024 * 1024
VERSION_FILE_MAX = 1024  # a library's version file holds one line or two
LIBRARY_FILES_MAX = 5000  # version files read in one archive; real apps have a few hundred
_DEX = re.compile(r"classes[0-9]*\.dex")
_VERSION_FILE = re.compile(r"META-INF/([^/_]+)_([^/]+)\.version")
_PROPERTIES = re.compile(r"([^/]+)\.properties")


def load(paths: Sequence[Path]) -> AndroidApp:
    bundles = [p for p in paths if p.suffix.lower() == ".aab"]
    if bundles and len(paths) != 1:
        raise LoadError("check an .aab on its own, without other files")
    try:
        return load_bundle(bundles[0]) if bundles else load_apks(paths)
    except (zipfile.BadZipFile, zlib.error, EOFError, NotImplementedError) as e:
        # NotImplementedError: unsupported compression.
        raise LoadError(f"unreadable archive: {e}") from e
    except RuntimeError as e:
        # zipfile raises a bare RuntimeError for an encrypted entry. Any other RuntimeError
        # (RecursionError included) is a bug in readytoship, not bad input, so it propagates.
        if type(e) is not RuntimeError or "encrypted" not in str(e):
            raise
        raise LoadError(f"unreadable archive: {e}") from e
    except OSError as e:
        raise LoadError(f"cannot read {e.filename or paths[0]}: {e.strerror or e}") from e


def load_apks(paths: Sequence[Path]) -> AndroidApp:
    """A base APK and any of its split APKs, in any order."""
    if not paths:
        raise LoadError("no APK given")
    base: Manifest | None = None
    libs = _Libs()
    features: list[Manifest] = []
    base_styles: arsc.StyleTable | None = None
    split_styles: list[arsc.StyleTable] = []
    configs = _XmlConfigs()
    signatures = _Signatures()
    code = _Code()
    for path in paths:
        with _open_zip(path) as zf, path.open("rb") as raw:
            code.scan(zf, "")
            data = _read(zf, "AndroidManifest.xml", MANIFEST_MAX)
            table = _styles(zf, _ARSC)
            manifest = _manifest(path, partial(axml.parse, data), table)
            for info in zf.infolist():
                if _is_lib(info):
                    libs.add(_native_lib(zf, raw, info))
            configs.scan(zf, "res/", axml.parse)
            if manifest.split is None:
                if base is not None:
                    raise LoadError("more than one base APK given; pass one base and its splits")
                base = manifest
                base_styles = table
                signatures.add_jar(zf)
                signatures.add_block(raw, path.stat().st_size)
            else:  # a feature split declares its own activities, services, permissions, themes
                features.append(manifest)
                if table is not None:
                    split_styles.append(table)
    if base is None:
        raise LoadError("only split APKs given; pass the base APK too")
    # A split APK's <uses-permission> is ignored by the package manager (it reads them only
    # from the base APK), so only its activities and services count.
    base = _with_features(base, features, permissions=False)
    opt_outs, maybe = _opt_outs(base_styles, split_styles)
    return AndroidApp(
        tuple(paths),
        base,
        libs.items(),
        edge_to_edge_opt_outs=opt_outs,
        edge_to_edge_maybe=maybe,
        split_names=tuple(m.split for m in features if m.split),
        network_configs=tuple(configs.network),
        shared_paths=tuple(configs.paths),
        signers=tuple(signatures.signers),
        unread_signatures=tuple(signatures.unread),
        dex=code.dex(),
        libraries=code.libraries(),
    )


def load_bundle(path: Path) -> AndroidApp:
    """An Android App Bundle: protobuf manifest, <module>/lib/<abi>/*.so, BundleConfig.pb."""
    with _open_zip(path) as zf:
        # Every module keeps its own resource table (<module>/resources.pb).
        tables = {
            name.split("/")[0]: _styles(zf, name, proto=True)
            for name in zf.namelist()
            if name.endswith("/resources.pb") and name.count("/") == 1
        }
        data = _read(zf, "base/manifest/AndroidManifest.xml", MANIFEST_MAX)
        manifest = _manifest(path, partial(bundle.read_xml, data), tables.get("base"))
        # Feature modules declare their own activities in <module>/manifest/AndroidManifest.xml.
        features = [
            _manifest(
                path,
                partial(bundle.read_xml, _read(zf, name, MANIFEST_MAX)),
                tables.get(name.split("/")[0]),
            )
            for name in zf.namelist()
            if name.endswith("/manifest/AndroidManifest.xml")
            and name.count("/") == 2
            and not name.startswith("base/")
        ]
        manifest = _with_features(manifest, features)
        # Native code can sit in any module: base/lib/... and <feature>/lib/<abi>/x.so.
        # Base libraries get the same path as in an APK, so a library keeps its finding id.
        libs = _Libs()
        for info in zf.infolist():
            if _is_bundle_lib(info):
                libs.add(
                    NativeLib(
                        info.filename.removeprefix("base/"),
                        info.filename.split("/")[2],
                        True,
                        None,
                        _lib_head(zf, info),
                    )
                )
        try:
            config = _read(zf, "BundleConfig.pb", MANIFEST_MAX)
            alignment = bundle.page_alignment(config)
            version: str | None = bundle.bundletool_version(config) or None
        except (LoadError, bundle.ProtoError):
            alignment, version = None, None
        try:
            listed: bytes | None = _read(zf, _DEPENDENCIES, DEPENDENCIES_MAX)
        except LoadError:  # missing, or over the limit
            listed = None
        split_styles = [t for module, t in tables.items() if module != "base" and t is not None]
        opt_outs, maybe = _opt_outs(tables.get("base"), split_styles)
        configs = _XmlConfigs()
        configs.scan(zf, "base/res/", bundle.read_xml)
        signatures = _Signatures()
        signatures.add_jar(zf)
        code = _Code()
        modules = {name.split("/")[0] for name in zf.namelist() if name.count("/") >= 2}
        for module in sorted(modules - {"BUNDLE-METADATA", "META-INF"}):
            code.scan(zf, f"{module}/", bundle_module=True)
        code.mapping = _MAPPING in zf.namelist()
        if listed is not None:
            with contextlib.suppress(bundle.ProtoError):  # checks only lose the names
                code.add_listed(bundle.dependencies(listed).libraries)
    return AndroidApp(
        (path,),
        manifest,
        libs.items(),
        is_bundle=True,
        bundle_alignment=alignment,
        bundletool_version=version,
        dependencies=listed,
        edge_to_edge_opt_outs=opt_outs,
        edge_to_edge_maybe=maybe,
        network_configs=tuple(configs.network),
        shared_paths=tuple(configs.paths),
        signers=tuple(signatures.signers),
        unread_signatures=tuple(signatures.unread),
        dex=code.dex(),
        libraries=code.libraries(),
        libraries_listed=code.listed,
    )


class _Code:
    """Collects the DEX files and library version files of the archives or modules scanned."""

    def __init__(self) -> None:
        self.files = self.size = self.unread = self.classes = self.short = 0
        self.markers: dict[DexMarker, None] = {}
        self.mapping = False
        self.listed = False  # the bundle's own list of libraries was read
        self._libraries: dict[tuple[str, str], MavenLibrary] = {}
        self._listed: dict[tuple[str, str], MavenLibrary] = {}

    def scan(self, zf: zipfile.ZipFile, prefix: str, bundle_module: bool = False) -> None:
        """An APK's entries (prefix ""), or one bundle module's: <module>/dex/ and
        <module>/root/, which bundletool puts at the APK's root."""
        dex_dir = f"{prefix}dex/" if bundle_module else prefix
        root = f"{prefix}root/" if bundle_module else prefix
        version_files = 0
        for info in zf.infolist():
            name = info.filename
            if name.startswith(dex_dir) and _DEX.fullmatch(name[len(dex_dir) :]):
                self._add_dex(zf, info)
            elif name.startswith(root) and version_files < LIBRARY_FILES_MAX:
                rest = name[len(root) :]
                found = _VERSION_FILE.fullmatch(rest) or _PROPERTIES.fullmatch(rest)
                if found and info.file_size <= VERSION_FILE_MAX:
                    version_files += 1
                    self._add_version_file(found, zf.read(info))

    def _add_dex(self, zf: zipfile.ZipFile, info: zipfile.ZipInfo) -> None:
        self.files += 1
        self.size += info.file_size
        if info.file_size > DEX_MAX:
            self.unread += 1
            return
        try:
            parsed = dex.parse(_read(zf, info.filename, DEX_MAX))
        except dex.DexError:
            self.unread += 1
            return
        self.markers.update(dict.fromkeys(parsed.markers))
        self.classes += len(parsed.classes)
        self.short += sum(map(dex.is_short_name, parsed.classes))

    def _add_version_file(self, found: re.Match[str], data: bytes) -> None:
        text = data.decode("utf-8", "replace")
        if found.re is _VERSION_FILE:
            group, artifact, version = found[1], found[2], text.strip()
        else:  # play-services-*.properties, firebase-*.properties: version=..., client=...
            values = dict(line.split("=", 1) for line in text.splitlines() if "=" in line)
            artifact = values.get("client", found[1]).strip()
            version = values.get("version", "").strip()
            group = (
                "com.google.android.gms"
                if artifact.startswith("play-services")
                else "com.google.firebase"
                if artifact.startswith("firebase-")
                else ""
            )
        if artifact and len(version) <= 100:
            self._libraries.setdefault((group, artifact), MavenLibrary(group, artifact, version))

    def add_listed(self, libraries: Sequence[MavenLibrary]) -> None:
        self.listed = True
        for lib in libraries:
            if lib.artifact:
                self._listed.setdefault((lib.group, lib.artifact), lib)

    def dex(self) -> Dex:
        return Dex(
            self.files,
            self.size,
            self.unread,
            frozenset(self.markers),
            self.classes,
            self.short,
            self.mapping,
        )

    def libraries(self) -> tuple[MavenLibrary, ...]:
        """The bundle's own list first; version files add what it doesn't name."""
        merged = dict(self._listed)
        for key, lib in self._libraries.items():
            merged.setdefault(key, lib)
        return tuple(sorted(merged.values(), key=lambda lib: (lib.group, lib.artifact)))


SIGNATURE_MAX = 1024 * 1024  # a JAR signature block; real ones are a few KB
_SIGNATURE_SUFFIXES = (".RSA", ".DSA", ".EC")


class _Signatures:
    """The certificates an archive is signed with, and the signatures that couldn't be read."""

    def __init__(self) -> None:
        self.signers: list[Signer] = []
        self.unread: list[str] = []

    def add_jar(self, zf: zipfile.ZipFile) -> None:
        """The JAR (v1) signature: META-INF/*.RSA, *.DSA or *.EC at the top of the archive. App
        Bundles are signed this way only."""
        for info in zf.infolist():
            name = info.filename
            if not (name.startswith("META-INF/") and name.count("/") == 1):
                continue
            if not name.upper().endswith(_SIGNATURE_SUFFIXES):
                continue
            if info.file_size > SIGNATURE_MAX:
                self.unread.append(name)
                continue
            try:
                with zf.open(info) as f:
                    certs = signing.pkcs7_certificates(f.read(SIGNATURE_MAX))
                self.signers += [Signer(name, signing.subject(c)) for c in certs]
            except signing.SigningError:
                self.unread.append(name)

    def add_block(self, raw: BinaryIO, size: int) -> None:
        """The first certificate of each signer in the APK Signing Block (schemes v2 and v3)."""
        try:
            self.signers += [
                Signer(f"APK Signature Scheme {scheme}", signing.subject(cert))
                for scheme, cert in signing.signing_block_certificates(raw, size)
            ]
        except signing.SigningError:
            self.unread.append("APK Signing Block")


XML_CONFIG_MAX = 1024 * 1024  # network security configs and FileProvider paths are tiny
# All res/ XML files read while looking for those configs: real apps' compiled XML adds up
# to tens of MB at most, so a zip of many small deflate bombs is refused instead of costing
# minutes of decompression.
XML_CONFIGS_BUDGET = 256 * 1024 * 1024
# Those that mention one of those configs are parsed, which is far slower. The most in 100
# published apps was 9 MB.
XML_PARSED_BUDGET = 32 * 1024 * 1024

# FileProvider path elements; each shares a directory (its path attribute narrows it).
_PATH_TAGS = (
    "root-path",
    "files-path",
    "cache-path",
    "external-path",
    "external-files-path",
    "external-cache-path",
    "external-media-path",
)
_BROAD = ("", ".", "/", "./")


def _marker(text: str) -> tuple[bytes, bytes]:
    """The bytes a compiled XML file's string pool holds for text, in UTF-8 and UTF-16LE."""
    return text.encode(), text.encode("utf-16-le")


_NETWORK = _marker("network-security-config")
_PATHS = _marker("-path")


class _XmlConfigs:
    """Network security configs and FileProvider path files found under res/. They are matched
    by their root element rather than through the resource table, which is cheaper and works
    when a resource shrinker renamed the files."""

    def __init__(self) -> None:
        self.network: list[NetworkConfig] = []
        self.paths: list[SharedPaths] = []
        self._budget = XML_CONFIGS_BUDGET
        self._parsed = 0

    def scan(
        self, zf: zipfile.ZipFile, prefix: str, parse: Callable[[bytes], axml.Element]
    ) -> None:
        for info in zf.infolist():
            name = info.filename
            if not (name.startswith(prefix) and name.endswith(".xml")):
                continue
            if info.file_size > XML_CONFIG_MAX:
                continue
            with zf.open(info) as f:
                data = f.read(XML_CONFIG_MAX)
            self._budget -= len(data)
            if self._budget < 0:
                raise LoadError(
                    f"the XML files under {prefix} decompress to more than "
                    f"{XML_CONFIGS_BUDGET // (1024 * 1024)} MB"
                )
            is_network = any(m in data for m in _NETWORK)
            if not is_network and not any(m in data for m in _PATHS):
                continue
            self._parsed += len(data)
            if self._parsed > XML_PARSED_BUDGET:
                raise LoadError(
                    f"the XML files under {prefix} that may be security or file-sharing configs "
                    f"add up to more than {XML_PARSED_BUDGET >> 20} MB"
                )
            try:
                root = parse(data)
            except (axml.AxmlError, bundle.ProtoError):
                continue
            shown = name.removeprefix("base/")
            if root.tag == "network-security-config":
                self.network.append(_network_config(shown, root))
            elif root.tag == "paths":
                self.paths.append(SharedPaths(shown, _broad_paths(root)))


def _network_config(path: str, root: axml.Element) -> NetworkConfig:
    cleartext: list[str] = []
    user_certs: list[str] = []

    # Iterative: <domain-config> elements nest, and crafted files can nest them deeply.
    todo = deque((el, "base-config") for el in root.find_all("base-config"))
    todo += ((el, "domain-config") for el in root.find_all("domain-config"))
    while todo:
        el, where = todo.popleft()
        value = el.attrs.get("cleartextTrafficPermitted")
        if value is not None and value.as_bool() is True:
            cleartext.append(where)
        for anchors in el.find_all("trust-anchors"):
            if any(
                (c.attrs.get("src") and (c.attrs["src"].as_str() or "").strip() == "user")
                for c in anchors.find_all("certificates")
            ):
                user_certs.append(where)
        todo += [(child, "domain-config") for child in el.find_all("domain-config")]
    # <debug-overrides> apply only when android:debuggable is true, so they are skipped.
    return NetworkConfig(path, tuple(dict.fromkeys(cleartext)), tuple(dict.fromkeys(user_certs)))


def _broad_paths(root: axml.Element) -> tuple[str, ...]:
    broad = []
    for el in root.children:
        if el.tag not in _PATH_TAGS:
            continue
        value = el.attrs.get("path")
        shared = (value.as_str() if value is not None else "") or ""
        if el.tag == "root-path" or shared.strip() in _BROAD:
            broad.append(f'<{el.tag} path="{shared}">')
    return tuple(broad)


class _Libs:
    """Native libraries read so far, refusing input whose headers together exceed LIBS_BUDGET."""

    def __init__(self) -> None:
        self._libs: list[NativeLib] = []
        self._kept = 0

    def add(self, lib: NativeLib) -> None:
        self._kept += len(lib.data)
        if self._kept > LIBS_BUDGET:
            raise LoadError(
                f"native library headers add up to more than {LIBS_BUDGET >> 20} MiB "
                f"(after {len(self._libs)} libraries); refusing to read further"
            )
        self._libs.append(lib)

    def items(self) -> tuple[NativeLib, ...]:
        return tuple(self._libs)


def _with_features(
    base: Manifest, features: Sequence[Manifest], permissions: bool = True
) -> Manifest:
    """The base manifest plus the activities and services that feature modules declare, and
    their permissions (which the build merges into the base manifest) when `permissions` is set.
    Each is listed once: a feature can repeat one, and so can a single manifest."""

    def merged(field: str, key: Callable[[Any], object]) -> tuple[Any, ...]:
        # Within one manifest the last declaration wins, as on Android; the base's wins over a
        # feature's.
        found: dict[object, Any] = {key(item): item for item in getattr(base, field)}
        for feature in features:
            for item in getattr(feature, field):
                found.setdefault(key(item), item)
        return tuple(found.values())

    def by_name(x: Any) -> object:
        return x.name

    def itself(x: Any) -> object:
        return x

    return replace(
        base,
        activities=merged("activities", by_name),
        services=merged("services", by_name),
        permissions=merged("permissions", itself) if permissions else base.permissions,
        unexported=merged("unexported", itself),
        billing_versions=tuple(v for m in (base, *features) for v in m.billing_versions),
        queried_actions=frozenset().union(*(m.queried_actions for m in (base, *features))),
    )


def _manifest(
    path: Path, parse: Callable[[], axml.Element], table: arsc.StyleTable | None
) -> Manifest:
    """Parses and interprets a manifest, with the bool resources of `table` (the resource
    table next to it, when readable) filled in. Anything wrong with it is a problem with the
    input, reported as LoadError, never a crash."""
    try:
        root = parse()
        if table is not None:
            _resolve_bools(root, table)
        return manifest_mod.from_tree(root)
    except (axml.AxmlError, bundle.ProtoError) as e:
        raise LoadError(f"{path}: unreadable manifest ({e})") from e


def _resolve_bools(root: axml.Element, table: arsc.StyleTable) -> None:
    """Replaces each attribute that points at a bool resource (android:debuggable="@bool/x")
    with the resource's value, when the table gives it the same value in every configuration.
    Any other reference stays, and the manifest reader counts its value as unknown."""
    todo = [root]
    while todo:
        el = todo.pop()
        for name, value in el.attrs.items():
            if value.is_reference and (known := table.constant(value.data)) is not None:
                el.attrs[name] = axml.Value(axml.TYPE_BOOLEAN, int(known), None)
        todo += el.children


# What the loader reads from an archive: manifests and other compiled XML, resource tables,
# BundleConfig.pb and native libraries.
_READ = (".xml", ".arsc", ".pb", ".so", ".dex", ".version", ".properties")


def _open_zip(path: Path) -> zipfile.ZipFile:
    try:
        zf = zipfile.ZipFile(path)
    except (zipfile.BadZipFile, OSError) as e:
        raise LoadError(f"cannot open {path}: {e}") from e
    repeated = _repeated(zf.namelist())
    if repeated is not None:
        zf.close()
        raise LoadError(f"{path}: {repeated} is in the archive more than once")
    return zf


def _repeated(names: Sequence[str]) -> str | None:
    """The first entry the loader would read whose name the archive holds more than once.
    Python's zipfile reads the last entry of a repeated name and Android may read another, so
    a finding about such an archive could be about bytes Android never uses."""
    seen: set[str] = set()
    for name in names:
        if name in seen and name.endswith(_READ):
            return name
        seen.add(name)
    return None


def _read(zf: zipfile.ZipFile, name: str, limit: int) -> bytes:
    try:
        info = zf.getinfo(name)
    except KeyError:
        raise LoadError(f"the archive has no {name}") from None
    if info.file_size > limit:
        raise LoadError(f"{name} is larger than {limit >> 20} MiB; refusing to read it")
    with zf.open(info) as f:
        return f.read(limit)


def _opt_outs(
    base: arsc.StyleTable | None, splits: Sequence[arsc.StyleTable]
) -> tuple[Mapping[int, str] | None, Mapping[int, str]]:
    """Styles that opt out of edge-to-edge, and those that may (through a reference that
    couldn't be resolved), across the base table and the feature splits' tables; (None, {})
    when the base table couldn't be read, so the check says it couldn't look."""
    if base is None:
        return None, freeze({})
    merged = arsc.StyleTable().merge(base)
    for table in splits:
        merged.merge(table)
    sure, maybe = merged.resolve()
    return freeze(sure), freeze(maybe)


def _styles(zf: zipfile.ZipFile, name: str, proto: bool = False) -> arsc.StyleTable | None:
    """A resource table's styles and bools, or None when it is missing, too large or
    unreadable."""
    try:
        data = _read(zf, name, RESOURCES_MAX)
        read = bundle.read_styles if proto else arsc.read_styles
        return read(data, axml.ATTR_EDGE_TO_EDGE_OPT_OUT)
    except (
        LoadError,
        arsc.ArscError,
        bundle.ProtoError,
        zipfile.BadZipFile,
        zlib.error,
        EOFError,
        NotImplementedError,
        RuntimeError,
    ):
        return None


def _is_lib(info: zipfile.ZipInfo) -> bool:
    parts = info.filename.split("/")
    return len(parts) == 3 and parts[0] == "lib" and parts[2].endswith(".so")


def _is_bundle_lib(info: zipfile.ZipInfo) -> bool:
    parts = info.filename.split("/")
    return len(parts) == 4 and parts[1] == "lib" and parts[3].endswith(".so")


def _lib_head(zf: zipfile.ZipFile, info: zipfile.ZipInfo) -> bytes:
    """The start of a library, up to the end of its ELF program headers (the first 64 bytes
    when it isn't ELF, enough to tell)."""
    with zf.open(info) as f:
        data = f.read(LIB_PREFIX)
        end = elf.headers_end(data)
        if end is None:
            return data[:64]
        if end > len(data):
            data += f.read(min(end, LIB_MAX) - len(data))
    return data[: max(end, 64)]


def _native_lib(zf: zipfile.ZipFile, raw: BinaryIO, info: zipfile.ZipInfo) -> NativeLib:
    return NativeLib(
        path=info.filename,
        abi=info.filename.split("/")[1],
        compressed=info.compress_type != zipfile.ZIP_STORED,
        data_offset=_data_offset(raw, info),
        data=_lib_head(zf, info),
    )


def _data_offset(raw: BinaryIO, info: zipfile.ZipInfo) -> int:
    """Data starts after the local header, whose extra field can differ from the central
    directory's copy (zipalign pads it), so read the local header itself."""
    raw.seek(info.header_offset)
    header = raw.read(_LOCAL_HEADER)
    if len(header) != _LOCAL_HEADER or header[:4] != b"PK\x03\x04":
        raise LoadError(f"bad local zip header for {info.filename}")
    name_len, extra_len = struct.unpack_from("<HH", header, 26)
    return int(info.header_offset + _LOCAL_HEADER + name_len + extra_len)
