#!/usr/bin/env python3
"""Exclusiones persistentes de los orígenes de un destino (``<destino>/.ai/exclusions.toml``).

Una exclusión deja fuera de la documentación una parte de un origen **en todas las sesiones**,
hasta que se retire de forma explícita. La aplican las herramientas deterministas:

* ``snapshot_sources.py``: los ficheros excluidos de una carpeta no se copian a ``_staging/``
  (si ya estaban, ``sync`` los da de baja).
* ``doc_trace.py``: ``baseline`` y ``changes`` ignoran los cambios en rutas excluidas.
* ``db_trace.py select``: los objetos de BD excluidos no se importan aunque encajen en
  ``--include``.

y el agente en la Fase 1 (INVENTARIO): no lee ni cita rutas excluidas.

Formato (TOML, una tabla ``[[excluir]]`` por regla)::

    [[excluir]]
    origen = "kuniv_wiki"            # nombre del origen; "*" = todos los orígenes
    patron = "Gestión-Usuarios/**"   # glob POSIX relativo a la raíz del origen (BD: nombre)
    motivo = "Credenciales y claves"
    desde = "2026-11-30"

Un patrón excluye la ruta que encaja y todo lo que cuelga de ella: ``docs/fase2`` excluye
``docs/fase2/a.md``. ``*`` cruza carpetas (``*.tmp`` encaja con ``x/y.tmp``). Las rutas de
fichero distinguen mayúsculas; los nombres de objetos de BD, no.

Subcomandos:

  add     Añade (o actualiza el motivo de) una exclusión. Exit 0 · 2 error.
  remove  Retira una exclusión: vuelve a entrar en el alcance. Exit 0 · 2 error.
  list    Muestra las exclusiones activas (``--origin`` filtra). Exit 0 · 2 error.
  check   Valida el fichero. Exit 0 válido o inexistente · 2 inválido.

Uso:
    python scripts/exclusions.py --root <destino> add kuniv_wiki "Gestión-Usuarios/**" \\
        --reason "Credenciales y claves"
    python scripts/exclusions.py --root <destino> remove kuniv_wiki "Gestión-Usuarios/**"
    python scripts/exclusions.py --root <destino> list [--origin kuniv_wiki]
"""

from __future__ import annotations

import argparse
import fnmatch
import json
import re
import sys
import tomllib
from dataclasses import dataclass
from datetime import date
from pathlib import Path

FILE = Path(".ai") / "exclusions.toml"
ALL_ORIGINS = "*"
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
HEADER = (
    "# Exclusiones persistentes de los orígenes (doc_ia: scripts/exclusions.py).\n"
    "# Se aplican en todas las sesiones hasta que se retiren con `exclusions.py remove`.\n"
    "# Lo escribe la herramienta: usa `add` / `remove` en lugar de editarlo a mano.\n"
)


class ExclusionError(Exception):
    """Fichero de exclusiones inválido o regla mal formada."""


@dataclass(frozen=True)
class Rule:
    """Una exclusión: qué parte de qué origen queda fuera, por qué y desde cuándo."""

    origin: str
    pattern: str
    reason: str
    since: str


def normalize(path: str) -> str:
    """Ruta POSIX relativa sin ``./`` inicial ni ``/`` final (``a\\\\b/`` → ``a/b``)."""
    return path.strip().replace("\\", "/").removeprefix("./").rstrip("/")


def validate(rule: Rule) -> Rule:
    """Regla normalizada; ``ExclusionError`` si le falta algo o el patrón sale del origen."""
    origin, pattern = rule.origin.strip(), normalize(rule.pattern)
    if not origin:
        raise ExclusionError("exclusión sin «origen»")
    if not pattern or pattern == ".":
        raise ExclusionError(f"{origin}: «patron» vacío (para excluir el origen entero, retíralo)")
    if pattern.startswith("/") or re.match(r"^[A-Za-z]:", pattern) or ".." in pattern.split("/"):
        raise ExclusionError(f"{origin}: el patrón «{pattern}» debe ser relativo al origen")
    if not rule.reason.strip():
        raise ExclusionError(f"{origin}: «{pattern}» sin «motivo»")
    if not DATE_RE.match(rule.since):
        raise ExclusionError(f"{origin}: «{pattern}» con «desde» inválido: {rule.since!r}")
    return Rule(origin, pattern, rule.reason.strip(), rule.since)


