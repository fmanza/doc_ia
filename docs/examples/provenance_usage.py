"""Ejemplo: generar la página «Fuentes y destino» de un destino (sin red, determinista)."""

import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "scripts"))

from exclusions import Rule, write_rules  # noqa: E402
from provenance import build_page  # noqa: E402

PROMPT = """# Prompt de instancia — documentar VG

## 2. Orígenes

| Nombre | Tipo | Origen |
|---|---|---|
| socyalpro | CÓDIGO | `https://gitlab.example.com/productos/socyalpro.git` |
| analisis_mvg | ESPECIFICACIÓN | `https://tenant.sharepoint.com/:f:/s/Equipo/IgCk?e=bTrM1g` |

## 3. Adquisición
"""


def write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


with tempfile.TemporaryDirectory() as tmp:
    dest = Path(tmp) / "VG"
    write(dest / "mkdocs.yml", "site_name: MVG — Violencia de Género\n")
    write(dest / ".ai" / "prompts" / "documentar.prompt.md", PROMPT)
    state = {
        "origenes": {
            "socyalpro": {
                "commit": "a9b04d59d82a45fabeb93845df9591e912e0db21",
                "rama": "origin/dev",
                "sucio": False,
                "fecha": "2026-11-07",
                "url": "https://gitlab.example.com/productos/socyalpro.git",
            }
        }
    }
    write(dest / ".ai" / "doc_state.json", json.dumps(state))
    sources = {
        "fuentes": {
            "manual_vg": {
                "origen": r"\\NEXUS\JAVA\SocyalPRO\Manuales\JAVA 11\Manual_VG_v{ver}.docx",
                "ficheros": {
                    "Manual_VG.docx": {"sha256": "3f" * 32, "bytes": 1843200, "version": "1.2.50"}
                },
                "sincronizado": "2026-11-30",
            }
        }
    }
    write(dest / ".ai" / "sources.json", json.dumps(sources))
    write_rules(dest, (Rule("socyalpro", "gui/fase2", "FASE II fuera de alcance", "2026-11-30"),))

    page = build_page(dest)
    keep = ("## ", "| socyalpro", "| `socyalpro`", "| analisis", "| `Manual_VG", "| Ubicación")
    print("\n".join(line for line in page.splitlines() if line.startswith(keep)))
