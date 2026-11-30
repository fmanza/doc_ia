"""Tests para scripts/build_docs_zip.py y mkdocs_hooks.py — ZIP offline con SHA256."""

from __future__ import annotations

import hashlib
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path
from typing import Any
from unittest.mock import patch

import mkdocs_hooks
import pytest
from scripts import build_docs_zip

REPO = Path(__file__).resolve().parents[1]
# 2026-11-12T10:00:00Z: fecha fija de las entradas del ZIP en los tests (sin llamar a git).
FIXED_EPOCH = 1794477600
FIXED_DATE_TIME = (2026, 11, 12, 10, 0, 0)


@pytest.fixture(autouse=True)
def _fixed_source_date(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SOURCE_DATE_EPOCH", str(FIXED_EPOCH))


def _project(tmp_path: Path, version: str = "0.1.0") -> Path:
    (tmp_path / "pyproject.toml").write_text(
        f'[project]\nname = "demo"\nversion = "{version}"\n', encoding="utf-8"
    )
    site = tmp_path / "site"
    (site / "search").mkdir(parents=True)
    (site / "index.html").write_text("<h1>Demo</h1>", encoding="utf-8")
    (site / "search" / "search_index.js").write_text("var __index = {}", encoding="utf-8")
    return tmp_path


def _run_main(root: Path, *argv: str) -> None:
    with (
        patch.object(build_docs_zip, "ROOT", root),
        patch.object(build_docs_zip, "SITE_DIR", root / "site"),
        patch.object(build_docs_zip, "PYPROJECT", root / "pyproject.toml"),
        patch.object(sys, "argv", ["build_docs_zip.py", *argv]),
    ):
        build_docs_zip.main()


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_main_builds_strict_and_packages_versioned_zip(tmp_path: Path) -> None:
    root = _project(tmp_path)
    _fake_hooks(root)
    ok = subprocess.CompletedProcess(args=[], returncode=0)
    with patch.object(build_docs_zip.subprocess, "run", return_value=ok) as run:
        _run_main(root)
    cmd = run.call_args.args[0]
    assert cmd[-2:] == ["build", "--strict"]
    archive = root / "dist" / "doc_ia-docs-0.1.0.zip"
    assert archive.is_file()
    assert (root / "dist" / "doc_ia-docs-0.1.0.zip.sha256").is_file()
    assert "doc_ia-docs-0.1.0.zip" in (root / "dist" / "CHECKSUMS.txt").read_text()
    with zipfile.ZipFile(archive) as zf:
        assert "index.html" in zf.namelist()
        assert "search/search_index.js" in zf.namelist()


def test_versioned_zip_matches_latest_layout(tmp_path: Path) -> None:
    """Release ZIP: sin ZIP anidado y con servidor + instrucciones en la raíz (como el latest)."""
    root = _project(tmp_path)
    (root / "site" / "doc_ia-docs-latest.zip").write_bytes(b"nested")
    (root / "site" / "doc_ia-docs-latest.zip.sha256").write_text("x", encoding="utf-8")
    (root / "site" / "api").mkdir()
    (root / "site" / "api" / "index.html").write_text("<h1>API</h1>", encoding="utf-8")
    (root / "scripts").mkdir()
    (root / "scripts" / "start-server.py").write_text("print('ok')\n", encoding="utf-8")
    (root / "VER_DOCUMENTACION.md").write_text("# Ver\n", encoding="utf-8")
    _run_main(root, "--no-build")
    with zipfile.ZipFile(root / "dist" / "doc_ia-docs-0.1.0.zip") as zf:
        names = zf.namelist()
    assert sorted(names) == [
        "VER_DOCUMENTACION.md",
        "api/index.html",
        "index.html",
        "search/search_index.js",
        "start-server.py",
    ]


def test_main_no_strict_omits_flag(tmp_path: Path) -> None:
    root = _project(tmp_path)
    _fake_hooks(root)
    ok = subprocess.CompletedProcess(args=[], returncode=0)
    with patch.object(build_docs_zip.subprocess, "run", return_value=ok) as run:
        _run_main(root, "--no-strict")
    assert "--strict" not in run.call_args.args[0]


def test_main_no_build_without_site_exits_1(tmp_path: Path) -> None:
    root = _project(tmp_path)
    shutil.rmtree(root / "site")
    with pytest.raises(SystemExit) as exc:
        _run_main(root, "--no-build")
    assert exc.value.code == 1
    assert not (root / "dist").exists()


def test_main_build_failure_propagates_exit_code(tmp_path: Path) -> None:
    root = _project(tmp_path)
    _fake_hooks(root)
    failed = subprocess.CompletedProcess(args=[], returncode=3)
    with (
        patch.object(build_docs_zip.subprocess, "run", return_value=failed),
        pytest.raises(SystemExit) as exc,
    ):
        _run_main(root)
    assert exc.value.code == 3
    assert not (root / "dist").exists()


def test_main_no_build_relative_output_dir(tmp_path: Path) -> None:
    root = _project(tmp_path, version="2.0.0")
    _run_main(root, "--no-build", "--output-dir", "out")
    assert (root / "out" / "doc_ia-docs-2.0.0.zip").is_file()


def test_sha256_file_matches_archive(tmp_path: Path) -> None:
    root = _project(tmp_path)
    _run_main(root, "--no-build")
    archive = root / "dist" / "doc_ia-docs-0.1.0.zip"
    line = (root / "dist" / "doc_ia-docs-0.1.0.zip.sha256").read_text(encoding="utf-8")
    assert line == f"{_sha256(archive)}  {archive.name}\n"


def test_checksums_txt_is_append_only(tmp_path: Path) -> None:
    root = _project(tmp_path)
    _run_main(root, "--no-build")
    _run_main(root, "--no-build")
    lines = (root / "dist" / "CHECKSUMS.txt").read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2
    assert all(line.split("  ")[1] == "doc_ia-docs-0.1.0.zip" for line in lines)


def _fake_hooks(root: Path) -> Path:
    """Hooks de prueba que anotan su ejecución en un log, para verificar el orden."""
    log = root / "events.log"
    (root / "hooks").mkdir()
    (root / "hooks" / "sync_root_docs.py").write_text(
        f"def main():\n    open({str(log)!r}, 'a').write('pre\\n')\n    return 0\n",
        encoding="utf-8",
    )
    (root / "mkdocs_hooks.py").write_text(
        "def on_post_build(config, **kwargs):\n"
        f"    open({str(log)!r}, 'a').write('post ' + config['site_dir'] + '\\n')\n",
        encoding="utf-8",
    )
    return log


def _logging_run(log: Path, returncode: int = 0) -> Any:
    def run(cmd: list[str], **kwargs: Any) -> subprocess.CompletedProcess[bytes]:
        with log.open("a") as fh:
            fh.write("build\n")
        return subprocess.CompletedProcess(args=cmd, returncode=returncode)

    return run


def test_zensical_runs_hooks_around_build(tmp_path: Path) -> None:
    root = _project(tmp_path)
    log = _fake_hooks(root)
    with patch.object(build_docs_zip.subprocess, "run", side_effect=_logging_run(log)) as run:
        _run_main(root)
    assert run.call_args.args[0] == [sys.executable, "-m", "zensical", "build", "--strict"]
    assert log.read_text().splitlines() == ["pre", "build", f"post {root / 'site'}"]
    assert (root / "dist" / "doc_ia-docs-0.1.0.zip").is_file()


def test_zensical_build_failure_skips_post_build(tmp_path: Path) -> None:
    root = _project(tmp_path)
    log = _fake_hooks(root)
    with (
        patch.object(build_docs_zip.subprocess, "run", side_effect=_logging_run(log, 2)),
        pytest.raises(SystemExit) as exc,
    ):
        _run_main(root)
    assert exc.value.code == 2
    assert log.read_text().splitlines() == ["pre", "build"]
    assert not (root / "dist").exists()


@pytest.mark.parametrize("value", ["mkdocs", "zensical"])
def test_builder_option_was_removed(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], value: str
) -> None:
    """`--builder` se retiró en 0.13.0 (Zensical es el único generador): exit 2 sin construir."""
    root = _project(tmp_path)
    log = _fake_hooks(root)
    with (
        patch.object(build_docs_zip.subprocess, "run", side_effect=_logging_run(log)) as run,
        pytest.raises(SystemExit) as exc,
    ):
        _run_main(root, "--builder", value)
    assert exc.value.code == 2
    assert "unrecognized arguments: --builder" in capsys.readouterr().err
    run.assert_not_called()
    assert not log.exists()


