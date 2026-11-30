"""Tests de scripts/exclusions.py y de su aplicación en snapshot_sources, doc_trace y db_trace."""

from __future__ import annotations

import subprocess
import tomllib
from pathlib import Path

import pytest
from scripts import db_trace, doc_trace, snapshot_sources
from scripts.exclusions import (
    FILE,
    ExclusionError,
    Rule,
    add_rule,
    is_excluded,
    load_rules,
    main,
    patterns_for,
    remove_rule,
    render,
)

DAY = "2026-11-30"


def _run(root: Path, *args: str) -> int:
    return main(["--root", str(root), *args])


def _add(root: Path, origin: str, pattern: str, reason: str = "fuera de alcance") -> int:
    return _run(root, "add", origin, pattern, "--reason", reason, "--date", DAY)


# --- coincidencia ---


@pytest.mark.parametrize(
    ("path", "patterns", "expected"),
    [
        ("docs/fase2/a.md", ("docs/fase2",), True),  # carpeta: excluye lo que cuelga
        ("docs/fase2b/a.md", ("docs/fase2",), False),  # no es prefijo de carpeta
        ("x/y.tmp", ("*.tmp",), True),  # «*» cruza carpetas
        ("Gestión-Usuarios/ROLES.md", ("Gestión-Usuarios/**",), True),
        ("gui/vg/Pantalla.java", ("gui/*/Pantalla.java",), True),
        ("gui\\vg\\Pantalla.java", ("gui/vg",), True),  # separador Windows
        ("README.md", ("readme.md",), False),  # rutas: distinguen mayúsculas
        ("a.md", (), False),
    ],
)
def test_is_excluded(path: str, patterns: tuple[str, ...], expected: bool) -> None:
    assert is_excluded(path, patterns) is expected


def test_is_excluded_ignore_case_for_db_names() -> None:
    assert is_excluded("mvg_fase2_tmp", ("MVG_FASE2_*",), ignore_case=True)


def test_patterns_for_includes_wildcard_origin() -> None:
    rules = (
        Rule("kuniv", "fase2", "r", DAY),
        Rule("*", "*.tmp", "r", DAY),
        Rule("survey", "x", "r", DAY),
    )
    assert patterns_for(rules, "kuniv") == ("fase2", "*.tmp")


# --- fichero ---


def test_add_list_remove_roundtrip(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert _add(tmp_path, "kuniv_wiki", "Gestión-Usuarios/**", 'Credenciales «y» "claves"') == 0
    assert _add(tmp_path, "kuniv", "./docs/fase2/") == 0
    data = tomllib.loads((tmp_path / FILE).read_text(encoding="utf-8"))
    assert [e["origen"] for e in data["excluir"]] == ["kuniv", "kuniv_wiki"]  # orden estable
    assert data["excluir"][0]["patron"] == "docs/fase2"  # normalizado
    assert data["excluir"][1]["motivo"] == 'Credenciales «y» "claves"'
    capsys.readouterr()
    assert _run(tmp_path, "list", "--origin", "kuniv") == 0
    out = capsys.readouterr().out
    assert "docs/fase2" in out and "Gestión" not in out
    assert _run(tmp_path, "remove", "kuniv", "docs/fase2") == 0
    assert [r.origin for r in load_rules(tmp_path)] == ["kuniv_wiki"]


def test_add_same_rule_updates_reason() -> None:
    rules, new = add_rule((), Rule("a", "x", "uno", DAY))
    rules, new = add_rule(rules, Rule("a", "x/", "dos", DAY))
    assert not new and rules == (Rule("a", "x", "dos", DAY),)


def test_remove_unknown_rule_is_an_error(tmp_path: Path) -> None:
    with pytest.raises(ExclusionError):
        remove_rule((), "a", "x")
    assert _run(tmp_path, "remove", "a", "x") == 2


@pytest.mark.parametrize(
    ("origin", "pattern", "reason"),
    [
        ("", "x", "r"),
        ("a", "", "r"),
        ("a", ".", "r"),
        ("a", "../fuera", "r"),
        ("a", "/abs", "r"),
        ("a", "C:/abs", "r"),
        ("a", "x", " "),
    ],
)
def test_add_rejects_invalid_rules(tmp_path: Path, origin: str, pattern: str, reason: str) -> None:
    assert _run(tmp_path, "add", origin, pattern, "--reason", reason) == 2
    assert not (tmp_path / FILE).exists()


def test_invalid_file_is_reported(tmp_path: Path) -> None:
    (tmp_path / FILE).parent.mkdir(parents=True)
    (tmp_path / FILE).write_text('[[excluir]]\norigen = "a"\npatron = "x"\n', encoding="utf-8")
    with pytest.raises(ExclusionError, match="motivo"):
        load_rules(tmp_path)
    assert _run(tmp_path, "check") == 2


def test_duplicate_rules_in_file_are_an_error(tmp_path: Path) -> None:
    rule = Rule("a", "x", "r", DAY)
    (tmp_path / FILE).parent.mkdir(parents=True)
    (tmp_path / FILE).write_text(render((rule, rule)), encoding="utf-8")
    with pytest.raises(ExclusionError, match="repetida"):
        load_rules(tmp_path)


def test_missing_file_means_no_exclusions(tmp_path: Path) -> None:
    assert load_rules(tmp_path) == ()
    assert _run(tmp_path, "check") == 0


# --- snapshot_sources: no copia lo excluido y da de baja lo que ya estaba ---


def test_snapshot_sync_skips_and_retires_excluded_files(tmp_path: Path) -> None:
    src, dest = tmp_path / "bbdd", tmp_path / "VG"
    for rel in ("tables/mvg_exp.md", "tables/fase2_tmp.md", "index.md"):
        (src / rel).parent.mkdir(parents=True, exist_ok=True)
        (src / rel).write_text(rel, encoding="utf-8")
    snapshot_sources.main(["--root", str(dest), "add", "bd", str(src)])
    assert snapshot_sources.main(["--root", str(dest), "sync", "--date", DAY]) == 1
    assert (dest / "_staging" / "bd" / "tables" / "fase2_tmp.md").is_file()
    _add(dest, "bd", "tables/fase2_*")
    assert snapshot_sources.main(["--root", str(dest), "sync", "--date", DAY]) == 1
    assert not (dest / "_staging" / "bd" / "tables" / "fase2_tmp.md").exists()
    manifest = snapshot_sources.read_manifest(dest / ".ai" / "sources.json")
    assert sorted(manifest["fuentes"]["bd"]["ficheros"]) == ["index.md", "tables/mvg_exp.md"]
    assert snapshot_sources.main(["--root", str(dest), "sync", "--date", DAY]) == 0


def test_snapshot_sync_with_invalid_exclusions_fails_that_origin(tmp_path: Path) -> None:
    src, dest = tmp_path / "doc.docx", tmp_path / "VG"
    src.write_text("x", encoding="utf-8")
    snapshot_sources.main(["--root", str(dest), "add", "doc", str(src)])
    (dest / FILE).write_text("no es toml [", encoding="utf-8")
    assert snapshot_sources.main(["--root", str(dest), "sync"]) == 2


# --- doc_trace: baseline y changes ignoran lo excluido ---


def _git(repo: Path, *args: str) -> None:
    cmd = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", *args]
    subprocess.run(cmd, check=True, capture_output=True)


def _repo(tmp_path: Path) -> Path:
    repo = tmp_path / "kuniv"
    for rel in ("src/eval/A.java", "src/fase2/B.java"):
        (repo / rel).parent.mkdir(parents=True, exist_ok=True)
        (repo / rel).write_text("a\n", encoding="utf-8")
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "remote", "add", "origin", "https://oauth2:secreto@gitlab.example.com/g/kuniv.git")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "init")
    return repo


