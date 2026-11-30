# TRACEABILITY — 2026-11-30 · Destinos movidos, exclusiones persistentes y «Fuentes y destino»

## Solicitud

1. Los destinos de documentación se han movido a `\\NEXUSx12c\Proyectos_serveru\JAVA\documentacion`:
   actualizar las referencias de los proyectos.
2. Poder excluir carpetas de origen y que la exclusión se aplique siempre mientras no se diga lo contrario.
3. Página de salida con la información de Origen y Destino (rutas de origen, URL del repositorio
   y código fuente, wiki, documentos usados) + proponer mejoras.

Flujo: `/new-feature` (PLAN → AUDIT_PLAN → IMPLEMENT). Rama `develop`.

## Decisiones del usuario

| Fecha | Decisión |
|---|---|
| 2026-11-30 | Orígenes de UFV (BD y capturas) en `\\NEXUSx12c\…\UFV\03_Procesos de Evaluaciones\01_Análisis Funcional\31_Documentación` |
| 2026-11-30 | El código se mantiene en su sitio (`C:\Desarrollo\git\…`) y se accede con `glab` |
| 2026-11-30 | SharePoint de solo lectura sin OneDrive: **aplazado** hasta hablar con el administrador de Entra ID. VG usa la biblioteca sincronizada `…\SOCYAL PRODUCTO-Equipo-Producto 🔒 - Equipo-Producto\98. Documentación` |
| 2026-11-30 | `safe.directory` lo configura el agente |
| 2026-11-30 | Exclusiones en un fichero aparte (`.ai/exclusions.toml`) |
| 2026-11-30 | La página publica rutas UNC y de OneDrive (son fuente de información); solo se quitan credenciales y tokens |

## F1 — Destinos y orígenes movidos (fuera de doc_ia, sin commit)

| Acción | Resultado |
|---|---|
| `git config --global --add safe.directory` | 4 destinos + 5 worktrees de `_staging/` |
| `git worktree repair` (clones kuniv, survey, socyalpro, socyalpro.wiki) | Worktrees en el mismo commit que `doc_state.json`, sin cambios |
| `.ai/prompts/documentar.prompt.md` §1 (APDI, RACS, UFV, VG) | Raíz del destino en NEXUS |
| `snapshot_sources relocate` UFV: `bd_kunivufv`, `bd_surveyufv`, `kuniv_pre` | `sync --dry-run`: sin cambios |
| `snapshot_sources relocate` VG: `bd_calidad` (OneDrive), `manual_vg` (`Manuales\JAVA 11\…`, movido sin aviso) | `sync --dry-run`: sin cambios |
| Prompts de instancia UFV y VG §2 | Rutas nuevas |

## F2/F3 — doc_ia

| Capa | Fichero | Cambio |
|---|---|---|
| Tooling | `scripts/exclusions.py` | Nuevo |
| Tooling | `scripts/provenance.py` | Nuevo |
| Tooling | `scripts/snapshot_sources.py` | `relocate`; exclusiones en `sync` |
| Tooling | `scripts/doc_trace.py` | Exclusiones en `baseline`/`changes`; `url` en el baseline (`remote_url`, `public_url`) |
| Tooling | `scripts/db_trace.py` | Exclusiones en `select` |
| Tooling | `scripts/kit.py`, `.github/kit/MANIFEST.txt` | `check` valida exclusiones; kit distribuye los dos scripts nuevos |
| Tests | `tests/test_exclusions.py`, `tests/test_provenance.py` (nuevos), `tests/test_snapshot_sources.py` | 3 de `relocate` + integración |
| Producto | `document_project.prompt.md`, `.claude/commands/document-project.md`, `documentation-generator.agent.md` | Fase 0-pre (`relocate`, exclusiones), Fase 1 (`exclusions.py list`), CIERRE (`provenance.py`) |
| Docs | Arq. 1/2/4 de `exclusions` y `provenance`; `snapshot_sources`, `doc_trace`, `db_trace`, `kit`, `document_project`, referencia, mapa funcional, nav, `llms.txt` | Actualizado y re-sellado |
| Contexto | `CHANGELOG.md` (Unreleased), `CLAUDE.md`, `SHARED_INSTRUCTIONS.md` | Comandos nuevos |

## Mejoras incorporadas (2.ª iteración, a petición del usuario)