def test_zensical_with_real_hooks_syncs_and_creates_latest_zip(tmp_path: Path) -> None:
    root = _project(tmp_path)
    (root / "hooks").mkdir()
    shutil.copy2(REPO / "hooks" / "sync_root_docs.py", root / "hooks" / "sync_root_docs.py")
    shutil.copy2(REPO / "mkdocs_hooks.py", root / "mkdocs_hooks.py")
    (root / "docs").mkdir()
    (root / "CHANGELOG.md").write_text("# Changelog\n", encoding="utf-8")
    ok = subprocess.CompletedProcess(args=[], returncode=0)
    with patch.object(build_docs_zip.subprocess, "run", return_value=ok):
        _run_main(root)
    assert (root / "docs" / "changelog.md").read_text(encoding="utf-8") == "# Changelog\n"
    assert (root / "site" / "doc_ia-docs-latest.zip").is_file()
    assert (root / "site" / "doc_ia-docs-latest.zip.sha256").is_file()


def test_post_build_hook_creates_latest_zip(tmp_path: Path) -> None:
    site = tmp_path / "site"
    site.mkdir()
    (site / "index.html").write_text("<h1>Demo</h1>", encoding="utf-8")
    mkdocs_hooks.on_post_build({"site_dir": str(site)})
    latest = site / "doc_ia-docs-latest.zip"
    assert latest.is_file()
    line = (site / "doc_ia-docs-latest.zip.sha256").read_text(encoding="utf-8")
    assert line == f"{_sha256(latest)}  {latest.name}\n"
    with zipfile.ZipFile(latest) as zf:
        names = zf.namelist()
    assert "index.html" in names
    assert "start-server.py" in names
    assert "VER_DOCUMENTACION.md" in names
    assert not any(n.endswith((".zip", ".sha256")) for n in names)


