#!/usr/bin/env python3
"""Página «Fuentes y destino» de un destino documentado con doc_ia (``docs/fuentes.md``).

Reúne, sin inventar nada, la información de procedencia que el destino ya guarda en ``.ai/``:

1. **Destino**: raíz, nombre del sitio, rama y remoto git del propio destino.
2. **Orígenes declarados**: la tabla §2 del prompt de instancia
   (``.ai/prompts/documentar.prompt.md``): repositorios, wiki, documentos, BD, capturas.
3. **Repositorios de código** (``.ai/doc_state.json``): URL del repositorio, commit y rama
   documentados (con enlace al commit en GitLab/GitHub), fecha y alcance (``--path``).
4. **Documentos y material** (``.ai/sources.json``): ubicación de cada origen, ficheros usados
   con versión, huella SHA-256 y tamaño, e historial de ubicaciones (reubicado/sustituido).
5. **Capturas de pantalla** (``.ai/captures.json``): entorno y versión.
6. **Exclusiones activas** (``.ai/exclusions.toml``): qué se dejó fuera y por qué.

Las rutas de origen (UNC, OneDrive, locales) se publican: son la referencia para localizar las
fuentes. Se eliminan siempre las credenciales de las URL (``user:token@``), los parámetros de
acceso de los enlaces compartidos (``?e=``, ``token``…) y los secretos que detecta
``redact_secrets``. La URL del repositorio sale del baseline (``doc_trace.py baseline``, desde
0.14.0) o, si falta, del remoto del worktree ``_staging/<origen>``.

Salida determinista (sin fecha de generación): ``--check`` comprueba que la página está al día.

Uso:
    python scripts/provenance.py --root <destino> [--output docs/fuentes.md] [--check]

Exit 0 generada / al día · 1 desactualizada (``--check``) · 2 error.
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

try:  # paquete (tests) o script suelto: scripts/ en sys.path también con «python -I»
    from scripts.doc_trace import (
        origin_location,
        public_url,
        read_state,
        remote_url,
        split_citations,
        stored_paths,
    )
    from scripts.exclusions import ExclusionError, Rule, load_rules
    from scripts.redact_secrets import redact
except ModuleNotFoundError:
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    from doc_trace import (  # type: ignore[no-redef,import-not-found,unused-ignore]
        origin_location,
        public_url,
        read_state,
        remote_url,
        split_citations,
        stored_paths,
    )
    from exclusions import (  # type: ignore[no-redef,import-not-found,unused-ignore]
        ExclusionError,
        Rule,
        load_rules,
    )
    from redact_secrets import redact  # type: ignore[no-redef,import-not-found,unused-ignore]

PAGE = "fuentes.md"
INSTANCE_PROMPT = Path(".ai") / "prompts" / "documentar.prompt.md"
STATE = Path(".ai") / "doc_state.json"
SOURCES = Path(".ai") / "sources.json"
CAPTURES = Path(".ai") / "captures.json"
STAGING_DIR = "_staging"
COLLAPSE_FROM = 15  # listas de ficheros más largas, plegadas
GIT_TIMEOUT = 600  # mismo margen que doc_trace: worktrees en carpetas de red (SMB)

SECTION_RE = re.compile(r"^##\s+2\.\s*Or[ií]genes\b.*$", re.M | re.I)
NEXT_SECTION_RE = re.compile(r"^##\s", re.M)
SITE_NAME_RE = re.compile(r"^site_name:\s*['\"]?(.+?)['\"]?\s*$", re.M)
DOCS_DIR_RE = re.compile(r"^docs_dir:\s*['\"]?(.+?)['\"]?\s*$", re.M)
URL_RE = re.compile(r"https?://[^\s`|)<>\"']+", re.I)
# Parámetros que dan acceso (enlaces compartidos de SharePoint/OneDrive, SAS, tokens).
ACCESS_PARAMS = frozenset(
    {"e", "token", "access_token", "private_token", "sig", "sv", "se", "sp", "st", "code"}
)
SCP_URL_RE = re.compile(r"^[\w.-]+@([^:/]+):(.+)$")
HEADER = (
    "<!-- Generado por doc_ia scripts/provenance.py desde .ai/: no editar a mano. -->\n"
    "# Fuentes y destino\n\n"
    "Procedencia de esta documentación: de dónde se tomó cada fuente (código, wiki, documentos,\n"
    "base de datos, capturas), en qué versión y dónde se publica. Sirve para localizar el\n"
    "original de cualquier dato y para saber qué se dejó fuera.\n"
)


class ProvenanceError(Exception):
    """Fichero de estado ilegible o destino inválido."""


# --- utilidades ---


def _clean_url(match: re.Match[str]) -> str:
    url = public_url(match.group(0))
    parts = urlsplit(url)
    if not parts.query:
        return url
    params = parse_qsl(parts.query, keep_blank_values=True)
    kept = [(k, v) for k, v in params if k.lower() not in ACCESS_PARAMS]
    if len(kept) == len(params):
        return url
    return urlunsplit(parts._replace(query=urlencode(kept)))


def sanitize(text: str) -> str:
    """Quita credenciales de URL, parámetros de acceso de enlaces compartidos y secretos."""
    redacted, _ = redact(URL_RE.sub(_clean_url, text))
    return redacted


def code(value: str) -> str:
    """Código inline seguro dentro de una tabla Markdown."""
    value = sanitize(value).replace("|", "\\|")
    fence = "``" if "`" in value else "`"
    pad = " " if fence == "``" else ""
    return f"{fence}{pad}{value}{pad}{fence}"


def cell(value: str) -> str:
    return sanitize(value).replace("|", "\\|").replace("\n", " ")


def web_url(url: str) -> str | None:
    """URL navegable de un remoto git (https o ``git@host:grupo/proyecto.git``); si no, None."""
    url = public_url(url).strip()
    match = SCP_URL_RE.match(url)
    if match:
        url = f"https://{match.group(1)}/{match.group(2)}"
    if not url.lower().startswith(("https://", "http://")):
        return None
    return url.removesuffix("/").removesuffix(".git")


def commit_url(web: str | None, commit: str) -> str | None:
    if not web:
        return None
    host = web.split("/")[2].lower()
    if "gitlab" in host:
        return f"{web}/-/commit/{commit}"
    if "github" in host:
        return f"{web}/commit/{commit}"
    return None


def human_size(size: Any) -> str:
    if not isinstance(size, int):
        return "—"
    if size < 1024:
        return f"{size} B"
    if size < 1024 * 1024:
        return f"{size / 1024:.1f} KB"
    return f"{size / (1024 * 1024):.1f} MB"


def _git(root: Path, *args: str) -> str | None:
    try:
        result = subprocess.run(
            ["git", "-C", str(root), *args],
            capture_output=True,
            timeout=GIT_TIMEOUT,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    out = result.stdout.decode("utf-8", errors="replace").strip()
    return out if result.returncode == 0 and out else None


def _load_json(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        raise ProvenanceError(f"{path}: {exc}") from exc
    return data if isinstance(data, dict) else {}


def _indent(lines: list[str]) -> list[str]:
    return [f"    {line}" if line else "" for line in lines]


def _fold(title: str, lines: list[str], count: int) -> list[str]:
    """Tabla tal cual o, si es larga, plegada en un bloque ``???`` (pymdownx.details)."""
    if count < COLLAPSE_FROM:
        return lines
    return [f'??? note "{title} ({count})"', "", *_indent(lines)]


# --- secciones ---


def destination_section(root: Path, config_text: str) -> list[str]:
    site = SITE_NAME_RE.search(config_text)
    branch = _git(root, "rev-parse", "--abbrev-ref", "HEAD")
    remote = remote_url(root)
    rows = [
        ("Raíz del destino", code(str(root))),
        ("Sitio", cell(site.group(1)) if site else "No registrado"),
        ("Rama git", code(branch) if branch else "Sin git"),
        ("Remoto git", code(remote) if remote else "Sin remoto"),
        ("Generador", "Zensical (`mkdocs.yml`)"),
    ]
    lines = ["## 1. Destino", "", "| Campo | Valor |", "|---|---|"]
    lines += [f"| {k} | {v} |" for k, v in rows]
    return lines


def declared_section(root: Path) -> list[str]:
    lines = ["## 2. Orígenes declarados", ""]
    prompt = root / INSTANCE_PROMPT
    text = prompt.read_text(encoding="utf-8") if prompt.is_file() else ""
    match = SECTION_RE.search(text)
    if not match:
        return [*lines, f"No aplica: no hay tabla §2 en `{INSTANCE_PROMPT.as_posix()}`."]
    rest = text[match.end() :]
    end = NEXT_SECTION_RE.search(rest)
    body = sanitize(rest[: end.start() if end else len(rest)]).strip("\n")
    lines.append(f"Tal como se declaran en `{INSTANCE_PROMPT.as_posix()}` §2.")
    lines += ["", *body.splitlines()]
    return lines


def code_locations(root: Path) -> dict[str, Path]:
    """Clon de cada origen con baseline (``doc_trace.origin_location``): ``ruta`` guardada,
    ``_staging/<origen>`` o el clon de ``_staging/`` cuyo remoto coincide con la URL."""
    origins = read_state(root / STATE).get("origenes")
    if not isinstance(origins, dict):
        return {}
    found = {n: origin_location(root, n, e) for n, e in origins.items()}
    return {n: p for n, p in found.items() if p is not None}


def _top_dirs(locations: dict[str, Path]) -> dict[str, tuple[str, ...]]:
    """Carpetas de primer nivel del clon de cada origen que no comparte otro origen.

    Un destino con un solo repositorio suele citar el código sin prefijo (``socyalpro-gui/…``):
    esas carpetas identifican el origen sin ambigüedad.
    """
    dirs: dict[str, set[str]] = {}
    for name, worktree in locations.items():
        if worktree.is_dir():
            dirs[name] = {
                d.name for d in worktree.iterdir() if d.is_dir() and not d.name.startswith(".")
            }
    shared = {
        d for n, ds in dirs.items() for d in ds if any(d in o for m, o in dirs.items() if m != n)
    }
    return {n: tuple(sorted(ds - shared)) for n, ds in dirs.items()}


def _imported_db_pages(root: Path, name: str) -> frozenset[str]:
    """Páginas (``tables/x.md``…) que ``db_trace select`` importó de este origen de BD."""
    catalog = _load_json(root / "_fuentes" / name / "catalog.json")
    objects = catalog.get("objects")
    if not isinstance(objects, list):
        return frozenset()
    return frozenset(str(o["path"]) for o in objects if isinstance(o, dict) and o.get("path"))


def pages_using(
    docs_dir: Path, names: list[str], root: Path | None = None
) -> dict[str, tuple[str, ...]]:
    """Páginas (rutas POSIX relativas a ``docs_dir``) que usan cada origen.

    Una página usa el origen ``n`` si:

    * su zona de citas (frontmatter ``fuentes`` y bloque «Evidencia») contiene ``n/…``,
      ``_staging/n/…``, ``_fuentes/n/…`` o, con ``root``, una carpeta de primer nivel exclusiva
      del worktree ``_staging/n`` (código citado sin prefijo);
    * muestra capturas publicadas del origen (``assets/manual/n/…``, Arquetipo 15);
    * es una página de BD importada por ``db_trace select`` del origen
      (``_fuentes/n/catalog.json``).

    La propia página de procedencia no cuenta.
    """
    if not docs_dir.is_dir() or not names:
        return {n: () for n in names}
    tops = _top_dirs({n: p for n, p in code_locations(root).items() if n in names}) if root else {}
    patterns: dict[str, re.Pattern[str]] = {}
    for n in names:
        options = [rf"(?:_staging/|_fuentes/)?{re.escape(n)}"] + [
            re.escape(d) for d in tops.get(n, ())
        ]
        patterns[n] = re.compile(rf"(?<![\w./-])(?:{'|'.join(options)})/")
    shots = {n: re.compile(rf"assets/manual/{re.escape(n)}/") for n in names}
    db_pages = {n: _imported_db_pages(root, n) for n in names} if root else {}
    found: dict[str, list[str]] = {n: [] for n in names}
    for page in sorted(docs_dir.rglob("*.md")):
        rel = page.relative_to(docs_dir).as_posix()
        if rel == PAGE:
            continue
        text = page.read_text(encoding="utf-8")
        cites, _ = split_citations(text)
        for name in names:
            imported = any(rel.endswith(f"/{p}") for p in db_pages.get(name, ()))
            if patterns[name].search(cites) or shots[name].search(text) or imported:
                found[name].append(rel)
    return {n: tuple(p) for n, p in found.items()}


def usage_cell(pages: tuple[str, ...]) -> str:
    return f"{len(pages)} página(s)" if pages else "Ninguna página"


def usage_block(name: str, pages: tuple[str, ...]) -> list[str]:
    """Lista plegada de las páginas que usan un origen (enlaces relativos a ``docs/``)."""
    if not pages:
        return []
    body = [f"- [{cell(p)}]({p})" for p in pages]
    return ["", f'??? note "Páginas que usan {name} ({len(pages)})"', "", *_indent(body)]


def freshness(worktree: Path | None, commit: str, paths: tuple[str, ...]) -> str:
    """Vigencia del commit documentado frente al clon local del origen (``code_locations``).

    Cuenta los commits posteriores al documentado en el alcance (sin red: lo que haya traído
    el último ``fetch``). Depende del estado local, así que ``--check`` puede cambiar al
    actualizar el worktree.
    """
    if not commit or worktree is None or not worktree.is_dir():
        return "—"
    spec = list(paths) if paths else ["."]
    count = _git(worktree, "rev-list", "--count", f"{commit}..HEAD", "--", *spec)
    if count is None:
        return "—"
    n = int(count)
    return "✅ Al día" if n == 0 else f"⚠️ {n} commit(s) posteriores en el alcance"


def code_section(root: Path, docs_dir: Path) -> list[str]:
    lines = ["## 3. Repositorios de código y wiki", ""]
    origins = read_state(root / STATE).get("origenes")
    if not isinstance(origins, dict) or not origins:
        return [*lines, f"No aplica: sin baseline en `{STATE.as_posix()}`."]
    lines += [
        f"Commit documentado de cada origen (`{STATE.as_posix()}`, lo escribe "
        "`doc_trace.py baseline` al cerrar cada sesión). «Vigencia» compara ese commit con el "
        f"worktree local `{STAGING_DIR}/<origen>`; «Usado en», las páginas que lo citan.",
        "",
        "| Origen | Repositorio | Commit | Rama | Fecha | Alcance | Vigencia | Usado en |",
        "|---|---|---|---|---|---|---|---|",
    ]
    usage = pages_using(docs_dir, sorted(origins), root)
    locations = code_locations(root)
    scopes: list[str] = []
    for name, entry in sorted(origins.items()):
        if not isinstance(entry, dict):
            continue
        url = entry.get("url")
        if not isinstance(url, str) or not url:
            url = remote_url(locations[name]) if name in locations else None
        web = web_url(url) if url else None
        repo = f"[{cell(web)}]({web})" if web else (code(url) if url else "No registrado")
        commit = str(entry.get("commit") or "")
        link = commit_url(web, commit) if commit else None
        short = commit[:12] if commit else "Sin git"
        commit_cell = f"[`{short}`]({link})" if link else (code(short) if commit else short)
        if entry.get("sucio"):
            commit_cell += " (con cambios sin confirmar)"
        paths = stored_paths(entry)
        scope = "Repositorio completo" if not paths else f"{len(paths)} ruta(s)"
        branch = code(str(entry["rama"])) if entry.get("rama") else "—"
        date_ = cell(str(entry.get("fecha") or "—"))
        fresh = freshness(locations.get(name), commit, paths)
        used = usage_cell(usage[name])
        lines.append(
            f"| {code(name)} | {repo} | {commit_cell} | {branch} | {date_} | {scope} "
            f"| {fresh} | {used} |"
        )
        if paths:
            body = [f"- {code(p)}" for p in paths]
            scopes += ["", f'??? note "Alcance de {name} ({len(paths)} rutas)"', "", *_indent(body)]
        scopes += usage_block(name, usage[name])
    return lines + scopes


def _history_lines(entry: dict[str, Any]) -> list[str]:
    moves = [
        e
        for e in entry.get("historial", [])
        if isinstance(e, dict) and e.get("cambio") in ("reubicado", "sustituido")
    ]
    if not moves:
        return []
    lines = ["", "Ubicaciones anteriores:", ""]
    for event in moves:
        lines.append(
            f"- {cell(str(event.get('fecha', '—')))} · {cell(str(event.get('cambio')))}: "
            f"{code(str(event.get('origen_anterior', '')))}"
        )
    return lines


def material_section(root: Path, docs_dir: Path) -> list[str]:
    lines = ["## 4. Documentos y material", ""]
    sources = _load_json(root / SOURCES).get("fuentes")
    if not isinstance(sources, dict) or not sources:
        return [*lines, f"No aplica: sin orígenes declarados en `{SOURCES.as_posix()}`."]
    lines += [
        f"Copia local verificada de cada origen (`{SOURCES.as_posix()}`, lo escribe "
        "`snapshot_sources.py`). La huella SHA-256 identifica la versión exacta usada.",
    ]
    usage = pages_using(
        docs_dir, sorted(n for n, e in sources.items() if isinstance(e, dict)), root
    )
    for name, entry in sorted(sources.items()):
        if not isinstance(entry, dict):
            continue
        files: dict[str, Any] = entry.get("ficheros") or {}
        include = entry.get("incluir") or []
        rows = [
            ("Ubicación", code(str(entry.get("origen", "")))),
            ("Filtro", ", ".join(code(str(g)) for g in include) if include else "Todos"),
            ("Ficheros usados", str(len(files))),
            ("Última sincronización", cell(str(entry.get("sincronizado") or "—"))),
            ("Usado en", usage_cell(usage[name])),
        ]
        lines += ["", f"### {name}", "", "| Campo | Valor |", "|---|---|"]
        lines += [f"| {k} | {v} |" for k, v in rows]
        if files:
            table = ["| Fichero | Versión | SHA-256 | Tamaño |", "|---|---|---|---|"]
            for rel, record in sorted(files.items()):
                rec = record if isinstance(record, dict) else {}
                version = cell(str(rec["version"])) if rec.get("version") else "—"
                digest = code(str(rec.get("sha256", ""))[:12]) if rec.get("sha256") else "—"
                size = human_size(rec.get("bytes"))
                table.append(f"| {code(rel)} | {version} | {digest} | {size} |")
            lines += ["", *_fold("Ficheros", table, len(files))]
        lines += usage_block(name, usage[name])
        lines += _history_lines(entry)
    return lines


def captures_section(root: Path) -> list[str]:
    lines = ["## 5. Capturas de pantalla", ""]
    origins = _load_json(root / CAPTURES).get("origenes")
    if not isinstance(origins, dict) or not origins:
        return [*lines, "No aplica: el destino no publica capturas (opción WEB)."]
    lines += ["| Origen | Entorno | Versión | Capturas |", "|---|---|---|---|"]
    for name, entry in sorted(origins.items()):
        if not isinstance(entry, dict):
            continue
        shots = entry.get("capturas") or {}
        lines.append(
            f"| {code(name)} | {cell(str(entry.get('entorno') or '—'))} | "
            f"{cell(str(entry.get('version') or '—'))} | {len(shots)} |"
        )
    return lines


def exclusions_section(rules: tuple[Rule, ...]) -> list[str]:
    lines = ["## 6. Exclusiones activas", ""]
    if not rules:
        return [*lines, "Ninguna: no se ha excluido ninguna parte de los orígenes."]
    lines += [
        "Partes de los orígenes que **no** se documentan (`.ai/exclusions.toml`). Se aplican en",
        "todas las sesiones hasta que se retiren.",
        "",
        "| Origen | Patrón | Motivo | Desde |",
        "|---|---|---|---|",
    ]
    for r in sorted(rules, key=lambda r: (r.origin, r.pattern)):
        origin = "Todos" if r.origin == "*" else code(r.origin)
        lines.append(f"| {origin} | {code(r.pattern)} | {cell(r.reason)} | {cell(r.since)} |")
    return lines


def regenerate_section() -> list[str]:
    return [
        "## 7. Cómo se regenera",
        "",
        "```bash",
        "python .doc_ia/scripts/provenance.py --root .",
        "```",
        "",
        "Se regenera en cada CIERRE de `/documentar`, después de `baseline`.",
    ]


def build_page(root: Path) -> str:
    """Contenido completo de la página.

    Determinista para un mismo estado de ``.ai/``, de ``docs/`` y de los worktrees de
    ``_staging/`` (la vigencia depende del último ``fetch``).
    """
    config = root / "mkdocs.yml"
    config_text = config.read_text(encoding="utf-8") if config.is_file() else ""
    docs_dir = default_output(root).parent
    try:
        rules = load_rules(root)
    except ExclusionError as exc:
        raise ProvenanceError(str(exc)) from exc
    sections = [
        destination_section(root, config_text),
        declared_section(root),
        code_section(root, docs_dir),
        material_section(root, docs_dir),
        captures_section(root),
        exclusions_section(rules),
        regenerate_section(),
    ]
    body = "\n\n".join("\n".join(s) for s in sections)
    return f"{HEADER}\n{body}\n"


def default_output(root: Path) -> Path:
    config = root / "mkdocs.yml"
    text = config.read_text(encoding="utf-8") if config.is_file() else ""
    match = DOCS_DIR_RE.search(text)
    return root / (match.group(1) if match else "docs") / PAGE


# --- CLI ---


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Página «Fuentes y destino» del destino.")
    parser.add_argument("--root", type=Path, required=True, help="Raíz del destino.")
    parser.add_argument("--output", type=Path, help="Salida (<docs_dir>/fuentes.md).")
    parser.add_argument("--check", action="store_true", help="Solo comprueba que está al día.")
    args = parser.parse_args(argv)
    root: Path = args.root.resolve()
    try:
        content = build_page(root)
    except (ProvenanceError, OSError) as exc:
        print(f"[provenance] ERROR: {exc}", file=sys.stderr)
        return 2
    output: Path = args.output or default_output(root)
    if args.check:
        current = output.read_text(encoding="utf-8") if output.is_file() else ""
        if current != content:
            print(f"[provenance] {output} desactualizada. Ejecuta provenance.py sin --check.")
            return 1
        print(f"[provenance] {output} al día.")
        return 0
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(content, encoding="utf-8", newline="\n")
    print(f"[provenance] {output} generada.")
    config = root / "mkdocs.yml"
    if config.is_file() and PAGE not in config.read_text(encoding="utf-8"):
        print(f"[provenance] AVISO: añade «{PAGE}» al nav de mkdocs.yml (Fase 5).")
    return 0


if __name__ == "__main__":
    if sys.stdout.encoding and sys.stdout.encoding.lower() != "utf-8":
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
    if sys.stderr.encoding and sys.stderr.encoding.lower() != "utf-8":
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
    sys.exit(main())
