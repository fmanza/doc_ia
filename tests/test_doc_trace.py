"""Tests para scripts/doc_trace.py — trazabilidad determinista docs ↔ código."""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from unittest.mock import patch

import pytest
from scripts import doc_trace
from scripts.doc_trace import (
    OriginBaseline,
    build_llms_txt,
    build_matrix,
    changed_files,
    check_drift,
    collect_criteria,
    collect_test_ids,
    fingerprint,
    main,
    read_page_meta,
    stamp_page,
    write_baseline,
)


def _repo(tmp_path: Path) -> Path:
    (tmp_path / "docs").mkdir(parents=True)
    (tmp_path / "src").mkdir()
    (tmp_path / "src" / "mod.py").write_text("x = 1\n", encoding="utf-8")
    return tmp_path


def _page(repo: Path, frontmatter: str, name: str = "page.md") -> Path:
    page = repo / "docs" / name
    page.write_text(f"---\n{frontmatter}\n---\n# Título\n\nCuerpo.\n", encoding="utf-8")
    return page


# --- fingerprint ---


def test_fingerprint_ignores_line_endings(tmp_path: Path) -> None:
    lf = tmp_path / "lf.py"
    crlf = tmp_path / "crlf.py"
    lf.write_bytes(b"a = 1\nb = 2\n")
    crlf.write_bytes(b"a = 1\r\nb = 2\r\n")
    assert fingerprint(lf) == fingerprint(crlf)
    assert len(fingerprint(lf)) == 12


def test_fingerprint_markdown_ignores_frontmatter(tmp_path: Path) -> None:
    plain = tmp_path / "a.md"
    stamped = tmp_path / "b.md"
    plain.write_text("# Página\n", encoding="utf-8")
    stamped.write_text('---\narquetipo: "1"\n---\n# Página\n', encoding="utf-8")
    assert fingerprint(plain) == fingerprint(stamped)


# --- read_page_meta ---


def test_read_page_meta_without_frontmatter(tmp_path: Path) -> None:
    page = tmp_path / "p.md"
    page.write_text("# Sin frontmatter\n", encoding="utf-8")
    assert read_page_meta(page) is None