| Mejora | Implementación |
|---|---|
| «Usado en» por origen | `provenance.py::pages_using`: citas (`fuentes:` + «Evidencia») con `<n>/`, `_staging/<n>/`, `_fuentes/<n>/` o carpeta de primer nivel exclusiva del worktree (código sin prefijo, caso VG); capturas `assets/manual/<n>/`; tablas importadas por `db_trace` (`_fuentes/<n>/catalog.json`). Lista plegada con enlaces |
| Vigencia | `provenance.py::freshness`: `git rev-list --count <commit>..HEAD -- <alcance>` en `_staging/<n>` (sin red) |
| Wikis en §3 | CIERRE: `doc_trace.py baseline` también para wikis en git (prompt, comando y agente) |
| Errata UFV | Prompt de instancia §2, `anfc_eval_docentes`: `\\NEXUSx12c…` (tenía una sola `\` inicial) |

Contraste real: UFV kuniv 17 páginas, survey 4, capturas `kuniv_pre` 6; VG socyalpro 15 (citado
sin prefijo), `bd_calidad` 18 (tablas importadas). Vigencia ✅ en los tres repositorios.

## Verificación

- `ruff check` / `ruff format --check` / `mypy scripts` (strict): sin errores.
- `pytest`: todo en verde.
- `doc_trace.py drift`: sin drift. `decisions`: ninguno.
- `zensical build --strict`: sin incidencias.
- Página generada contra UFV y VG reales (scratchpad, no publicada).
- `kit.py sync --dry-run` en los 4 destinos: sin conflictos.

## Cierre de versión — v0.14.0 (2026-11-30)

- Commits: `714ce35` (feat) + `release: v0.14.0`. Destinos: APDI `7362928`, RACS `77060f5`,
  UFV `dbb6cb9`, VG `c946427`.
- Versión 0.14.0 en `pyproject.toml`, `.ai/product.md`, `VER_DOCUMENTACION.md`, descargas,
  referencia y ejemplos (kit: 55 ficheros). ZIP `doc_ia-docs-0.14.0.zip` (3.02 MB,
  SHA256 `a9c01eac…14732`).
- Sin cambios incompatibles: `doc_state.json` gana `url` opcional; `.ai/exclusions.toml` y
  `docs/fuentes.md` son nuevos y opcionales. `doc_ia` 0.13 → 0.14 cambia la versión menor:
  la próxima sesión incremental de cada destino pasa a modo completo (regla de `changes`).
- Rollback: `git revert` del commit de release y de `714ce35`; en los destinos, `git revert`
  de su commit (las rutas antiguas ya no existen: el rollback de destinos no es útil).
- `python -m build`: no instalado en el entorno (doc_ia no se distribuye como paquete).

## Después de v0.14.0 (para v0.14.1)

| Cambio | Detalle |
|---|---|
| Hotfix `build_docs_zip.py` del kit | `589f321`: la copia de `.doc_ia/scripts/` se niega (exit 2) en lugar de construir doc_ia |
| Clones en el destino | Fase 0-pre: clon completo en `_staging/<nombre>` (no worktree de un clon en `C:`). Migrados 7 repositorios de UFV, VG, RACS y APDI (`kuniv_evaluados`, worktree del clon de NEXUS); `changes` en 0 en todos |
| Límite de tiempo de git | `doc_trace`/`provenance` 600 s: `ls-files --others` con globs tardaba 104 s por SMB (VG) |
| Destinos | `/documentar` de UFV, APDI, RACS y VG con 0.14.0; VG: `COB-INTEG`, fila de integraciones en el mapa y exclusión de `passwords_admin_versiones.md` |

Revisión de los avisos de los agentes:

| Aviso | Resultado |
|---|---|
| `kit.py sync` sobrescribió `documentar.md` de RACS | No es un fallo: el fichero no estaba editado (huella = registro) y el cambio venía de la plantilla (`5fd6ce0`, generador Zensical); se informó como `ACTUALIZADO` |
| `provenance` sin clon de APDI | Corregido: `baseline` guarda `ruta`; `origin_location` (`ruta`, `_staging/<origen>` solo si es git, remoto igual a `url` sin protocolo) → APDI «✅ Al día», 22 páginas |
| `drift --root .` con fuentes relativas al clon | Corregido: `drift`/`stamp` buscan en los clones de los orígenes → APDI de 377 falsos a 0. Precedencia del destino si la ruta existe en ambos (VG `.gitignore`) |

Texto original de los avisos: `kit.py sync` sobrescribió el lanzador
`documentar.md` de RACS sin conflicto visible; `provenance.py` no encuentra el clon cuando su
carpeta no se llama como el origen (APDI: `_staging/apdi_src`); `drift` en destinos que citan
rutas del origen necesita `--root <clon>`.
- Aplicar `kit.py sync` en los destinos y generar `docs/fuentes.md` + nav (Fase 0b y CIERRE del próximo `/documentar`, o a petición).
- Commits en los 4 destinos (prompts + `sources.json`).
- SharePoint de solo lectura sin OneDrive (`m365` + Graph, registro en Entra ID): aplazado.

## Cierre de versión — v0.14.1 (2026-11-30)

- Commits: `589f321` (kit build_docs_zip), `18581ac` (clones en el destino + límite de tiempo de
  git), `58fd2b9` (localización del clon) + `release: v0.14.1`.
- ZIP `doc_ia-docs-0.14.1.zip` (3.03 MB, SHA256 `e59261d8…15347`). Kit: 55 ficheros.
- Compatibilidad: `doc_state.json` gana `ruta` opcional; versión de parche (no fuerza modo
  completo en los destinos).
