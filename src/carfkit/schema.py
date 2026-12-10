"""Locate, download and verify the official OECD CARF XML Schema v1.5.

The XSD files are not bundled with this package: the OECD publishes them without an
explicit licence notice, so carfkit downloads them on first use and verifies every
file against a pinned SHA-256 before it is used.

Sources, tried in order:

1. The official OECD ZIP (``OFFICIAL_ZIP_URL``), verified against ``ZIP_SHA256`` and
   the per-file hashes.  oecd.org sometimes refuses non-browser clients (HTTP 403).
2. Byte-identical copies published by tax administrations on GitHub
   (HM Revenue & Customs, Hungarian NAV).  These are only accepted if every file
   matches the pinned SHA-256 of the official OECD ZIP content.

You can also download the ZIP in a browser and run ``carfkit schema install <zip>``.
"""

from __future__ import annotations

import hashlib
import io
import os
import sys
import urllib.request
import zipfile
from functools import lru_cache
from pathlib import Path

from lxml import etree

SCHEMA_VERSION = "1.5"
ROOT_XSD = "CARFXML_v1.5.xsd"

OFFICIAL_PAGE_URL = (
    "https://www.oecd.org/en/publications/"
    "crypto-asset-reporting-framework-xml-schema-july-2025_6e60235b-en/support-materials.html"
)
OFFICIAL_ZIP_URL = (
    "https://www.oecd.org/content/dam/oecd/en/topics/policy-issues/"
    "tax-transparency-and-international-co-operation/xml-schema-carf-v1.5.zip"
)
ZIP_SHA256 = "e55d533f88551d41ceec4f4b84258c6ff45116603c37cff3c11581097aa1898b"

#: SHA-256 of each file inside the official ZIP (checked 2026-12-10).
FILE_SHA256: dict[str, str] = {
    "CARFXML_v1.5.xsd": "26d78b9dab464a8ceb80cf08359cfa180456e36f53c2f2cd2e32a6c86a2cc775",
    "isocarftypes_v1.1.xsd": "1651976fcbb237085ed4a78305ae8609e708de4db5cc5c219e39f6b31ec511d7",
    "oecdcarftypes_v5.0.xsd": "f7ca31e2128c935e1658bb76ddb609734485f778cc9dd16901b713cbe718b8ed",
}

#: Byte-identical copies hosted by tax administrations (verified by hash on download).
MIRROR_BASE_URLS: tuple[str, ...] = (
    "https://raw.githubusercontent.com/hmrc/carf-reporting/main/conf/data/schemas/",
    "https://raw.githubusercontent.com/nav-gov-hu/DCC-API/main/"
    "schema/schema-oecd-carf/src/main/resources/xsd/urn/oecd/ties/carf/v1/",
)

USER_AGENT = "carfkit (+https://github.com/Xeltic69/carfkit)"
ENV_SCHEMA_DIR = "CARFKIT_SCHEMA_DIR"


class SchemaError(RuntimeError):
    """Raised when the CARF XSD files are missing or fail verification."""


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def default_schema_dir() -> Path:
    """Directory where the verified XSD files are stored."""
    env = os.environ.get(ENV_SCHEMA_DIR)
    if env:
        return Path(env)
    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
    else:
        base = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache"))
    return base / "carfkit" / "schemas" / f"carf-v{SCHEMA_VERSION}"


def verify_dir(directory: Path) -> list[str]:
    """Return a list of problems with the XSD files in ``directory`` (empty = OK)."""
    problems = []
    for name, expected in FILE_SHA256.items():
        path = directory / name
        if not path.is_file():
            problems.append(f"missing {name}")
        elif _sha256(path.read_bytes()) != expected:
            problems.append(f"SHA-256 mismatch for {name}")
    return problems


def _write_files(files: dict[str, bytes], target: Path) -> Path:
    for name, expected in FILE_SHA256.items():
        if name not in files:
            raise SchemaError(f"{name} not found")
        if _sha256(files[name]) != expected:
            raise SchemaError(f"SHA-256 mismatch for {name}")
    target.mkdir(parents=True, exist_ok=True)
    for name in FILE_SHA256:
        (target / name).write_bytes(files[name])
    return target


#: The official XSD files are well below 1 MB each; a larger ZIP member with one of
#: their names cannot match the pinned hash and is not decompressed (ZIP bombs).
MAX_XSD_BYTES = 4 * 1024 * 1024


