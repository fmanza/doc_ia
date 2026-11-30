#!/usr/bin/env python3
"""Build the documentation site and package it as a ZIP for offline distribution.

Usage:
    python scripts/build_docs_zip.py
    python scripts/build_docs_zip.py --no-build          # only zip an existing site/
    python scripts/build_docs_zip.py --output-dir /tmp

Zensical is the only documentation generator (ADR-003); MkDocs is no longer supported.
Zensical has no ``hooks:``, so this script is the build pipeline: ``hooks/sync_root_docs.py``
before ``zensical build`` and ``mkdocs_hooks.py`` (latest ZIP in site/) after a successful
build. ``mkdocs.yml`` keeps its name: Zensical reads it natively.

Before packaging, site/ must be browsable from file:// (double click on index.html, no server):
search index inlined as JS by the ``offline`` plugin, no remote scripts and no links to folders.
Otherwise the script exits with code 1.
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import os
import re
import subprocess
import sys
import time
import tomllib
import zipfile
from datetime import datetime
from pathlib import Path
from types import ModuleType

ROOT = Path(__file__).resolve().parent.parent
KIT_DIR = ".doc_ia"  # copia del kit en un destino (scripts/kit.py)
SITE_DIR = ROOT / "site"
PYPROJECT = ROOT / "pyproject.toml"
ZIP_PREFIX = "doc_ia-docs"
# Files outside site/ shipped at the ZIP root: local server and viewing instructions.
EXTRA_FILES = ("scripts/start-server.py", "VER_DOCUMENTACION.md")

# The only documentation generator (ADR-003). `--builder` was removed in 0.13.0.
BUILDER = "zensical"

# Search index inlined as JS by the `offline` plugin: Zensical (search.js); the MkDocs Material
# layout is still accepted for sites built before the switch (ADR-003).
OFFLINE_SEARCH_INDEXES = ("search/search_index.js", "search.js")
MAX_REPORTED_PROBLEMS = 20
# Reproducible ZIP: every entry gets the same timestamp and permissions (see _zip_date_time).
ZipDateTime = tuple[int, int, int, int, int, int]
ZIP_MIN_DATE_TIME: ZipDateTime = (1980, 1, 1, 0, 0, 0)
ZIP_MIN_EPOCH = 315532800  # 1980-01-01T00:00:00Z
ZIP_FILE_MODE = 0o644
_SCRIPT_SRC_RE = re.compile(r'<script\b[^>]*\bsrc="([^"]+)"')
_URL_ATTR_RE = re.compile(r'\b(?:href|src)="([^"]*)"')
_SCHEME_RE = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*:")


def _version() -> str:
    with PYPROJECT.open("rb") as fh:
        version: str = tomllib.load(fh)["project"]["version"]
    return version


def _load_hook(relative_path: str) -> ModuleType:
    """Load a hook module by path (the repo root is not on sys.path when run as a script)."""
    path = ROOT / relative_path
    spec = importlib.util.spec_from_file_location(path.stem, path)
    if spec is None or spec.loader is None:
        raise ImportError(f"Cannot load hook module: {path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _pre_build() -> None:
    print("[build_docs_zip] Pre-build: hooks/sync_root_docs.py")
    _load_hook("hooks/sync_root_docs.py").main()


def _post_build() -> None:
    print("[build_docs_zip] Post-build: mkdocs_hooks.py")
    _load_hook("mkdocs_hooks.py").on_post_build({"site_dir": str(SITE_DIR)})


def _build(strict: bool) -> None:
    cmd = [sys.executable, "-m", BUILDER, "build"]
    if strict:
        cmd.append("--strict")
    _pre_build()
    print(f"[build_docs_zip] Building with: {' '.join(cmd)}")
    result = subprocess.run(cmd, cwd=ROOT)
    if result.returncode != 0:
        sys.exit(result.returncode)
    _post_build()


def _is_remote(url: str) -> bool:
    return url.startswith("//") or _SCHEME_RE.match(url) is not None


def _is_folder(url: str) -> bool:
    """Local URL naming a folder (`a/`, `.`, `..`, `./..`): from file:// it opens a listing.

    An empty path (`""`, `#top`) is the page itself and is fine.
    """
    if _is_remote(url):
        return False
    path = url.split("#", 1)[0].split("?", 1)[0]
    return path.endswith("/") or path.rsplit("/", 1)[-1] in {".", ".."}


def _offline_problems(site_dir: Path) -> list[str]:
    """Reasons why site_dir cannot be browsed from file:// (empty list: ready)."""
    problems: list[str] = []
    if not (site_dir / "index.html").is_file():
        problems.append("index.html missing")
    if not any((site_dir / index).is_file() for index in OFFLINE_SEARCH_INDEXES):
        indexes = " or ".join(OFFLINE_SEARCH_INDEXES)
        problems.append(f"no search index as JS ({indexes}): enable the `offline` plugin")
    for page in sorted(site_dir.rglob("*.html")):
        html = page.read_text(encoding="utf-8", errors="replace")
        name = page.relative_to(site_dir).as_posix()
        for src in _SCRIPT_SRC_RE.findall(html):
            if _is_remote(src):
                problems.append(f"{name}: remote script {src}")
        for url in _URL_ATTR_RE.findall(html):
            if _is_folder(url):
                problems.append(f"{name}: link to a folder {url}")
    return problems