def test_doc_trace_ignores_excluded_paths(tmp_path: Path) -> None:
    repo, dest = _repo(tmp_path), tmp_path / "dest"
    (dest / "docs").mkdir(parents=True)
    _add(dest, "kuniv", "src/fase2")
    (repo / "src" / "fase2" / "B.java").write_text("cambio\n", encoding="utf-8")
    base = ["--root", str(dest), "baseline", "--origin", str(repo)]
    assert doc_trace.main(base) == 0
    state = doc_trace.read_state(dest / ".ai" / "doc_state.json")["origenes"]["kuniv"]
    assert state["sucio"] is False  # el cambio está en una ruta excluida
    assert state["url"] == "https://gitlab.example.com/g/kuniv.git"  # sin credenciales
    changes = ["--root", str(dest), "changes", "--origin", str(repo)]
    assert doc_trace.main(changes) == 0
    (repo / "src" / "eval" / "A.java").write_text("cambio\n", encoding="utf-8")
    assert doc_trace.main(changes) == 1


def test_doc_trace_with_invalid_exclusions_exit_2(tmp_path: Path) -> None:
    repo, dest = _repo(tmp_path), tmp_path / "dest"
    (dest / FILE).parent.mkdir(parents=True)
    (dest / FILE).write_text("[[excluir]]\n", encoding="utf-8")
    assert doc_trace.main(["--root", str(dest), "baseline", "--origin", str(repo)]) == 2


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://user:tok@gitlab.x/g/p.git", "https://gitlab.x/g/p.git"),
        ("http://gitlab.x/g/p.git", "http://gitlab.x/g/p.git"),
        ("git@gitlab.x:g/p.git", "git@gitlab.x:g/p.git"),
    ],
)
def test_public_url_strips_credentials(url: str, expected: str) -> None:
    assert doc_trace.public_url(url) == expected


# --- db_trace: los objetos excluidos no se importan ---


def test_db_select_skips_excluded_objects(tmp_path: Path) -> None:
    from tests.test_db_trace import _export  # noqa: PLC0415  (fixture de exportación)

    exp, root = _export(tmp_path), tmp_path / "VG"
    _add(root, "bd_calidad", "mod_hijo")  # sin distinguir mayúsculas
    args = ["select", "--export", str(exp), "--root", str(root), "--name", "bd_calidad"]
    assert db_trace.main([*args, "--env", "Calidad", "--include", "MOD_*"]) == 1
    assert (root / "docs/bd/tables/mod-exp.md").is_file()
    assert not (root / "docs/bd/tables/mod-hijo.md").exists()