def test_read_page_meta_without_sources(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    assert read_page_meta(_page(repo, 'title: "x"')) is None


def test_read_page_meta_parses_fields(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    page = _page(repo, 'arquetipo: "2"\nfuentes:\n  src/mod.py: abc123\nrevisado: 2026-10-28')
    meta = read_page_meta(page)
    assert meta is not None
    assert meta.archetype == "2"
    assert meta.sources == {"src/mod.py": "abc123"}
    assert meta.reviewed == "2026-10-28"


# --- stamp_page + check_drift ---


def test_stamp_then_no_drift(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    page = repo / "docs" / "page.md"
    page.write_text("# Título\n\nCuerpo.\n", encoding="utf-8")
    stamp_page(page, repo, sources=["src/mod.py"], archetype="2", reviewed="2026-10-28")
    text = page.read_text(encoding="utf-8")
    assert text.startswith('---\narquetipo: "2"\nfuentes:\n  src/mod.py: ')
    assert text.endswith("# Título\n\nCuerpo.\n")
    assert check_drift(repo / "docs", repo) == []


def test_stamp_preserves_existing_sources_and_archetype(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    page = _page(repo, 'arquetipo: "1"\nfuentes:\n  src/mod.py: old\nrevisado: 2020-01-01')
    meta = stamp_page(page, repo, reviewed="2026-10-28")
    assert meta.archetype == "1"
    assert meta.sources == {"src/mod.py": fingerprint(repo / "src" / "mod.py")}


def test_drift_detects_stale_source(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    page = repo / "docs" / "page.md"
    page.write_text("# T\n", encoding="utf-8")
    stamp_page(page, repo, sources=["src/mod.py"], reviewed="2026-10-28")
    (repo / "src" / "mod.py").write_text("x = 2\n", encoding="utf-8")
    findings = check_drift(repo / "docs", repo)
    assert [(f.source, f.status) for f in findings] == [("src/mod.py", "stale")]


def test_drift_detects_missing_source(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    _page(repo, 'arquetipo: "2"\nfuentes:\n  src/gone.py: abc\nrevisado: 2026-10-28')
    findings = check_drift(repo / "docs", repo)
    assert [f.status for f in findings] == ["missing"]


def test_drift_never_reads_outside_repo(tmp_path: Path) -> None:
    repo = _repo(tmp_path / "repo")
    (tmp_path / "secret.txt").write_text("token\n", encoding="utf-8")
    _page(repo, 'arquetipo: "2"\nfuentes:\n  ../secret.txt: abc\nrevisado: 2026-10-28')
    findings = check_drift(repo / "docs", repo)
    assert [f.status for f in findings] == ["outside_repo"]


def test_stamp_rejects_source_outside_repo(tmp_path: Path) -> None:
    repo = _repo(tmp_path / "repo")
    (tmp_path / "secret.txt").write_text("token\n", encoding="utf-8")
    page = repo / "docs" / "page.md"
    page.write_text("# T\n", encoding="utf-8")
    with pytest.raises(ValueError, match="fuera del repositorio"):
        stamp_page(page, repo, sources=["../secret.txt"])


def test_stamp_requires_sources(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    page = repo / "docs" / "page.md"
    page.write_text("# T\n", encoding="utf-8")
    with pytest.raises(ValueError, match="sin fuentes"):
        stamp_page(page, repo)


# --- matrix ---


def _functional(repo: Path) -> None:
    fdir = repo / "docs" / "functional"
    fdir.mkdir(parents=True)
    (fdir / "a.md").write_text(
        "## 7. Criterios de Aceptación\n\n"
        "| ID | Dado | Cuando | Entonces | Test |\n|---|---|---|---|---|\n"
        "| AC-01 | x | y | z | `tests/test_a.py::test_ok` |\n"
        "| AC-02 | x | y | z | Sin test |\n"
        "| AC-03 | x | y | z | `tests/test_a.py::test_ghost` |\n",
        encoding="utf-8",
    )
    tdir = repo / "tests"
    tdir.mkdir()
    (tdir / "test_a.py").write_text(
        "def test_ok():\n    pass\n\n\ndef test_uncited():\n    pass\n\n\n"
        "class TestGroup:\n    def test_method(self):\n        pass\n",
        encoding="utf-8",
    )


def test_collect_test_ids_includes_class_methods(tmp_path: Path) -> None:
    _functional(tmp_path)
    ids = collect_test_ids(tmp_path / "tests", tmp_path)
    assert ids == {
        "tests/test_a.py::test_ok",
        "tests/test_a.py::test_uncited",
        "tests/test_a.py::TestGroup::test_method",
    }


def test_matrix_reports_unknown_and_uncited(tmp_path: Path) -> None:
    _functional(tmp_path)
    criteria = collect_criteria(tmp_path / "docs" / "functional")
    assert [c.criterion for c in criteria] == ["AC-01", "AC-02", "AC-03"]
    report, unknown = build_matrix(
        criteria, collect_test_ids(tmp_path / "tests", tmp_path), tmp_path
    )
    assert unknown == ["tests/test_a.py::test_ghost"]
    assert "**Total**: 2/3 criterios con test." in report
    assert "`tests/test_a.py::test_uncited`" in report


def test_main_matrix_exit_code_on_unknown_test(tmp_path: Path) -> None:
    _functional(tmp_path)
    code = main(
        [
            "--root",
            str(tmp_path),
            "matrix",
            "--docs",
            str(tmp_path / "docs"),
            "--tests",
            str(tmp_path / "tests"),
        ]
    )
    assert code == 1


# --- llms ---


MKDOCS_YML = """site_name: Demo
site_description: Sitio de prueba
site_url: https://example.org/demo/
markdown_extensions:
  - pymdownx.superfences:
      custom_fences:
        - name: mermaid
          format: !!python/name:pymdownx.superfences.fence_code_format
nav:
  - Inicio: index.md
  - Funcional:
      - Mapa: functional/index.md
      - Área:
          - Módulo: functional/mod.md
  - Externo: https://example.org/
"""


def test_build_llms_txt_tolerates_python_tags(tmp_path: Path) -> None:
    cfg = tmp_path / "mkdocs.yml"
    cfg.write_text(MKDOCS_YML, encoding="utf-8")
    content = build_llms_txt(cfg)
    assert content.startswith("# Demo\n\n> Sitio de prueba\n")
    assert "- [Inicio](https://example.org/demo/)" in content
    assert "- [Mapa](https://example.org/demo/functional/)" in content
    assert "- [Área › Módulo](https://example.org/demo/functional/mod/)" in content
    assert "Externo" not in content


def test_main_llms_check_detects_outdated(tmp_path: Path) -> None:
    cfg = tmp_path / "mkdocs.yml"
    cfg.write_text(MKDOCS_YML, encoding="utf-8")
    out = tmp_path / "llms.txt"
    assert main(["llms", "--config", str(cfg), "--output", str(out), "--check"]) == 1
    assert main(["llms", "--config", str(cfg), "--output", str(out)]) == 0
    assert main(["llms", "--config", str(cfg), "--output", str(out), "--check"]) == 0


def test_main_llms_defaults_follow_root(tmp_path: Path) -> None:
    # Destino externo: sin --config ni --output, lee <root>/mkdocs.yml y escribe en su docs_dir.
    dest = tmp_path / "dest"
    (dest / "manual").mkdir(parents=True)
    (dest / "mkdocs.yml").write_text("docs_dir: manual\n" + MKDOCS_YML, encoding="utf-8")
    assert main(["--root", str(dest), "llms"]) == 0
    out = dest / "manual" / "llms.txt"
    assert out.read_text(encoding="utf-8").startswith("# Demo\n")
    assert main(["--root", str(dest), "llms", "--check"]) == 0


def test_main_llms_without_nav_returns_error(tmp_path: Path) -> None:
    cfg = tmp_path / "mkdocs.yml"
    cfg.write_text("site_name: Demo\n", encoding="utf-8")
    assert main(["llms", "--config", str(cfg), "--output", str(tmp_path / "llms.txt")]) == 1


def test_main_stamp_missing_page_returns_error(tmp_path: Path) -> None:
    repo = _repo(tmp_path)
    missing = repo / "docs" / "no_existe.md"
    assert main(["--root", str(repo), "stamp", str(missing), "--source", "src/mod.py"]) == 1


def test_main_requires_subcommand() -> None:
    with pytest.raises(SystemExit) as exc:
        main([])
    assert exc.value.code == 2


# --- modo incremental: baseline + changes (repositorios git reales en tmp_path, sin red) ---


def _git(repo: Path, *args: str) -> str:
    cmd = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", *args]
    return subprocess.run(cmd, check=True, capture_output=True, text=True).stdout.strip()


def _origin(tmp_path: Path, name: str = "mi_api") -> Path:
    origin = tmp_path / name
    (origin / "src").mkdir(parents=True)
    (origin / "src" / "mod.py").write_text("def f():\n    return 1\n", encoding="utf-8")
    (origin / "src" / "old.py").write_text("x = 1\n", encoding="utf-8")
    _git(origin, "init", "-q", "-b", "main")
    _git(origin, "config", "core.autocrlf", "false")
    _git(origin, "add", "-A")
    _git(origin, "commit", "-q", "-m", "init")
    return origin


def _evidence(*cites: str) -> str:
    rows = "".join(f"    | `{c}` | ✅ |\n" for c in cites)
    return f'\n??? note "Evidencia"\n\n    | Elemento | Confianza |\n    |---|---|\n{rows}'


def _dest(tmp_path: Path) -> Path:
    dest = tmp_path / "dest"
    for folder in ("api", "examples", "functional", "guides"):
        (dest / "docs" / folder).mkdir(parents=True)
    docs = dest / "docs"
    (docs / "api" / "mod.md").write_text(
        "# mod\n\nVer [ejemplo](../examples/mod.md).\n" + _evidence("src/mod.py::f"),
        encoding="utf-8",
    )
    (docs / "examples" / "mod.md").write_text("# Ejemplo\n", encoding="utf-8")
    (docs / "functional" / "old.md").write_text(_evidence("src/old.py::x"), encoding="utf-8")
    (docs / "functional" / "otro.md").write_text(_evidence("lib/src/mod.py"), encoding="utf-8")
    (docs / "guides" / "nota.md").write_text("Se apoya en `src/mod.py`.\n", encoding="utf-8")
    return dest


def _origins_state(dest: Path) -> dict[str, dict[str, object]]:
    data = json.loads((dest / ".ai" / "doc_state.json").read_text(encoding="utf-8"))
    origins: dict[str, dict[str, object]] = data["origenes"]
    return origins


def _baseline(dest: Path, origin: Path, *extra: str) -> int:
    return main(["--root", str(dest), "baseline", "--origin", str(origin), *extra])


def _changes(dest: Path, origin: Path, *extra: str) -> int:
    return main(["--root", str(dest), "changes", "--origin", str(origin), *extra])


def test_baseline_records_clean_head(tmp_path: Path) -> None:
    origin, dest = _origin(tmp_path), _dest(tmp_path)
    assert _baseline(dest, origin) == 0
    data = json.loads((dest / ".ai" / "doc_state.json").read_text(encoding="utf-8"))
    assert data["doc_ia"] == doc_trace._doc_ia_version()
    entry = _origins_state(dest)["mi_api"]
    assert entry["commit"] == _git(origin, "rev-parse", "HEAD")
    assert (entry["rama"], entry["sucio"]) == ("main", False)


def test_changes_without_changes_exit_0(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    origin, dest = _origin(tmp_path), _dest(tmp_path)
    _baseline(dest, origin)
    assert _changes(dest, origin) == 0
    assert "Sin cambios" in capsys.readouterr().out


def test_changes_maps_files_to_citing_pages_and_examples(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Modificado (pendiente), alta sin seguimiento con ñ y renombrado confirmado."""
    origin, dest = _origin(tmp_path), _dest(tmp_path)
    _baseline(dest, origin)
    _git(origin, "mv", "src/old.py", "src/renamed.py")
    _git(origin, "commit", "-q", "-m", "rename")
    (origin / "src" / "mod.py").write_text("def f():\n    return 2\n", encoding="utf-8")
    (origin / "src" / "año.py").write_text("y = 1\n", encoding="utf-8")
    capsys.readouterr()
    assert _changes(dest, origin) == 1
    out = capsys.readouterr().out
    assert "| M | `src/mod.py` | `docs/api/mod.md` | `docs/guides/nota.md` |" in out
    assert "| R | `src/old.py → src/renamed.py` | `docs/functional/old.md` | — |" in out
    assert "| A | `src/año.py` | *Sin página* | — |" in out
    assert "## Páginas a revisar (2)" in out  # la mención en una guía no obliga a revisarla
    assert "- `docs/examples/mod.md`" in out
    assert "otro.md" not in out  # `lib/src/mod.py` no es una cita de `src/mod.py`


def test_changes_matches_prefixed_citations_of_multi_origin(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    origin, dest = _origin(tmp_path), _dest(tmp_path)
    (dest / "docs" / "api" / "mod.md").write_text(
        _evidence("api_core/src/mod.py::f"), encoding="utf-8"
    )
    _baseline(dest, origin, "--name", "api_core")
    (origin / "src" / "mod.py").write_text("changed\n", encoding="utf-8")
    capsys.readouterr()
    assert _changes(dest, origin, "--name", "api_core") == 1
    assert "| M | `src/mod.py` | `docs/api/mod.md` |" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("entry", "version", "reason"),
    [
        (None, None, "sin baseline"),
        ({"commit": None}, None, "no estaba bajo git"),
        ({"commit": "f" * 40}, None, "no está en el historial"),
        ({"commit": "HEAD"}, "0.0.1", "doc_ia 0.0.1"),
    ],
)
def test_changes_falls_back_to_full_mode_exit_3(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
    entry: dict[str, object] | None,
    version: str | None,
    reason: str,
) -> None:
    origin, dest = _origin(tmp_path), _dest(tmp_path)
    if entry is not None:
        state = {"doc_ia": version or doc_trace._doc_ia_version(), "origenes": {"mi_api": entry}}
        (dest / ".ai").mkdir()
        (dest / ".ai" / "doc_state.json").write_text(json.dumps(state), encoding="utf-8")
    assert _changes(dest, origin) == 3
    captured = capsys.readouterr()
    assert "Modo completo" in captured.out
    assert reason in captured.err


def test_baseline_without_git_then_changes_is_full_mode(tmp_path: Path) -> None:
    origin, dest = tmp_path / "sin_git", _dest(tmp_path)
    origin.mkdir()
    with patch.object(doc_trace, "_git", return_value=None):
        assert _baseline(dest, origin) == 0
    assert _origins_state(dest)["sin_git"]["commit"] is None
    assert _changes(dest, origin) == 3


def test_destination_inside_origin_ignores_its_own_artifacts(tmp_path: Path) -> None:
    """Origen = destino: docs/, .ai/, mkdocs.yml y VER_DOCUMENTACION.md no son cambios."""
    origin = _origin(tmp_path)
    (origin / "docs").mkdir()
    (origin / "docs" / "mod.md").write_text("`src/mod.py::f`\n", encoding="utf-8")
    (origin / "mkdocs.yml").write_text("site_name: x\n", encoding="utf-8")
    _git(origin, "add", "-A")
    _git(origin, "commit", "-q", "-m", "docs")
    (origin / "docs" / "mod.md").write_text("`src/mod.py::f` editado\n", encoding="utf-8")
    (origin / "VER_DOCUMENTACION.md").write_text("# Ver\n", encoding="utf-8")
    assert _baseline(origin, origin) == 0
    assert _origins_state(origin)["mi_api"]["sucio"] is False
    _git(origin, "add", "-A")
    _git(origin, "commit", "-q", "-m", "cierre de documentación")
    assert _changes(origin, origin) == 0
    (origin / "src" / "mod.py").write_text("changed\n", encoding="utf-8")
    assert _changes(origin, origin) == 1


def test_origin_in_subfolder_of_repository_uses_origin_relative_paths(tmp_path: Path) -> None:
    repo = tmp_path / "mono"
    origin = repo / "backend"
    (origin / "src").mkdir(parents=True)
    (origin / "src" / "mod.py").write_text("a\n", encoding="utf-8")
    (repo / "frontend.js").write_text("b\n", encoding="utf-8")
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "init")
    (origin / "src" / "mod.py").write_text("changed\n", encoding="utf-8")
    (repo / "frontend.js").write_text("changed\n", encoding="utf-8")
    changes = changed_files(origin, "HEAD")
    assert [(c.kind, c.path) for c in changes or []] == [("M", "src/mod.py")]


def test_write_baseline_keeps_other_origins(tmp_path: Path) -> None:
    state = tmp_path / ".ai" / "doc_state.json"
    write_baseline(state, "a", OriginBaseline("1" * 40, "main", False, "2026-10-29"))
    write_baseline(state, "b", OriginBaseline("2" * 40, "dev", True, "2026-10-30"))
    data = json.loads(state.read_text(encoding="utf-8"))
    assert list(data["origenes"]) == ["a", "b"]
    assert data["origenes"]["b"] == {
        "commit": "2" * 40,
        "rama": "dev",
        "sucio": True,
        "fecha": "2026-10-30",
    }


# --- decisions (Arquetipo 13) ---

_LINK = "../decisiones/rgpd_decisiones.md#cob-rgpd-001"


def _card(cid: str = "COB-RGPD-001", detected: str = "🔍", **human: str) -> str:
    fields = {
        "Página": "[Trazabilidad](../normativa/rgpd_traceability.md)",
        "Estado detectado": detected,
        "Evidencia": "`src/rat.py::Rat`",
        "Decisión": human.get("decision", "Pendiente"),
        "Contexto aportado": human.get("context", "—"),
        "Responsable": human.get("owner", "—"),
        "Fecha": human.get("date", "—"),
        "Estado resultante": human.get("result", "—"),
    }
    rows = "\n".join(f"| {k} | {v} |" for k, v in fields.items())
    heading = f"### {cid} — Registro de actividades {{ #{cid.lower()} }}"
    return f"{heading}\n\n| Campo | Valor |\n|---|---|\n{rows}\n"


def _decisions_repo(tmp_path: Path, cards: str, page_rows: str, register: str = "rgpd") -> Path:
    docs = tmp_path / "docs"
    (docs / "decisiones").mkdir(parents=True)
    (docs / "normativa").mkdir()
    (docs / "decisiones" / f"{register}_decisiones.md").write_text(
        f"# Registro de Decisiones de Cobertura — RGPD\n\n## 3. Decisiones\n\n{cards}\n"
        "## 4. Historial de revisiones\n\n| Fecha | Revisión |\n|---|---|\n",
        encoding="utf-8",
    )
    (docs / "normativa" / "rgpd_traceability.md").write_text(
        "# Trazabilidad\n\n| ID | Artículo | Cobertura |\n|---|---|---|\n" + page_rows,
        encoding="utf-8",
    )
    return tmp_path


def _kinds(root: Path) -> list[str]:
    docs = root / "docs"
    return [f.kind for f in doc_trace.check_decisions(docs, docs / "decisiones").findings]


_DECIDED = {
    "decision": "Aportar evidencia",
    "context": "Configuración revisada en BD de producción",
    "owner": "DPO",
    "date": "2026-11-04",
    "result": "✅",
}


def test_decisions_without_registers_is_clean(tmp_path: Path) -> None:
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "index.md").write_text("# Inicio\n", encoding="utf-8")
    assert main(["--root", str(tmp_path), "decisions"]) == 0


def test_pending_card_is_not_a_finding(tmp_path: Path) -> None:
    root = _decisions_repo(tmp_path, _card(), f"| [COB-RGPD-001]({_LINK}) | Art. 30 | 🔍 |\n")
    docs = root / "docs"
    report = doc_trace.check_decisions(docs, docs / "decisiones")
    assert report.findings == ()
    assert [e.cid for e in report.entries if e.pending] == ["COB-RGPD-001"]


def test_decided_and_reflected_is_clean(tmp_path: Path) -> None:
    root = _decisions_repo(
        tmp_path, _card(**_DECIDED), f"| [COB-RGPD-001]({_LINK}) | Art. 30 | 🔍 → ✅ |\n"
    )
    assert _kinds(root) == []


def test_decided_but_page_keeps_old_symbol_is_unreflected(tmp_path: Path) -> None:
    root = _decisions_repo(
        tmp_path, _card(**_DECIDED), f"| [COB-RGPD-001]({_LINK}) | Art. 30 | 🔍 |\n"
    )
    assert _kinds(root) == ["unreflected"]


def test_decided_without_link_to_card_is_unreflected(tmp_path: Path) -> None:
    root = _decisions_repo(tmp_path, _card(**_DECIDED), "| COB-RGPD-001 | Art. 30 | ✅ |\n")
    assert _kinds(root) == ["unreflected"]


def test_decided_without_owner_or_date_is_incomplete(tmp_path: Path) -> None:
    human = {**_DECIDED, "owner": "—", "date": "—"}
    root = _decisions_repo(tmp_path, _card(**human), f"| [COB-RGPD-001]({_LINK}) | | 🔍 |\n")
    assert _kinds(root) == ["incomplete"]


def test_decision_not_allowed_for_state_is_invalid(tmp_path: Path) -> None:
    human = {**_DECIDED, "decision": "Confirmar"}
    root = _decisions_repo(tmp_path, _card(**human), f"| [COB-RGPD-001]({_LINK}) | | ✅ |\n")
    assert _kinds(root) == ["invalid"]


def test_bad_date_and_scope_are_invalid(tmp_path: Path) -> None:
    human = {**_DECIDED, "date": "04/11/2026"}
    root = _decisions_repo(
        tmp_path,
        _card(cid="COB-LEY39-001", **human),
        "| [COB-LEY39-001](../decisiones/rgpd_decisiones.md#cob-ley39-001) | | ✅ |\n",
    )
    assert _kinds(root) == ["invalid", "invalid"]


def test_not_applicable_must_match_and_be_written_in_page(tmp_path: Path) -> None:
    human = {**_DECIDED, "decision": "No aplica", "result": "No aplica"}
    clean = _decisions_repo(
        tmp_path / "a", _card(**human), f"| [COB-RGPD-001]({_LINK}) | Art. 30 | No aplica |\n"
    )
    assert _kinds(clean) == []
    wrong = _decisions_repo(
        tmp_path / "b", _card(**{**human, "result": "✅"}), f"| [COB-RGPD-001]({_LINK}) | | ✅ |\n"
    )
    assert _kinds(wrong) == ["invalid"]


def test_duplicate_orphan_entry_and_orphan_ref(tmp_path: Path) -> None:
    cards = _card() + "\n" + _card() + "\n" + _card(cid="COB-RGPD-002")
    root = _decisions_repo(
        tmp_path, cards, f"| [COB-RGPD-001]({_LINK}) | | 🔍 |\n| COB-RGPD-003 | | ❌ |\n"
    )
    assert sorted(_kinds(root)) == ["duplicate", "orphan_entry", "orphan_ref"]


def test_pending_card_with_different_page_symbol_is_mismatch(tmp_path: Path) -> None:
    root = _decisions_repo(tmp_path, _card(detected="⚠️"), f"| [COB-RGPD-001]({_LINK}) | | ❌ |\n")
    assert _kinds(root) == ["mismatch"]


def test_ids_in_code_are_ignored_and_admonition_rows_are_read(tmp_path: Path) -> None:
    root = _decisions_repo(tmp_path, _card(**_DECIDED), "")
    page = root / "docs" / "functional.md"
    page.write_text(
        "# Página\n\nFormato: `COB-RGPD-999`.\n\n```markdown\n| COB-RGPD-998 | | ❌ |\n```\n\n"
        '??? note "Evidencia"\n\n    | Elemento | Fuente | Confianza |\n    |---|---|---|\n'
        "    | [COB-RGPD-001](decisiones/rgpd_decisiones.md#cob-rgpd-001) · AC-01 | `x` | ✅ |\n",
        encoding="utf-8",
    )
    assert _kinds(root) == []


def test_warning_symbol_without_variation_selector(tmp_path: Path) -> None:
    human = {**_DECIDED, "decision": "Aceptar riesgo", "result": "⚠️"}
    root = _decisions_repo(
        tmp_path, _card(detected="⚠", **human), f"| [COB-RGPD-001]({_LINK}) | | ⚠ |\n"
    )
    assert _kinds(root) == []


def test_main_decisions_exit_1_and_writes_report(tmp_path: Path) -> None:
    root = _decisions_repo(tmp_path, _card(**_DECIDED), f"| [COB-RGPD-001]({_LINK}) | | 🔍 |\n")
    output = tmp_path / "dist" / "decisions.md"
    assert main(["--root", str(root), "decisions", "--output", str(output)]) == 1
    report = output.read_text(encoding="utf-8")
    assert "| unreflected | `COB-RGPD-001` |" in report
    assert "## Pendientes de decisión (0)" in report


def test_drift_ignores_unsealed_page(tmp_path: Path) -> None:
    """AC-14: una página sin frontmatter de trazabilidad no produce hallazgos de drift."""
    repo = _repo(tmp_path)
    (repo / "docs" / "libre.md").write_text(
        "# Sin sellar\n\nCita `src/mod.py`.\n", encoding="utf-8"
    )
    _page(repo, 'arquetipo: "2"\nrevisado: 2026-10-28', name="sin_fuentes.md")
    assert check_drift(repo / "docs", repo) == []


# --- Valores por defecto relativos a --root (destino externo) ---


def test_main_drift_defaults_follow_root(tmp_path: Path) -> None:
    """Sin --docs, `drift` lee <root>/docs del destino, no el docs/ de doc_ia."""
    dest = _repo(tmp_path / "dest")
    page = _page(dest, 'arquetipo: "2"\nfuentes:\n  src/mod.py: x\nrevisado: 2026-11-04')
    stamp_page(page, dest)
    assert main(["--root", str(dest), "drift"]) == 0
    (dest / "src" / "mod.py").write_text("x = 2\n", encoding="utf-8")
    assert main(["--root", str(dest), "drift"]) == 1


def test_main_matrix_defaults_follow_root(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """Sin --docs ni --tests, `matrix` cruza <root>/docs/functional con <root>/tests."""
    dest = tmp_path / "dest"
    _functional(dest)
    assert main(["--root", str(dest), "matrix"]) == 1  # AC-03 cita un test inexistente
    out = capsys.readouterr().out
    assert "`docs/functional/a.md` | 3 | 2 | 2 |" in out


# --- Registros de decisiones sellados en el frontmatter (``decisiones:``) ---

_REG_LINK = "[COB-RGPD-001](../decisiones/rgpd_decisiones.md#cob-rgpd-001)"


def _register_repo(tmp_path: Path, frontmatter: str = "") -> tuple[Path, Path, Path]:
    """(raíz, página que enlaza el registro, registro)."""
    root = _repo(tmp_path)
    (root / "docs" / "decisiones").mkdir()
    (root / "docs" / "normativa").mkdir()
    register = root / "docs" / "decisiones" / "rgpd_decisiones.md"
    register.write_text(_card(), encoding="utf-8")
    page = root / "docs" / "normativa" / "rgpd.md"
    head = f"---\n{frontmatter}\n---\n" if frontmatter else ""
    page.write_text(
        f"{head}# RGPD\n\n| ID | Art. | Cobertura |\n|---|---|---|\n| {_REG_LINK} | 30 | 🔍 |\n",
        encoding="utf-8",
    )
    return root, page, register


def test_stamp_seals_linked_register_and_drift_detects_its_edit(tmp_path: Path) -> None:
    root, page, register = _register_repo(
        tmp_path, 'arquetipo: "8"\nfuentes:\n  src/mod.py: x\nrevisado: 2026-11-04'
    )
    meta = stamp_page(page, root)
    assert list(meta.registers) == ["../decisiones/rgpd_decisiones.md"]
    assert list(meta.sources) == ["src/mod.py"]
    assert check_drift(root / "docs", root) == []
    register.write_text(_card(**_DECIDED), encoding="utf-8")
    findings = check_drift(root / "docs", root)
    assert [(f.source, f.status) for f in findings] == [
        ("../decisiones/rgpd_decisiones.md", "stale")
    ]


def test_drift_reports_unsealed_register_link(tmp_path: Path) -> None:
    root, page, _ = _register_repo(tmp_path)
    findings = check_drift(root / "docs", root)
    assert [(f.page, f.status) for f in findings] == [(page, "unsealed")]


def test_stamp_page_that_only_links_registers(tmp_path: Path) -> None:
    root, page, _ = _register_repo(tmp_path)
    meta = stamp_page(page, root, archetype="8")
    assert meta.sources == {} and len(meta.registers) == 1
    assert "fuentes:" not in page.read_text(encoding="utf-8")
    assert read_page_meta(page) is not None
    assert check_drift(root / "docs", root) == []


def test_stamp_keeps_unmanaged_keys_and_archetype(tmp_path: Path) -> None:
    """Un registro (`ambito`) u otra página con claves propias no las pierde al sellarse."""
    root, page, _ = _register_repo(
        tmp_path, 'arquetipo: "13"\nambito: WEB\ntags:\n  - manual\n  - pre'
    )
    meta = stamp_page(page, root)
    text = page.read_text(encoding="utf-8")
    assert meta.archetype == "13"
    assert text.startswith('---\narquetipo: "13"\nambito: WEB\ntags:\n  - manual\n  - pre\n')
    assert "decisiones:\n  ../decisiones/rgpd_decisiones.md:" in text
    stamp_page(page, root)  # idempotente: no duplica las claves
    assert page.read_text(encoding="utf-8").count("ambito: WEB") == 1
    assert check_drift(root / "docs", root) == []


def test_drift_seals_registers_of_external_destination(tmp_path: Path) -> None:
    """Destino en otro repositorio: el registro se resuelve desde la página, no desde --root."""
    origin = _repo(tmp_path / "origen")
    _, page, register = _register_repo(
        tmp_path / "destino", 'arquetipo: "8"\nfuentes:\n  src/mod.py: x\nrevisado: 2026-11-04'
    )
    stamp_page(page, origin)
    docs = tmp_path / "destino" / "docs"
    assert check_drift(docs, origin) == []
    register.write_text("cambio\n", encoding="utf-8")
    assert [f.status for f in check_drift(docs, origin)] == ["stale"]


def test_register_links_inside_code_are_not_sealed(tmp_path: Path) -> None:
    root = _repo(tmp_path)
    page = root / "docs" / "ejemplo.md"
    page.write_text(f"# Ejemplo\n\n```markdown\n| {_REG_LINK} | 🔍 |\n```\n", encoding="utf-8")
    assert doc_trace.linked_registers(page) == []
    assert check_drift(root / "docs", root) == []


# --- alcance transversal (--path) ---


def _transversal_repo(tmp_path: Path) -> Path:
    """Repositorio con un módulo funcional (vg) repartido entre dos módulos de build."""
    repo = tmp_path / "producto"
    for rel in ("gui/vg/Pantalla.java", "service/vg/Servicio.java", "service/otro/X.java"):
        (repo / rel).parent.mkdir(parents=True, exist_ok=True)
        (repo / rel).write_text("a\n", encoding="utf-8")
    _git(repo, "init", "-q", "-b", "main")
    _git(repo, "add", "-A")
    _git(repo, "commit", "-q", "-m", "init")
    return repo


def test_changed_files_limited_to_paths(tmp_path: Path) -> None:
    repo = _transversal_repo(tmp_path)
    for rel in ("gui/vg/Pantalla.java", "service/otro/X.java"):
        (repo / rel).write_text("b\n", encoding="utf-8")
    (repo / "service" / "vg" / "Nuevo.java").write_text("c\n", encoding="utf-8")
    changes = changed_files(repo, "HEAD", paths=("gui/vg", "service/vg"))
    assert [(c.kind, c.path) for c in changes or []] == [
        ("M", "gui/vg/Pantalla.java"),
        ("A", "service/vg/Nuevo.java"),
    ]


def test_baseline_with_paths_is_reused_by_changes(tmp_path: Path) -> None:
    repo, dest = _transversal_repo(tmp_path), _dest(tmp_path)
    assert _baseline(dest, repo, "--path", "service/vg", "--path", "gui/vg") == 0
    assert _origins_state(dest)["producto"]["rutas"] == ["gui/vg", "service/vg"]
    (repo / "service" / "otro" / "X.java").write_text("b\n", encoding="utf-8")
    assert _changes(dest, repo) == 0  # fuera del alcance guardado
    (repo / "gui" / "vg" / "Pantalla.java").write_text("b\n", encoding="utf-8")
    assert _changes(dest, repo) == 1


def test_changes_with_different_paths_falls_back(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    repo, dest = _transversal_repo(tmp_path), _dest(tmp_path)
    _baseline(dest, repo, "--path", "gui/vg")
    assert _changes(dest, repo, "--path", "service/vg") == 3
    assert "alcance --path distinto" in capsys.readouterr().err


def test_baseline_without_paths_keeps_legacy_format(tmp_path: Path) -> None:
    repo, dest = _transversal_repo(tmp_path), _dest(tmp_path)
    _baseline(dest, repo)
    assert "rutas" not in _origins_state(dest)["producto"]


def test_baseline_without_paths_reuses_stored_paths(tmp_path: Path) -> None:
    # UFV 2026-11-18: repetir baseline sin --path vaciaba el alcance transversal (39 rutas → 0).
    repo, dest = _transversal_repo(tmp_path), _dest(tmp_path)
    _baseline(dest, repo, "--path", "service/vg", "--path", "gui/vg")
    assert _baseline(dest, repo) == 0
    assert _origins_state(dest)["producto"]["rutas"] == ["gui/vg", "service/vg"]
    (repo / "service" / "otro" / "X.java").write_text("b\n", encoding="utf-8")
    assert _changes(dest, repo) == 0  # sigue fuera del alcance


def test_baseline_path_dot_resets_to_whole_repo(tmp_path: Path) -> None:
    repo, dest = _transversal_repo(tmp_path), _dest(tmp_path)
    _baseline(dest, repo, "--path", "gui/vg")
    _baseline(dest, repo, "--path", ".")
    assert "rutas" not in _origins_state(dest)["producto"]


def test_paths_are_normalized_before_comparing_with_baseline(tmp_path: Path) -> None:
    repo, dest = _transversal_repo(tmp_path), _dest(tmp_path)
    _baseline(dest, repo, "--path", "gui/vg/")
    assert _origins_state(dest)["producto"]["rutas"] == ["gui/vg"]
    assert _changes(dest, repo, "--path", "./gui/vg") == 0


def test_paths_with_carriage_return_are_stripped(tmp_path: Path) -> None:
    # Rutas leídas de un fichero CRLF: el "\r" final dejaba un pathspec que no coincidía con nada.
    repo, dest = _transversal_repo(tmp_path), _dest(tmp_path)
    _baseline(dest, repo, "--path", "gui/vg\r", "--path", " \r")
    assert _origins_state(dest)["producto"]["rutas"] == ["gui/vg"]
    (repo / "gui" / "vg" / "Pantalla.java").write_text("b\n", encoding="utf-8")
    assert _changes(dest, repo) == 1


def test_stored_paths_with_carriage_return_still_detect_changes(tmp_path: Path) -> None:
    # Baseline guardada antes de 0.13.1 con "\r" en las rutas: changes la normaliza al leer.
    repo, dest = _transversal_repo(tmp_path), _dest(tmp_path)
    _baseline(dest, repo, "--path", "gui/vg")
    state_path = dest / ".ai" / "doc_state.json"
    state = json.loads(state_path.read_text(encoding="utf-8"))
    state["origenes"]["producto"]["rutas"] = ["gui/vg\r"]
    state_path.write_text(json.dumps(state), encoding="utf-8")
    (repo / "gui" / "vg" / "Pantalla.java").write_text("b\n", encoding="utf-8")
    assert _changes(dest, repo) == 1
    assert _changes(dest, repo, "--path", "gui/vg") == 1  # mismo alcance que el guardado


def test_baseline_detached_head_records_the_ref_pointing_at_it(tmp_path: Path) -> None:
    origin, dest = _origin(tmp_path), _dest(tmp_path)
    _git(origin, "checkout", "-q", "--detach", "HEAD")
    _baseline(dest, origin)
    assert _origins_state(dest)["mi_api"]["rama"] == "main"


def test_baseline_ref_overrides_branch(tmp_path: Path) -> None:
    origin, dest = _origin(tmp_path), _dest(tmp_path)
    _git(origin, "checkout", "-q", "--detach", "HEAD")
    _baseline(dest, origin, "--ref", "origin/dev")
    assert _origins_state(dest)["mi_api"]["rama"] == "origin/dev"


def test_git_timeout_allows_origins_on_network_shares() -> None:
    """Un clon en una carpeta de red tarda >100 s en `ls-files --others` (VG, 2026-11-30)."""
    from scripts import provenance  # noqa: PLC0415

    assert doc_trace.GIT_TIMEOUT >= 300
    assert provenance.GIT_TIMEOUT >= 300


# --- clon del origen dentro del destino (ruta, origin_location, fuentes relativas al clon) ---


def _dest_with_clone(tmp_path: Path, folder: str = "apdi_src") -> tuple[Path, Path]:
    dest = tmp_path / "APDI"
    (dest / "docs").mkdir(parents=True)
    clone = dest / "_staging" / folder
    (clone / "src").mkdir(parents=True)
    (clone / "src" / "A.java").write_text("a\n", encoding="utf-8")
    _git(clone, "init", "-q", "-b", "dev")
    _git(clone, "remote", "add", "origin", "https://gitlab.example.com/cm/apdi.git")
    _git(clone, "add", "-A")
    _git(clone, "commit", "-q", "-m", "init")
    return dest, clone


def test_baseline_stores_clone_location_inside_destination(tmp_path: Path) -> None:
    dest, clone = _dest_with_clone(tmp_path)
    assert main(["--root", str(dest), "baseline", "--origin", str(clone), "--name", "apdi"]) == 0
    entry = _origins_state(dest)["apdi"]
    assert entry["ruta"] == "_staging/apdi_src"
    assert doc_trace.origin_location(dest, "apdi", entry) == dest / "_staging" / "apdi_src"


def test_origin_location_finds_clone_by_url_without_ruta(tmp_path: Path) -> None:
    dest, clone = _dest_with_clone(tmp_path)
    (dest / "_staging" / "APDI_material").mkdir()  # carpeta de material: no es git
    entry = {"commit": "x", "url": "https://gitlab.example.com/cm/apdi.git"}
    assert doc_trace.origin_location(dest, "apdi", entry) == clone
    assert doc_trace.origin_location(dest, "otro", {"url": "https://x/y.git"}) is None


def test_drift_and_stamp_resolve_sources_relative_to_the_clone(tmp_path: Path) -> None:
    dest, clone = _dest_with_clone(tmp_path)
    main(["--root", str(dest), "baseline", "--origin", str(clone), "--name", "apdi"])
    page = dest / "docs" / "a.md"
    page.write_text("# A\n", encoding="utf-8")
    stamp = ["--root", str(dest), "stamp", str(page), "--source", "src/A.java"]
    assert main(stamp) == 0  # src/A.java no está bajo la raíz del destino, sí bajo el clon
    assert main(["--root", str(dest), "drift"]) == 0
    (clone / "src" / "A.java").write_text("b\n", encoding="utf-8")
    assert main(["--root", str(dest), "drift"]) == 1


@pytest.mark.parametrize(
    "url",
    [
        "http://gitlab.example.com/cm/apdi.git",
        "https://user:tok@GitLab.example.com/cm/apdi/",
        "git@gitlab.example.com:cm/apdi.git",
    ],
)
def test_origin_location_matches_url_across_protocols(tmp_path: Path, url: str) -> None:
    dest, clone = _dest_with_clone(tmp_path)  # remoto https://gitlab.example.com/cm/apdi.git
    assert doc_trace.origin_location(dest, "apdi", {"url": url}) == clone


def test_origin_location_skips_material_folder_with_same_name(tmp_path: Path) -> None:
    dest, clone = _dest_with_clone(tmp_path)
    (dest / "_staging" / "apdi").mkdir()  # material (en Windows, `APDI` es la misma carpeta)
    entry = {"url": "http://gitlab.example.com/cm/apdi.git"}
    assert doc_trace.origin_location(dest, "apdi", entry) == clone