def load_rules(root: Path) -> tuple[Rule, ...]:
    """Exclusiones del destino (vacío si no hay fichero); ``ExclusionError`` si es inválido."""
    path = root / FILE
    if not path.is_file():
        return ()
    try:
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as exc:
        raise ExclusionError(f"{path}: {exc}") from exc
    raw = data.get("excluir", [])
    if not isinstance(raw, list):
        raise ExclusionError(f"{path}: «excluir» debe ser una lista de tablas [[excluir]]")
    rules: list[Rule] = []
    seen: set[tuple[str, str]] = set()
    for number, item in enumerate(raw, 1):
        if not isinstance(item, dict):
            raise ExclusionError(f"{path}: la exclusión {number} no es una tabla")
        rule = validate(
            Rule(
                str(item.get("origen", "")),
                str(item.get("patron", "")),
                str(item.get("motivo", "")),
                str(item.get("desde", "")),
            )
        )
        key = (rule.origin, rule.pattern)
        if key in seen:
            raise ExclusionError(f"{path}: exclusión repetida {rule.origin} · {rule.pattern}")
        seen.add(key)
        rules.append(rule)
    return tuple(rules)


def rules_for(rules: tuple[Rule, ...], origin: str) -> tuple[Rule, ...]:
    """Reglas que aplican a un origen (las suyas y las de ``*``)."""
    return tuple(r for r in rules if r.origin in (origin, ALL_ORIGINS))


def patterns_for(rules: tuple[Rule, ...], origin: str) -> tuple[str, ...]:
    return tuple(r.pattern for r in rules_for(rules, origin))


def is_excluded(path: str, patterns: tuple[str, ...], ignore_case: bool = False) -> bool:
    """La ruta (o una carpeta que la contiene) encaja con algún patrón."""
    if not patterns:
        return False
    rel = normalize(path)
    parts = rel.split("/")
    candidates = ["/".join(parts[: i + 1]) for i in range(len(parts))]
    if ignore_case:
        candidates = [c.upper() for c in candidates]
    for pattern in patterns:
        wanted = pattern.upper() if ignore_case else pattern
        if any(fnmatch.fnmatchcase(c, wanted) for c in candidates):
            return True
    return False


def _toml_string(value: str) -> str:
    # Una cadena JSON (comillas dobles, escapes \\ \" \n \uXXXX) es una cadena básica TOML válida.
    return json.dumps(value, ensure_ascii=False)


def render(rules: tuple[Rule, ...]) -> str:
    """Fichero TOML determinista (orden: origen, patrón)."""
    blocks = [HEADER]
    for rule in sorted(rules, key=lambda r: (r.origin, r.pattern)):
        blocks.append(
            "\n[[excluir]]\n"
            f"origen = {_toml_string(rule.origin)}\n"
            f"patron = {_toml_string(rule.pattern)}\n"
            f"motivo = {_toml_string(rule.reason)}\n"
            f"desde = {_toml_string(rule.since)}\n"
        )
    return "".join(blocks)


def write_rules(root: Path, rules: tuple[Rule, ...]) -> Path:
    path = root / FILE
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(render(rules), encoding="utf-8", newline="\n")
    return path


def add_rule(rules: tuple[Rule, ...], rule: Rule) -> tuple[tuple[Rule, ...], bool]:
    """(reglas, nueva): una regla con el mismo origen y patrón se actualiza (motivo, fecha)."""
    rule = validate(rule)
    kept = tuple(r for r in rules if (r.origin, r.pattern) != (rule.origin, rule.pattern))
    return (*kept, rule), len(kept) == len(rules)