def _files_from_zip(data: bytes, source: str = "ZIP") -> dict[str, bytes]:
    files = {}
    try:
        with zipfile.ZipFile(io.BytesIO(data)) as zf:
            for info in zf.infolist():
                base = info.filename.replace("\\", "/").rsplit("/", 1)[-1]
                if base not in FILE_SHA256 or info.is_dir():
                    continue
                if info.file_size > MAX_XSD_BYTES:
                    raise SchemaError(
                        f"{source}: {info.filename} is {info.file_size} bytes, larger than "
                        f"any official CARF XSD file ({MAX_XSD_BYTES} bytes at most)"
                    )
                with zf.open(info) as member:
                    content = member.read(MAX_XSD_BYTES + 1)
                if len(content) > MAX_XSD_BYTES:
                    raise SchemaError(f"{source}: {info.filename} is larger than declared")
                files[base] = content
    except SchemaError:
        raise
    except Exception as exc:
        # A damaged or hostile ZIP raises many types from zipfile: BadZipFile, zlib.error,
        # EOFError (truncated), NotImplementedError (compression method), RuntimeError
        # (encrypted), ValueError (negative seek from a corrupt offset), ...  Nothing from
        # it is used unless the SHA-256 matches, so every failure means "unreadable".
        raise SchemaError(
            f"{source}: not a readable ZIP file ({type(exc).__name__}: {exc})"
        ) from exc
    return files


def install_from_path(source: Path, target: Path | None = None) -> Path:
    """Install the XSD files from a downloaded ZIP or a directory, verifying hashes."""
    target = target or default_schema_dir()
    source = Path(source)
    if source.is_dir():
        files = {n: (source / n).read_bytes() for n in FILE_SHA256 if (source / n).is_file()}
    else:
        files = _files_from_zip(source.read_bytes(), str(source))
    try:
        return _write_files(files, target)
    except SchemaError as exc:
        raise SchemaError(f"{source}: {exc}") from exc


def _http_get(url: str, timeout: float = 30.0) -> bytes:
    if not url.startswith("https://"):
        raise SchemaError(f"refusing non-https URL {url}")
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})  # noqa: S310
    with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310
        return resp.read()


def fetch_schema(
    target: Path | None = None,
    *,
    use_mirrors: bool = True,
) -> Path:
    """Download the schema (official ZIP first, then mirrors) and verify every file."""
    target = target or default_schema_dir()
    errors: list[str] = []
    try:
        data = _http_get(OFFICIAL_ZIP_URL)
        if _sha256(data) != ZIP_SHA256:
            # The ZIP may be re-packed; the per-file hashes are what matters.
            errors.append("official ZIP hash differs from the pinned value; checking files")
        return _write_files(_files_from_zip(data, OFFICIAL_ZIP_URL), target)
    except Exception as exc:  # noqa: BLE001 - try the next source
        errors.append(f"official OECD ZIP: {exc}")
    if use_mirrors:
        for base in MIRROR_BASE_URLS:
            try:
                files = {name: _http_get(base + name) for name in FILE_SHA256}
                return _write_files(files, target)
            except Exception as exc:  # noqa: BLE001 - try the next source
                errors.append(f"{base}: {exc}")
    raise SchemaError(
        "could not download the CARF XML Schema v1.5:\n  "
        + "\n  ".join(errors)
        + f"\nDownload the ZIP manually from {OFFICIAL_PAGE_URL}\n"
        "and run: carfkit schema install <path-to-zip>"
    )


def ensure_schema(directory: Path | None = None, *, download: bool = True) -> Path:
    """Return a directory with verified XSD files, downloading them if allowed."""
    directory = Path(directory) if directory else default_schema_dir()
    if not verify_dir(directory):
        return directory
    if not download:
        raise SchemaError(
            f"CARF XSD files not found or invalid in {directory}; run `carfkit schema fetch`"
        )
    return fetch_schema(directory)


@lru_cache(maxsize=4)
def _load(directory: str) -> etree.XMLSchema:
    problems = verify_dir(Path(directory))
    if problems:
        raise SchemaError(f"{directory}: " + ", ".join(problems))
    doc = etree.parse(str(Path(directory) / ROOT_XSD))
    return etree.XMLSchema(doc)


def load_schema(directory: Path | None = None, *, download: bool = True) -> etree.XMLSchema:
    """Return a compiled lxml XMLSchema for CARF v1.5."""
    return _load(str(ensure_schema(directory, download=download).resolve()))