# --- Sitio navegable sin servidor (file://) --------------------------------------------------


def test_zensical_search_index_layout_is_accepted(tmp_path: Path) -> None:
    root = _project(tmp_path)
    shutil.rmtree(root / "site" / "search")
    (root / "site" / "search.js").write_text("var __index = {}", encoding="utf-8")
    _run_main(root, "--no-build")
    assert (root / "dist" / "doc_ia-docs-0.1.0.zip").is_file()


def test_external_and_file_links_are_not_folder_links(tmp_path: Path) -> None:
    root = _project(tmp_path)
    (root / "site" / "index.html").write_text(
        '<a href="https://github.com/fmanza/doc_ia/">repo</a> <a href="mailto:a@b.c/">m</a>'
        '<a href="api/x.html#a/">x</a> <a href="#top">top</a> <a href="">logo</a>'
        '<a href="../index.html">home</a> <a href="..x.html">x</a>'
        '<script src="assets/vendor/iframe-worker/shim.js"></script>',
        encoding="utf-8",
    )
    _run_main(root, "--no-build")
    assert (root / "dist" / "doc_ia-docs-0.1.0.zip").is_file()


@pytest.mark.parametrize(
    ("page", "problem"),
    [
        ('<a href="api/archetypes/">API</a>', "link to a folder api/archetypes/"),
        ('<a href="../#intro">Inicio</a>', "link to a folder ../#intro"),
        ('<img src="./">', "link to a folder ./"),
        ('<a href="..">logo</a>', "link to a folder .."),
        ('<a href="./..">logo</a>', "link to a folder ./.."),
        ('<a href=".">logo</a>', "link to a folder ."),
        ('<a href="/doc_ia/.">logo</a>', "link to a folder /doc_ia/."),
        (
            '<script src="https://unpkg.com/iframe-worker/shim"></script>',
            "remote script https://unpkg.com/iframe-worker/shim",
        ),
        ('<script defer src="//cdn.example/x.js"></script>', "remote script //cdn.example/x.js"),
    ],
)
def test_site_not_browsable_from_file_exits_1(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], page: str, problem: str
) -> None:
    root = _project(tmp_path)
    (root / "site" / "guides").mkdir()
    (root / "site" / "guides" / "a.html").write_text(page, encoding="utf-8")
    with pytest.raises(SystemExit) as exc:
        _run_main(root, "--no-build")
    assert exc.value.code == 1
    assert f"guides/a.html: {problem}" in capsys.readouterr().err
    assert not (root / "dist").exists()