def _check_offline(site_dir: Path) -> None:
    problems = _offline_problems(site_dir)
    if not problems:
        return
    print(
        f"[build_docs_zip] ERROR: {site_dir} cannot be opened without a server "
        "(use_directory_urls: false, `offline` plugin, local iframe-worker in extra.polyfills):",
        file=sys.stderr,
    )
    for problem in problems[:MAX_REPORTED_PROBLEMS]:
        print(f"  - {problem}", file=sys.stderr)
    if len(problems) > MAX_REPORTED_PROBLEMS:
        print(f"  ... and {len(problems) - MAX_REPORTED_PROBLEMS} more", file=sys.stderr)
    sys.exit(1)


def _zip_date_time() -> ZipDateTime:
    """Fixed timestamp for every ZIP entry, so the same commit gives the same bytes.

    ``SOURCE_DATE_EPOCH`` (reproducible-builds convention), else the date of the last commit,
    else 1980-01-01 (the ZIP minimum). Interpreted as UTC.
    """
    epoch = os.environ.get("SOURCE_DATE_EPOCH", "").strip()
    if not epoch:
        try:
            epoch = subprocess.run(
                ["git", "log", "-1", "--format=%ct"],
                cwd=ROOT,
                capture_output=True,
                text=True,
                check=False,
            ).stdout
            epoch = (epoch or "").strip()
        except OSError:
            epoch = ""
    if epoch.isdigit() and int(epoch) >= ZIP_MIN_EPOCH:
        year, month, day, hour, minute, second = time.gmtime(int(epoch))[:6]
        return (year, month, day, hour, minute, second)
    return ZIP_MIN_DATE_TIME


def _add_entry(zf: zipfile.ZipFile, path: Path, arcname: str, date_time: ZipDateTime) -> None:
    info = zipfile.ZipInfo(arcname, date_time=date_time)
    info.compress_type = zipfile.ZIP_DEFLATED
    info.external_attr = ZIP_FILE_MODE << 16
    zf.writestr(info, path.read_bytes())


def _zip(output_dir: Path, version: str) -> Path:
    """Same layout as the latest ZIP of mkdocs_hooks.py: site/ without nested archives + extras.

    Reproducible: sorted entries, fixed timestamp (:func:`_zip_date_time`) and fixed permissions.
    """
    output_dir.mkdir(parents=True, exist_ok=True)
    archive = output_dir / f"{ZIP_PREFIX}-{version}.zip"
    date_time = _zip_date_time()
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as zf:
        for file_path in sorted(p for p in SITE_DIR.rglob("*") if p.is_file()):
            if file_path.suffix in (".zip", ".sha256"):
                continue
            _add_entry(zf, file_path, file_path.relative_to(SITE_DIR).as_posix(), date_time)
        for extra in EXTRA_FILES:
            extra_path = ROOT / extra
            if extra_path.is_file():
                _add_entry(zf, extra_path, extra_path.name, date_time)
    print(f"[build_docs_zip] Created: {archive}")
    return archive


def _sha256_file(file_path: Path) -> str:
    """Calculate SHA256 hash of a file."""
    sha256_hash = hashlib.sha256()
    with open(file_path, "rb") as f:
        for chunk in iter(lambda: f.read(8192), b""):
            sha256_hash.update(chunk)
    return sha256_hash.hexdigest()


def _create_checksum_files(archive: Path) -> str:
    """Create .sha256 and CHECKSUMS.txt files for integrity validation."""
    sha256_hash = _sha256_file(archive)

    sha256_file = archive.with_suffix(".zip.sha256")
    with open(sha256_file, "w") as f:
        f.write(f"{sha256_hash}  {archive.name}\n")

    checksums_file = archive.parent / "CHECKSUMS.txt"
    timestamp = datetime.now().isoformat()
    with open(checksums_file, "a") as f:
        f.write(f"{sha256_hash}  {archive.name}  ({timestamp})\n")

    file_size_mb = archive.stat().st_size / (1024 * 1024)
    print(f"\n[build_docs_zip] ZIP created: {archive.name} ({file_size_mb:.2f} MB)")
    print(f"[build_docs_zip] SHA256: {sha256_hash}")
    print(f"[build_docs_zip] Checksum saved to: {sha256_file.name}")
    print(f"[build_docs_zip] All checksums in: {checksums_file.name}")

    return sha256_hash


def main() -> None:
    parser = argparse.ArgumentParser(description="Build docs and package as offline ZIP.")
    parser.add_argument(
        "--no-strict",
        dest="strict",
        action="store_false",
        default=True,
        help="Skip --strict flag when building",
    )
    parser.add_argument(
        "--no-build",
        action="store_true",
        default=False,
        help="Skip the build step; zip whatever is already in site/",
    )
    parser.add_argument(
        "--output-dir",
        default="dist",
        metavar="DIR",
        help="Directory for the output ZIP (default: dist/)",
    )
    args = parser.parse_args()

    if ROOT.name == KIT_DIR:
        # Copia del kit en un destino: es la plantilla del Paso B1, no el pipeline del destino.
        print(
            "[build_docs_zip] ERROR: este build_docs_zip.py es la plantilla del kit "
            f"({KIT_DIR}/scripts/); construiría doc_ia, no el destino. Ejecuta el "
            "scripts/build_docs_zip.py del destino o, si falta, créalo adaptando esta plantilla "
            "(document_project.prompt.md, Paso B1).",
            file=sys.stderr,
        )
        sys.exit(2)

    if not args.no_build:
        _build(args.strict)
    elif not SITE_DIR.exists():
        print(
            f"[build_docs_zip] ERROR: {SITE_DIR} does not exist. Run without --no-build first.",
            file=sys.stderr,
        )
        sys.exit(1)
    _check_offline(SITE_DIR)

    output_dir = (
        Path(args.output_dir) if Path(args.output_dir).is_absolute() else ROOT / args.output_dir
    )
    archive = _zip(output_dir, _version())
    _create_checksum_files(archive)


if __name__ == "__main__":
    main()
