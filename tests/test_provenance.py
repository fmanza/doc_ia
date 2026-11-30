"""Tests de scripts/provenance.py: página «Fuentes y destino», sin red."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from scripts.exclusions import Rule, write_rules
from scripts.provenance import build_page, commit_url, main, sanitize, web_url

PROMPT = """# Prompt de instancia

## 1. Parámetros

| Parámetro | Valor |
|---|---|
| Raíz del destino | `\\\\NEXUS\\documentacion\\VG` |

## 2. Orígenes

| Nombre | Tipo | Origen |
|---|---|---|
| socyalpro | CÓDIGO | `https://user:glpat-abcdefghijklmnop@gitlab.example.com/p/socyalpro.git` |
| analisis | ESPECIFICACIÓN | `https://tenant.sharepoint.com/:f:/s/Equipo/Ig123?e=bTrM1g` |
| socyalpro_wiki | MANUAL | `https://gitlab.example.com/p/socyalpro.wiki.git` |

## 3. Adquisición

Nada que publicar aquí.
"""


def _write_json(path: Path, data: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


def _dest(tmp_path: Path, files: int = 2) -> Path:
    root = tmp_path / "VG"
    (root / "docs").mkdir(parents=True)
    (root / "mkdocs.yml").write_text("site_name: MVG · SocyalPRO\n", encoding="utf-8")
    prompt = root / ".ai" / "prompts" / "documentar.prompt.md"
    prompt.parent.mkdir(parents=True)
    prompt.write_text(PROMPT, encoding="utf-8")
    _write_json(
        root / ".ai" / "doc_state.json",
        {
            "doc_ia": "0.14.0",
            "origenes": {
                "socyalpro": {
                    "commit": "a9b04d59d82a45fabeb93845df9591e912e0db21",
                    "rama": "origin/dev",
                    "sucio": False,
                    "fecha": "2026-11-07",
                    "rutas": ["gui/vg", "service/vg"],
                    "url": "git@gitlab.example.com:p/socyalpro.git",
                },
                "legacy": {"commit": "1" * 40, "rama": "main", "sucio": True, "fecha": "2026"},
            },
        },
    )
    ficheros = {
        f"tables/t{i:03}.md": {"sha256": "ab" * 32, "bytes": 2048, "version": None}
        for i in range(files)
    }
    _write_json(
        root / ".ai" / "sources.json",
        {
            "fuentes": {
                "bd_calidad": {
                    "origen": "C:\\OneDrive\\SOCYAL 🔒 - Equipo\\98. Documentación\\bbdd",
                    "ficheros": ficheros,
                    "sincronizado": "2026-11-30",
                    "historial": [
                        {"fecha": "2026-11-05", "fichero": "x", "cambio": "alta"},
                        {
                            "fecha": "2026-11-30",
                            "cambio": "reubicado",
                            "origen_anterior": "C:\\Desarrollo\\entrada\\bbdd",
                            "origen": "C:\\OneDrive\\…",
                        },
                    ],
                },
            }
        },
    )
    write_rules(root, (Rule("socyalpro", "gui/fase2", "FASE II fuera de alcance", "2026-11-30"),))
    return root


def test_page_contains_every_section(tmp_path: Path) -> None:
    page = build_page(_dest(tmp_path))
    for heading in (
        "## 1. Destino",
        "## 2. Orígenes declarados",
        "## 3. Repositorios de código",
        "## 4. Documentos y material",
        "## 5. Capturas de pantalla",
        "## 6. Exclusiones activas",
        "## 7. Cómo se regenera",
    ):
        assert heading in page
    assert "MVG · SocyalPRO" in page
    assert "## 3. Adquisición" not in page  # solo la sección §2 del prompt


def test_code_origins_link_repository_and_commit(tmp_path: Path) -> None:
    page = build_page(_dest(tmp_path))
    web = "https://gitlab.example.com/p/socyalpro"
    assert f"[{web}]({web})" in page
    assert f"({web}/-/commit/a9b04d59d82a45fabeb93845df9591e912e0db21)" in page
    assert "Alcance de socyalpro (2 rutas)" in page
    legacy = next(line for line in page.splitlines() if line.startswith("| `legacy`"))
    assert "No registrado" in legacy and "sin confirmar" in legacy


def test_material_publishes_paths_and_history(tmp_path: Path) -> None:
    page = build_page(_dest(tmp_path))
    assert "`C:\\OneDrive\\SOCYAL 🔒 - Equipo\\98. Documentación\\bbdd`" in page
    assert "reubicado: `C:\\Desarrollo\\entrada\\bbdd`" in page
    assert "| `tables/t000.md` | — | `abababababab` | 2.0 KB |" in page
    assert "??? note" not in page.split("## 4.")[1].split("## 5.")[0]  # lista corta: sin plegar


def test_long_file_lists_are_folded(tmp_path: Path) -> None:
    page = build_page(_dest(tmp_path, files=40))
    assert '??? note "Ficheros (40)"' in page
    assert "    | `tables/t039.md` |" in page


def test_secrets_and_access_tokens_are_removed(tmp_path: Path) -> None:
    page = build_page(_dest(tmp_path))
    assert "glpat-" not in page and "user:" not in page
    assert "?e=" not in page and "bTrM1g" not in page
    assert "https://tenant.sharepoint.com/:f:/s/Equipo/Ig123" in page


def test_exclusions_are_listed(tmp_path: Path) -> None:
    page = build_page(_dest(tmp_path))
    assert "| `socyalpro` | `gui/fase2` | FASE II fuera de alcance | 2026-11-30 |" in page


def test_empty_destination_says_not_applicable(tmp_path: Path) -> None:
    (tmp_path / "docs").mkdir()
    page = build_page(tmp_path)
    assert page.count("No aplica") == 4
    assert "Ninguna: no se ha excluido" in page


def test_cli_writes_and_checks(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    root = _dest(tmp_path)
    assert main(["--root", str(root), "--check"]) == 1
    assert main(["--root", str(root)]) == 0
    assert "añade «fuentes.md» al nav" in capsys.readouterr().out
    assert main(["--root", str(root), "--check"]) == 0  # determinista: sin fecha
    write_rules(root, ())
    assert main(["--root", str(root), "--check"]) == 1


def test_cli_invalid_state_exit_2(tmp_path: Path) -> None:
    root = _dest(tmp_path)
    (root / ".ai" / "sources.json").write_text("{roto", encoding="utf-8")
    assert main(["--root", str(root)]) == 2


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("git@gitlab.x:g/p.git", "https://gitlab.x/g/p"),
        ("https://u:t@gitlab.x/g/p.git", "https://gitlab.x/g/p"),
        ("http://gitlab.x/g/p/", "http://gitlab.x/g/p"),
        ("C:/repos/p", None),
    ],
)
def test_web_url(url: str, expected: str | None) -> None:
    assert web_url(url) == expected


def test_commit_url_by_host() -> None:
    assert commit_url("https://github.com/o/p", "abc") == "https://github.com/o/p/commit/abc"
    assert commit_url("https://git.example.com/o/p", "abc") is None
    assert commit_url(None, "abc") is None


def test_sanitize_keeps_plain_paths() -> None:
    text = "`\\\\NEXUS\\JAVA\\UFV\\31_Documentación` y https://h/x?e=abc&foo=1"
    assert sanitize(text) == "`\\\\NEXUS\\JAVA\\UFV\\31_Documentación` y https://h/x?foo=1"


# --- mejoras: «Usado en» y vigencia ---


def test_usage_counts_pages_citing_each_origin(tmp_path: Path) -> None:
    root = _dest(tmp_path)
    (root / "docs" / "api").mkdir()
    (root / "docs" / "api" / "vg.md").write_text(
        "---\nfuentes:\n  _staging/socyalpro/gui/vg/A.java: abc\n---\n# VG\n", encoding="utf-8"
    )
    (root / "docs" / "bd.md").write_text(
        '# BD\n\n??? note "Evidencia"\n\n    `_fuentes/bd_calidad/tables/t000.md`\n',
        encoding="utf-8",
    )
    (root / "docs" / "otra.md").write_text("Cuerpo que menciona socyalpro/x.\n", encoding="utf-8")
    page = build_page(root)
    socyal = next(line for line in page.splitlines() if line.startswith("| `socyalpro`"))
    assert socyal.endswith("| 1 página(s) |")  # la mención en el cuerpo no cuenta
    assert "| Usado en | 1 página(s) |" in page
    assert '??? note "Páginas que usan socyalpro (1)"' in page
    assert "    - [api/vg.md](api/vg.md)" in page
    legacy = next(line for line in page.splitlines() if line.startswith("| `legacy`"))
    assert legacy.endswith("| Ninguna página |")


def test_freshness_compares_baseline_with_staging_worktree(tmp_path: Path) -> None:
    import subprocess  # noqa: PLC0415

    root = _dest(tmp_path)
    repo = root / "_staging" / "socyalpro"
    (repo / "gui" / "vg").mkdir(parents=True)

    def git(*args: str) -> str:
        cmd = ["git", "-C", str(repo), "-c", "user.name=t", "-c", "user.email=t@t", *args]
        return subprocess.run(cmd, check=True, capture_output=True, text=True).stdout.strip()

    git("init", "-q", "-b", "main")
    (repo / "gui" / "vg" / "A.java").write_text("a\n", encoding="utf-8")
    git("add", "-A")
    git("commit", "-q", "-m", "a")
    base = git("rev-parse", "HEAD")
    state = json.loads((root / ".ai" / "doc_state.json").read_text(encoding="utf-8"))
    state["origenes"]["socyalpro"]["commit"] = base
    _write_json(root / ".ai" / "doc_state.json", state)

    def row() -> str:
        return next(x for x in build_page(root).splitlines() if x.startswith("| `socyalpro`"))

    assert "✅ Al día" in row()
    (repo / "otro.txt").write_text("fuera del alcance\n", encoding="utf-8")
    git("add", "-A")
    git("commit", "-q", "-m", "fuera")
    assert "✅ Al día" in row()  # solo cuenta el alcance (--path)
    (repo / "gui" / "vg" / "A.java").write_text("b\n", encoding="utf-8")
    git("commit", "-q", "-am", "dentro")
    assert "⚠️ 1 commit(s) posteriores en el alcance" in row()


def test_usage_detects_unprefixed_code_captures_and_imported_db_pages(tmp_path: Path) -> None:
    root = _dest(tmp_path)
    (root / "_staging" / "socyalpro" / "socyalpro-gui").mkdir(parents=True)
    (root / "_staging" / "legacy" / "socyalpro-gui").mkdir(parents=True)  # compartida: no vale
    (root / "_staging" / "legacy" / "legacy-core").mkdir(parents=True)
    for clone in ("socyalpro", "legacy"):  # origin_location solo acepta repositorios
        (root / "_staging" / clone / ".git").mkdir()
    _write_json(
        root / "_fuentes" / "bd_calidad" / "catalog.json",
        {"objects": [{"name": "MVG_EXP", "path": "tables/mvg-exp.md"}]},
    )
    docs = root / "docs"
    (docs / "api").mkdir()
    (docs / "api" / "core.md").write_text(
        "---\nfuentes:\n  legacy-core/src/A.java: abc\n---\n# Core\n", encoding="utf-8"
    )
    (docs / "api" / "gui.md").write_text(
        "---\nfuentes:\n  socyalpro-gui/src/W.java: abc\n---\n# GUI\n", encoding="utf-8"
    )
    (docs / "manual").mkdir()
    (docs / "manual" / "alta.md").write_text(
        "![Alta](../assets/manual/bd_calidad/alta.png)\n", encoding="utf-8"
    )
    (docs / "bd" / "tables").mkdir(parents=True)
    (docs / "bd" / "tables" / "mvg-exp.md").write_text("# MVG_EXP\n", encoding="utf-8")
    page = build_page(root)
    legacy = next(line for line in page.splitlines() if line.startswith("| `legacy`"))
    socyal = next(line for line in page.splitlines() if line.startswith("| `socyalpro`"))
    assert legacy.endswith("| 1 página(s) |")  # legacy-core/ es exclusiva de legacy
    assert socyal.endswith("| Ninguna página |")  # socyalpro-gui/ la comparten: ambigua
    assert "| Usado en | 2 página(s) |" in page  # captura + tabla importada
    assert "    - [bd/tables/mvg-exp.md](bd/tables/mvg-exp.md)" in page
    assert "    - [manual/alta.md](manual/alta.md)" in page


def test_freshness_and_usage_find_clone_with_another_folder_name(tmp_path: Path) -> None:
    import subprocess  # noqa: PLC0415

    root = _dest(tmp_path)
    clone = root / "_staging" / "socyal_src"  # no se llama como el origen
    (clone / "socyalpro-mvg").mkdir(parents=True)
    (clone / "socyalpro-mvg" / "A.java").write_text("a\n", encoding="utf-8")

    def git(*args: str) -> str:
        cmd = ["git", "-C", str(clone), "-c", "user.name=t", "-c", "user.email=t@t", *args]
        return subprocess.run(cmd, check=True, capture_output=True, text=True).stdout.strip()

    git("init", "-q", "-b", "dev")
    git("add", "-A")
    git("commit", "-q", "-m", "a")
    state = json.loads((root / ".ai" / "doc_state.json").read_text(encoding="utf-8"))
    state["origenes"]["socyalpro"].update(
        commit=git("rev-parse", "HEAD"), ruta="_staging/socyal_src"
    )
    state["origenes"]["socyalpro"]["rutas"] = ["socyalpro-mvg"]
    _write_json(root / ".ai" / "doc_state.json", state)
    (root / "docs" / "mvg.md").write_text(
        "---\nfuentes:\n  socyalpro-mvg/A.java: abc\n---\n# MVG\n", encoding="utf-8"
    )
    row = next(x for x in build_page(root).splitlines() if x.startswith("| `socyalpro`"))
    assert "✅ Al día" in row and row.endswith("| 1 página(s) |")