def remove_rule(rules: tuple[Rule, ...], origin: str, pattern: str) -> tuple[Rule, ...]:
    target = (origin.strip(), normalize(pattern))
    kept = tuple(r for r in rules if (r.origin, r.pattern) != target)
    if len(kept) == len(rules):
        raise ExclusionError(f"no hay exclusión {target[0]} · {target[1]}")
    return kept


def format_rules(rules: tuple[Rule, ...]) -> str:
    if not rules:
        return "[exclusions] Sin exclusiones activas.\n"
    lines = [f"[exclusions] {len(rules)} exclusión(es) activa(s):"]
    for r in sorted(rules, key=lambda r: (r.origin, r.pattern)):
        lines.append(f"  {r.origin} · {r.pattern} — {r.reason} (desde {r.since})")
    return "\n".join(lines) + "\n"


# --- CLI ---


def _cmd_add(args: argparse.Namespace) -> int:
    root: Path = args.root.resolve()
    since = args.date or date.today().isoformat()
    rules, new = add_rule(load_rules(root), Rule(args.origin, args.pattern, args.reason, since))
    path = write_rules(root, rules)
    state = "añadida" if new else "actualizada"
    print(f"[exclusions] {args.origin} · {normalize(args.pattern)}: {state} en {path}")
    return 0


def _cmd_remove(args: argparse.Namespace) -> int:
    root: Path = args.root.resolve()
    path = write_rules(root, remove_rule(load_rules(root), args.origin, args.pattern))
    print(f"[exclusions] {args.origin} · {normalize(args.pattern)}: retirada de {path}")
    return 0


def _cmd_list(args: argparse.Namespace) -> int:
    rules = load_rules(args.root.resolve())
    if args.origin:
        rules = rules_for(rules, args.origin)
    print(format_rules(rules), end="")
    return 0


def _cmd_check(args: argparse.Namespace) -> int:
    rules = load_rules(args.root.resolve())
    print(f"[exclusions] {FILE.as_posix()} válido ({len(rules)} exclusión(es)).")
    return 0


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="Exclusiones persistentes de los orígenes.")
    parser.add_argument("--root", type=Path, required=True, help="Raíz del destino.")
    sub = parser.add_subparsers(dest="command", required=True)

    add = sub.add_parser("add", help="Añade o actualiza una exclusión.")
    add.add_argument("origin", help="Nombre del origen («*» = todos).")
    add.add_argument("pattern", help="Glob POSIX relativo al origen (BD: nombre de objeto).")
    add.add_argument("--reason", required=True, help="Motivo (obligatorio).")
    add.add_argument("--date", help="Fecha YYYY-MM-DD (por defecto, hoy).")
    add.set_defaults(func=_cmd_add)

    rem = sub.add_parser("remove", help="Retira una exclusión.")
    rem.add_argument("origin")
    rem.add_argument("pattern")
    rem.set_defaults(func=_cmd_remove)

    lst = sub.add_parser("list", help="Muestra las exclusiones activas.")
    lst.add_argument("--origin", help="Solo las que aplican a este origen.")
    lst.set_defaults(func=_cmd_list)

    chk = sub.add_parser("check", help="Valida el fichero de exclusiones.")
    chk.set_defaults(func=_cmd_check)
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)
    try:
        code: int = args.func(args)
    except (ExclusionError, OSError) as exc:
        print(f"[exclusions] ERROR: {exc}", file=sys.stderr)
        return 2
    return code


if __name__ == "__main__":
    if sys.stdout.encoding and sys.stdout.encoding.lower() != "utf-8":
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
    if sys.stderr.encoding and sys.stderr.encoding.lower() != "utf-8":
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")  # type: ignore[union-attr]
    sys.exit(main())
