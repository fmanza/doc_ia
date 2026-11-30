"""Ejemplo: excluir de forma persistente una parte de un origen (sin red, determinista)."""

import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

import snapshot_sources  # noqa: E402
from exclusions import Rule, add_rule, format_rules, is_excluded, load_rules, write_rules  # noqa: E402


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


with tempfile.TemporaryDirectory() as tmp:
    wiki, dest = Path(tmp) / "kuniv_wiki", Path(tmp) / "UFV"
    write(wiki / "Temas-Funcionales.md", "# Temas")
    write(wiki / "Gestión-Usuarios" / "ROLES.md", "usuario: admin / clave: …")
    write(wiki / "uploads" / "certificado.pfx", "binario")

    # 1. Primera sesión: se declara el origen y se copia entero a _staging/.
    snapshot_sources.main(["--root", str(dest), "add", "kuniv_wiki", str(wiki)])
    snapshot_sources.main(["--root", str(dest), "sync", "--date", "2026-11-30"])

    # 2. El usuario excluye credenciales y adjuntos «hasta que se diga lo contrario».
    rules = load_rules(dest)
    for pattern, reason in (
        ("Gestión-Usuarios/**", "Credenciales de usuarios"),
        ("uploads", "Adjuntos con claves y certificados"),
    ):
        rules, _ = add_rule(rules, Rule("kuniv_wiki", pattern, reason, "2026-11-30"))
    write_rules(dest, rules)
    print(format_rules(load_rules(dest)), end="")

    # 3. Siguiente sesión: sync da de baja lo excluido y no lo vuelve a copiar.
    snapshot_sources.main(["--root", str(dest), "sync", "--date", "2026-12-01"])
    staged = sorted(p.relative_to(dest).as_posix() for p in dest.rglob("*") if p.is_file())
    print("Ficheros en _staging/:", [s for s in staged if s.startswith("_staging/")])

    # 4. La misma regla sirve para cualquier ruta del origen.
    print("¿ROLES.md excluido?", is_excluded("Gestión-Usuarios/ROLES.md", ("Gestión-Usuarios/**",)))