def test_missing_search_index_js_exits_1(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = _project(tmp_path)
    (root / "site" / "search" / "search_index.js").unlink()
    with pytest.raises(SystemExit) as exc:
        _run_main(root, "--no-build")
    assert exc.value.code == 1
    assert "enable the `offline` plugin" in capsys.readouterr().err


def test_offline_check_runs_after_build(tmp_path: Path) -> None:
    """El build (que crea el índice JS) va antes de la comprobación."""
    root = _project(tmp_path)
    _fake_hooks(root)
    shutil.rmtree(root / "site" / "search")

    def build(cmd: list[str], **kwargs: Any) -> subprocess.CompletedProcess[bytes]:
        (root / "site" / "search.js").write_text("var __index = {}", encoding="utf-8")
        return subprocess.CompletedProcess(args=cmd, returncode=0)

    with patch.object(build_docs_zip.subprocess, "run", side_effect=build):
        _run_main(root)
    assert (root / "dist" / "doc_ia-docs-0.1.0.zip").is_file()


def test_problem_report_is_truncated(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root = _project(tmp_path)
    links = "".join(f'<a href="p{i}/">p</a>' for i in range(25))
    (root / "site" / "index.html").write_text(links, encoding="utf-8")
    with pytest.raises(SystemExit):
        _run_main(root, "--no-build")
    err = capsys.readouterr().err
    assert err.count("link to a folder") == build_docs_zip.MAX_REPORTED_PROBLEMS
    assert "... and 5 more" in err


def _zip_from(root: Path, out: str) -> bytes:
    _run_main(root, "--no-build", "--output-dir", out)
    return (root / out / "doc_ia-docs-0.1.0.zip").read_bytes()


def test_versioned_zip_is_reproducible(tmp_path: Path) -> None:
    """Mismo site/ → mismos bytes, aunque cambien la hora del sistema y la de los ficheros."""
    root = _project(tmp_path)
    first = _zip_from(root, "a")
    for path in (root / "site").rglob("*"):
        if path.is_file():
            path.touch()
    with patch("time.time", return_value=4_000_000_000):
        second = _zip_from(root, "b")
    assert first == second
    with zipfile.ZipFile(root / "a" / "doc_ia-docs-0.1.0.zip") as zf:
        assert {info.date_time for info in zf.infolist()} == {FIXED_DATE_TIME}
        assert [info.filename for info in zf.infolist()] == sorted(zf.namelist())


def test_zip_date_falls_back_to_1980_without_epoch_or_git(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("SOURCE_DATE_EPOCH")
    with patch.object(build_docs_zip, "ROOT", tmp_path):  # sin repositorio git
        assert build_docs_zip._zip_date_time() == build_docs_zip.ZIP_MIN_DATE_TIME
    assert mkdocs_hooks._zip_date_time(tmp_path) == mkdocs_hooks.ZIP_MIN_DATE_TIME


def test_zip_date_uses_last_commit_without_epoch(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SOURCE_DATE_EPOCH")
    head = subprocess.run(
        ["git", "log", "-1", "--format=%ct"], cwd=REPO, capture_output=True, text=True, check=True
    ).stdout.strip()
    import time  # noqa: PLC0415

    expected = tuple(time.gmtime(int(head))[:6])
    assert build_docs_zip._zip_date_time() == expected
    assert mkdocs_hooks._zip_date_time(REPO) == expected


def test_latest_and_versioned_zip_have_same_bytes(tmp_path: Path) -> None:
    """El ZIP latest (post-build) y el versionado empaquetan lo mismo con el mismo formato."""
    root = _project(tmp_path)
    shutil.copy2(REPO / "scripts" / "start-server.py", tmp_path / "start-server.py")
    mkdocs_hooks.on_post_build({"site_dir": str(root / "site")})
    latest = root / "site" / "doc_ia-docs-latest.zip"
    with zipfile.ZipFile(latest) as zf:
        latest_entries = {i.filename: (i.date_time, zf.read(i.filename)) for i in zf.infolist()}
    assert {d for d, _ in latest_entries.values()} == {FIXED_DATE_TIME}
    hook_again = latest.read_bytes()
    mkdocs_hooks.on_post_build({"site_dir": str(root / "site")})
    assert latest.read_bytes() == hook_again


def test_kit_copy_refuses_to_build_doc_ia_instead_of_the_destination(tmp_path: Path) -> None:
    """La copia en <destino>/.doc_ia/scripts/ es la plantilla del Paso B1: no debe construir."""
    script = tmp_path / "UFV" / ".doc_ia" / "scripts" / "build_docs_zip.py"
    script.parent.mkdir(parents=True)
    shutil.copyfile(Path(__file__).resolve().parents[1] / "scripts" / "build_docs_zip.py", script)
    result = subprocess.run(
        [sys.executable, str(script)], capture_output=True, text=True, check=False
    )
    assert result.returncode == 2
    assert "plantilla del kit" in result.stderr
    assert "scripts/build_docs_zip.py del destino" in result.stderr
    assert not (tmp_path / "UFV" / ".doc_ia" / "site").exists()
